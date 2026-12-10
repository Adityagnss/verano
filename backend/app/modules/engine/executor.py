"""
The experiment executor (DEVELOPMENT.md 3.3-3.4): runs one chunk of calls.

Calls run concurrently with asyncio. Model targets are resolved once per chunk and the
read transaction is committed before any call, so no database transaction stays open
while a model is thinking; the chunk's session is only used under a lock, and every use
ends with a commit. At most `engine_provider_concurrency` calls run per provider in a
chunk (the gateway's rate limiter also paces each provider across all workers).
Each call is claimed by moving its row from pending to running, so a chunk delivered twice
never repeats a call; its result is saved as soon as it arrives. Transient provider errors
are retried by the gateway, so only that call is retried; a call that still fails is
recorded as failed with its error type and message. After each call the spend is checked
against the budget cap, and the experiment stops (pending calls skipped, results kept)
when it is reached. When the last open call finishes, the experiment moves on to scoring.
Every call records the rendered prompts, exact parameters sent, raw and parsed output,
tokens, cost, latency, attempts, the gateway's call id and its trace ids.
The first answer saved for a run is timed from its start (once per run, through the metrics sink).
"""

import asyncio
import uuid
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.container import Container
from app.core.errors import AppError, CircuitOpen
from app.core.jobs import JobQueue
from app.core.leases import Heartbeat, deadline
from app.core.metrics import FIRST_RESULT, MetricsSink, NullMetricsSink, sample
from app.core.security import utcnow
from app.core.text import bound
from app.core.tokens import estimate_tokens
from app.modules.apps.caller import AppCaller, PreparedApp
from app.modules.apps.models import AppCall
from app.modules.apps.prompt_vars import with_prompt
from app.modules.apps.repository import AppRepository
from app.modules.apps.schemas import AppMode
from app.modules.apps.simulator import SimulatedUser
from app.modules.datasets.service import DatasetService
from app.modules.engine.answer_cache import answer_key, reuse_enabled, sent_params
from app.modules.engine.domain import parse_output
from app.modules.engine.models import Experiment, TestCaseRun
from app.modules.engine.repository import EngineRepository
from app.modules.engine.reservation import Reservation, ReservationLedger, is_clean_failure, max_call_cost
from app.modules.engine.schemas import ExperimentStatus, RunStatus
from app.modules.engine.service import ExperimentService
from app.modules.engine.shadow import EarlyStopping
from app.modules.engine.warmup import plan_warmups
from app.modules.gateway.dependencies import build_gateway
from app.modules.gateway.schemas import CallContext, CallPurpose, Message
from app.modules.gateway.service import GatewayService
from app.modules.gateway.spend import SpendGuard
from app.modules.prompts.domain import render, system_is_fixed
from app.modules.prompts.schemas import PromptVersionOut
from app.modules.prompts.service import PromptService
from app.modules.registry.schemas import CallTarget
from app.modules.registry.service import RegistryService

SCORE_JOB = "evaluation.score_experiment"
CAP_PAUSED = (
    "Paused: the budget cap of ${cap:f} was reached. Raise the cap and press Resume to carry on where it stopped."
)
BUDGET_REACHED = "Budget cap of ${cap:f} reached; the remaining calls were skipped."
NO_PRICE = "Paused: the price of {model} is unknown. Set a price to use a budget cap."
INTERNAL = "internal_error"
APP_PROVIDER = "app"
NO_SIMULATOR = "This app holds conversations, so a judge model must be chosen to play the user."


class ChunkExecutor:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        gateway: GatewayService,
        registry: RegistryService,
        prompts: PromptService,
        datasets: DatasetService,
        experiments: ExperimentService,
        jobs: JobQueue,
        apps: AppCaller | None = None,
        spend: SpendGuard | None = None,
        reservations: ReservationLedger | None = None,
        metrics: MetricsSink | None = None,
    ) -> None:
        self._spend = spend
        self._reservations = reservations
        self._metrics = metrics or NullMetricsSink()
        self._session = session
        self._apps = apps
        self._settings = settings
        self._repo = EngineRepository(session)
        self._gateway = gateway
        self._registry = registry
        self._prompts = prompts
        self._datasets = datasets
        self._experiments = experiments
        self._jobs = jobs
        self._lock = asyncio.Lock()
        self._stopping = EarlyStopping(session, settings)  # early stopping (ADR 0042)

    @classmethod
    def from_container(cls, session: AsyncSession, container: Container) -> "ChunkExecutor":
        registry = RegistryService(session, container)
        prompts = PromptService(session, registry, container.settings)
        return cls(
            session,
            container.settings,
            build_gateway(container, registry),
            registry,
            prompts,
            DatasetService(session, container.settings),
            ExperimentService.from_container(session, container),
            container.jobs,
            AppCaller(session, container),
            SpendGuard(container.database.sessions),
            ReservationLedger(container.database.sessions),
            container.metrics,
        )

    async def run_chunk(self, experiment_id: uuid.UUID, run_ids: list[uuid.UUID]) -> None:
        experiment = await self._repo.experiment(experiment_id)
        if experiment is None or experiment.status is not ExperimentStatus.RUNNING:
            return
        rows = [row for row in await self._repo.runs(experiment_id, run_ids) if row.status is RunStatus.PENDING]
        if await self._stop_for_spend_limit(experiment):
            return
        prompt = await self._prompts.get_version(experiment.project_id, experiment.prompt_version_id)
        items = await self._datasets.items(experiment.dataset_version_id, ids=[row.dataset_item_id for row in rows])
        inputs = {item.id: item.inputs for item in items}
        model_rows = [row for row in rows if row.provider != APP_PROVIDER]
        app_rows = [row for row in rows if row.provider == APP_PROVIDER]
        targets = {
            key: await self._registry.call_target(experiment.project_id, key[0], key[1])
            for key in {(row.credential_id or uuid.UUID(int=0), row.model) for row in model_rows}
        }
        apps = (
            await self._apps.prepare({row.credential_id for row in app_rows if row.credential_id})
            if self._apps and app_rows
            else {}
        )
        judge = (
            await self._judge_target(experiment) if any(a.mode is AppMode.CONVERSATION for a in apps.values()) else None
        )
        await self._session.commit()
        limits: dict[str, asyncio.Semaphore] = defaultdict(
            lambda: asyncio.Semaphore(self._settings.engine_provider_concurrency)
        )
        app_limits = {cid: asyncio.Semaphore(app.concurrency) for cid, app in apps.items()}
        warmups = await plan_warmups(
            self._gateway,
            [
                (
                    row.id,
                    targets[(row.credential_id or uuid.UUID(int=0), row.model)],
                    render(prompt.system_template, prompt.user_template, inputs[row.dataset_item_id]),
                )
                for row in model_rows
            ]
            if len(model_rows) > 1
            else [],
        )

        async def one(row: TestCaseRun) -> None:
            if row.provider == APP_PROVIDER:
                prepared = apps.get(row.credential_id or uuid.UUID(int=0))
                if prepared is None:
                    await self._fail_app(experiment, row, "This app no longer exists.")
                    return
                async with app_limits[row.credential_id or uuid.UUID(int=0)]:
                    given = with_prompt(
                        prepared.spec.request_template,
                        inputs[row.dataset_item_id],
                        prompt.system_template,
                        prompt.user_template,
                    )
                    await self._call_app(experiment, row, given, prepared, judge)
                return
            await warmups.before(row.id)
            try:
                async with limits[row.provider]:
                    target = targets[(row.credential_id or uuid.UUID(int=0), row.model)]
                    await self._call(experiment, prompt, row, inputs[row.dataset_item_id], target)
            finally:
                warmups.finished(row.id)

        async def beat() -> None:
            async with self._lock:
                until = deadline(utcnow(), self._settings.lease_seconds)
                await self._repo.extend_leases(experiment.id, [row.id for row in rows], until)
                await self._session.commit()

        async with Heartbeat(beat, self._settings.lease_seconds / 3):
            await asyncio.gather(*(one(row) for row in rows))
        await self._finish_if_done(experiment)

    def _lease(self) -> datetime:
        return deadline(utcnow(), self._settings.lease_seconds)

    async def _park(self, experiment: Experiment, row: TestCaseRun, error: CircuitOpen) -> None:
        """The provider's circuit is open: this call was never made. Put it back to pending and pause the run, so
        Resume (or the end of the pause) carries on with exactly the calls that did not happen."""
        async with self._lock:
            await self._repo.update_run(
                experiment.id, row.id, {"status": RunStatus.PENDING, "started_at": None, "lease_expires_at": None}
            )
            await self._session.commit()
            if experiment.status is ExperimentStatus.RUNNING:
                await self._experiments.pause(experiment, error.message)
                await self._session.commit()

    async def _judge_target(self, experiment: Experiment) -> CallTarget | None:
        """The model that plays the user in a conversation: the experiment's judge."""
        choice = experiment.config.get("judge")
        if not choice:
            return None
        return await self._registry.call_target(
            experiment.project_id, uuid.UUID(choice["credential_id"]), choice["model"]
        )

    async def _claim(self, experiment: Experiment, row: TestCaseRun) -> bool:
        async with self._lock:
            if not await self._repo.is_running(experiment.id):
                return False
            if not await self._repo.claim(experiment.id, row.id, utcnow(), self._lease()):
                return False
            await self._session.commit()
            return True

    async def _fail_app(self, experiment: Experiment, row: TestCaseRun, why: str) -> None:
        if not await self._claim(experiment, row):
            return
        values = {"status": RunStatus.FAILED, "error_type": "app_error", "error_message": why, "attempts": 1}
        await self._save(experiment, row, values, [], None)

    async def _call_app(
        self,
        experiment: Experiment,
        row: TestCaseRun,
        inputs: dict[str, Any],
        app: PreparedApp,
        judge: CallTarget | None,
    ) -> None:
        """One test case sent to the user's app (or a whole conversation with it). The app's own model calls are
        not ours: its cost is stored only when it reports one, and a simulated user's calls are costed here."""
        if not await self._claim(experiment, row):
            return
        user: SimulatedUser | None = None
        if app.mode is AppMode.CONVERSATION:
            if judge is None:
                await self._save(
                    experiment,
                    row,
                    {"status": RunStatus.FAILED, "error_type": "app_error", "error_message": NO_SIMULATOR},
                    [],
                    None,
                )
                return
            context = CallContext(
                project_id=experiment.project_id, experiment_id=experiment.id, test_case_run_id=row.id
            )
            user = SimulatedUser(self._gateway, judge, context, inputs)
        try:
            outcome = await self._apps.run(app, inputs, user.as_simulator() if user else None) if self._apps else None
        except AppError as error:
            failure: dict[str, Any] = {
                "status": RunStatus.FAILED,
                "error_type": error.code,
                "error_message": error.message,
            }
            await self._save(experiment, row, failure, [], None)
            return
        if outcome is None:
            return
        values: dict[str, Any] = dict(outcome.values)
        if user is not None and user.cost:
            values["cost"] = (values.get("cost") or 0) + user.cost
        await self._save(experiment, row, values, outcome.calls, app.target_id)

    async def _save(
        self,
        experiment: Experiment,
        row: TestCaseRun,
        values: dict[str, Any],
        calls: list[dict[str, Any]],
        target_id: uuid.UUID | None,
    ) -> None:
        async with self._lock:
            await self._repo.update_run(experiment.id, row.id, values | {"completed_at": utcnow()})
            if calls and target_id is not None:
                await AppRepository(self._session).add_calls(
                    [
                        AppCall(experiment_id=experiment.id, test_case_run_id=row.id, app_target_id=target_id, **call)
                        for call in calls
                    ]
                )
            await self._session.commit()
            await self._check_budget(experiment)
            await self._session.commit()

    async def _call(
        self,
        experiment: Experiment,
        prompt: PromptVersionOut,
        row: TestCaseRun,
        inputs: dict[str, Any],
        target: CallTarget,
    ) -> None:
        async with self._lock:
            if not await self._repo.is_running(experiment.id):
                return
            if not await self._repo.claim(experiment.id, row.id, utcnow(), self._lease()):
                return
            await self._session.commit()
        messages = render(prompt.system_template, prompt.user_template, inputs)
        values = self._rendered(messages)
        sent = self._sent_params(target, row.params)
        reuse_key = (
            answer_key(experiment.project_id, target, sent, messages, row.dataset_item_id, inputs, row.run_number)
            if reuse_enabled(experiment, self._settings)
            else None
        )
        if reuse_key is not None and await self._reuse(experiment, row, values, sent, reuse_key):
            return
        held = await self._reserve(experiment, row, target, messages, sent)
        if held is False:
            return
        try:
            result = await self._gateway.complete_target(
                target,
                messages,
                row.params,
                CallPurpose.TEST_RUN,
                CallContext(
                    project_id=experiment.project_id,
                    experiment_id=experiment.id,
                    test_case_run_id=row.id,
                    shared_prefix=system_is_fixed(prompt.system_template),
                ),
            )
            text, cut = bound(result.text, self._settings.stored_answer_max_chars)
            values |= {
                "status": RunStatus.SUCCEEDED,
                "raw_output": text,
                "output_truncated": cut,
                "parsed_output": parse_output(result.text),
                "finish_reason": result.finish_reason,
                "response_model": result.response_model,
                "params": result.params,
                "attempts": result.attempts,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "cost": result.cost,
                "latency_ms": result.latency_ms,
                "llm_call_id": result.call_id,
                "trace_id": result.trace_id,
                "span_id": result.span_id,
            }
        except CircuitOpen as error:
            await self._release(held)
            await self._park(experiment, row, error)
            return
        except AppError as error:
            await self._release_or_hold(held, error)
            call_id = error.details.get("llm_call_id")
            values |= {
                "status": RunStatus.FAILED,
                "error_type": error.code,
                "error_message": error.message,
                "attempts": 1,
                "llm_call_id": uuid.UUID(call_id) if call_id else None,
            }
        else:
            await self._settle(held, result.cost)
        async with self._lock:
            await self._repo.update_run(experiment.id, row.id, values | {"completed_at": utcnow()})
            if reuse_key is not None and values["status"] is RunStatus.SUCCEEDED:
                await self._repo.store_answer(
                    {
                        "key": reuse_key,
                        "project_id": experiment.project_id,
                        "model_profile_id": row.model_profile_id,
                        "output": result.text,
                        "input_tokens": result.input_tokens,
                        "output_tokens": result.output_tokens,
                    }
                )
            await self._session.commit()
            await self._note_first_result(experiment, values)
            await self._check_budget(experiment)
            await self._session.commit()
            await self._stopping.after_call(experiment, row)  # early stopping hook (ADR 0042)

    async def _note_first_result(self, experiment: Experiment, values: dict[str, Any]) -> None:
        if values["status"] is not RunStatus.SUCCEEDED or experiment.started_at is None:
            return
        if await self._metrics.first(str(experiment.id), self._settings.metrics_first_result_ttl_s):
            await self._metrics.emit(sample(FIRST_RESULT, (utcnow() - experiment.started_at).total_seconds()))

    # Optimization (ADR 0042): answer reuse and budget reservation ---------------------------------------------

    def _sent_params(self, target: CallTarget, params: dict[str, Any]) -> dict[str, Any]:
        return sent_params(target, params, self._registry.catalog.json_mode_parameter)

    async def _reuse(
        self, experiment: Experiment, row: TestCaseRun, values: dict[str, Any], sent: dict[str, Any], key: str
    ) -> bool:
        """Answer from a stored answer when this exact request was made before: no model call, cost 0, 0 new tokens,
        recorded with `attempts = 0`. The answer is scored like any other."""
        async with self._lock:
            stored = await self._repo.answer(experiment.project_id, key)
            await self._session.commit()
        if stored is None:
            return False
        text, cut = bound(stored.output, self._settings.stored_answer_max_chars)
        values |= {
            "status": RunStatus.SUCCEEDED,
            "raw_output": text,
            "output_truncated": cut,
            "parsed_output": parse_output(stored.output),
            "finish_reason": "stop",
            "params": sent,
            "attempts": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost": Decimal(0),
            "latency_ms": 0,
        }
        async with self._lock:
            await self._repo.update_run(experiment.id, row.id, values | {"completed_at": utcnow()})
            await self._session.commit()
            await self._check_budget(experiment)
            await self._session.commit()
            await self._stopping.after_call(experiment, row)  # early stopping hook (ADR 0042)
        return True

    async def _reserve(
        self,
        experiment: Experiment,
        row: TestCaseRun,
        target: CallTarget,
        messages: list[Message],
        sent: dict[str, Any],
    ) -> Reservation | Literal[False] | None:
        """Hold the call's largest possible cost before it is sent. None: nothing to hold (no cap). False: the call
        is not sent; it goes back to pending and the run pauses (or stops) exactly as at the cap."""
        if experiment.budget_cap is None or self._reservations is None:
            return None
        profile = target.profile
        tokens = estimate_tokens(
            (message.content for message in messages), None, self._settings.token_estimate_chars_per_token
        )
        amount = max_call_cost(
            profile, tokens, sent.get("max_tokens"), self._settings.engine_reservation_default_output_tokens
        )
        if amount is None:
            await self._decline(experiment, row, NO_PRICE.format(model=profile.display_name))
            return False
        held = await self._reservations.reserve(experiment.id, row.id, amount)
        if held is None:
            await self._decline(experiment, row, None)
            return False
        return held

    async def _decline(self, experiment: Experiment, row: TestCaseRun, why: str | None) -> None:
        """The call was claimed but cannot be paid for: put it back to pending, then pause the run (or stop it when
        the workspace is set to stop at the cap). `why` None means the cap."""
        async with self._lock:
            await self._repo.update_run(
                experiment.id, row.id, {"status": RunStatus.PENDING, "started_at": None, "lease_expires_at": None}
            )
            await self._session.commit()
            if experiment.status is not ExperimentStatus.RUNNING:
                return
            cap = experiment.budget_cap
            if why is not None:
                await self._experiments.pause(experiment, why)
            elif self._settings.engine_pause_at_cap:
                await self._experiments.pause(experiment, CAP_PAUSED.format(cap=cap))
            elif await self._experiments.stop(experiment, BUDGET_REACHED.format(cap=cap)):
                self._jobs.enqueue(SCORE_JOB, experiment_id=str(experiment.id))
            await self._session.commit()

    async def _release(self, held: Reservation | None) -> None:
        if held is not None and self._reservations is not None:
            await self._reservations.release(held)

    async def _settle(self, held: Reservation | None, cost: Decimal | None) -> None:
        if held is not None and self._reservations is not None:
            await self._reservations.settle(held, cost)

    async def _release_or_hold(self, held: Reservation | None, error: AppError) -> None:
        """A failure where the provider did not process the call gives the money back; any other (a timeout, a
        dropped connection) keeps it held as ambiguous, because the call may still be billed."""
        if held is None or self._reservations is None:
            return
        if is_clean_failure(error):
            await self._reservations.release(held)
        else:
            await self._reservations.mark_ambiguous(held)

    @staticmethod
    def _rendered(messages: list[Message]) -> dict[str, Any]:
        system = next((m.content for m in messages if m.role == "system"), None)
        user = next((m.content for m in messages if m.role == "user"), None)
        return {"rendered_system_prompt": system, "rendered_user_prompt": user}

    async def _check_budget(self, experiment: Experiment) -> None:
        if experiment.status is not ExperimentStatus.RUNNING:
            return
        if experiment.budget_cap is not None and await self._repo.spent(experiment.id) >= experiment.budget_cap:
            if self._settings.engine_pause_at_cap:
                await self._experiments.pause(experiment, CAP_PAUSED.format(cap=experiment.budget_cap))
                return
            if await self._experiments.stop(experiment, BUDGET_REACHED.format(cap=experiment.budget_cap)):
                self._jobs.enqueue(SCORE_JOB, experiment_id=str(experiment.id))
                return
        await self._stop_for_spend_limit(experiment)

    async def _stop_for_spend_limit(self, experiment: Experiment) -> bool:
        """Stop the run, keeping its results, when the workspace's monthly limit is reached; the calls already
        in flight finish, the rest are skipped, and the run says why."""
        if self._spend is None or experiment.status is not ExperimentStatus.RUNNING:
            return False
        why = await self._spend.reason(experiment.project_id)
        if why and await self._experiments.stop(experiment, why):
            self._jobs.enqueue(SCORE_JOB, experiment_id=str(experiment.id))
            return True
        return False

    async def _finish_if_done(self, experiment: Experiment) -> None:
        fresh = await self._repo.experiment(experiment.id)
        if fresh is None or fresh.status is not ExperimentStatus.RUNNING or await self._repo.open_count(fresh.id):
            return
        if await self._experiments.transition(fresh, ExperimentStatus.EVALUATING):
            await self._session.commit()
            self._jobs.enqueue(SCORE_JOB, experiment_id=str(fresh.id))
