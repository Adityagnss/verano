"""
Experiment use cases, request side (DEVELOPMENT.md 3.1-3.2): the cost preview, creating and
starting an experiment, cancelling it, and reading it with live progress per model.

An experiment always runs on an approved dataset version and names the exact prompt,
dataset and evaluator-set versions it used, plus a snapshot of the model profiles and
library versions; it is never changed after it starts (a new configuration is a new
experiment). Starting plans every call with a deterministic id (`plan_matrix`), stores one
pending row per call, and queues chunks of about 50 calls per provider for the workers.
Cancelling skips pending calls and keeps every finished result. Status changes go through
the state machine and are recorded as experiment events.

The analysis plan (metric, smallest gain worth proving, alpha, power, spread and planned cases) is fixed when the
experiment is created, from the project's `min_effect` or a plan the caller passes, and stored in its config.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from importlib.metadata import version as package_version
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.container import Container
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.jobs import JobQueue
from app.core.pagination import Page, PageParams, to_page
from app.core.security import Principal, utcnow
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.schemas import ItemFilter, Split
from app.modules.datasets.service import DatasetService
from app.modules.engine.answer_cache import answer_key, sent_params
from app.modules.engine.columns import FORMAT_PARAM, Column, column_name, expand_columns, request_fields, with_format
from app.modules.engine.domain import chunks, ensure_transition, eta_seconds, plan_matrix, sample_ids
from app.modules.engine.estimate import estimate_experiment
from app.modules.engine.fingerprint import run_configuration
from app.modules.engine.models import Experiment, ExperimentEvent
from app.modules.engine.options import RunOptionsOut, model_options
from app.modules.engine.provenance import changed_within, summarize
from app.modules.engine.repository import EngineRepository
from app.modules.engine.response_format import resolve_format
from app.modules.engine.sampling import run_params
from app.modules.engine.schemas import (
    ExperimentCreate,
    ExperimentEstimate,
    ExperimentOrigin,
    ExperimentOut,
    ExperimentStatus,
    ModelProgress,
    ModelVersions,
    ReturnedModelOut,
    RunStatus,
    ScoringProgress,
    SplitScope,
    TestCaseRunOut,
)
from app.modules.evaluation.domain import judge_plan
from app.modules.evaluation.plan import build_plan
from app.modules.evaluation.repository import ScoreRepository
from app.modules.evaluation.schemas import AnalysisPlan, JudgeChoice
from app.modules.evaluation.service import EvaluatorSetService
from app.modules.gateway.domain import PASSTHROUGH_PARAMETERS, filter_params
from app.modules.generator.repository import TaskSpecRepository
from app.modules.planner.schemas import PlannerPreview
from app.modules.planner.service import PlannerService
from app.modules.projects.schemas import ProjectOut
from app.modules.projects.service import resolved_min_effect
from app.modules.prompts.domain import render
from app.modules.prompts.schemas import PromptVersionOut
from app.modules.prompts.service import PromptService
from app.modules.registry.plugins.run_parameters import check_run_parameters
from app.modules.registry.schemas import ModelProfileOut
from app.modules.registry.service import RegistryService

RUN_CHUNK_JOB = "engine.run_chunk"
SCORE_JOB = "evaluation.score_experiment"
EXPERIMENT_NOT_FOUND = "This experiment doesn't exist in this project."
RUN_NOT_FOUND = "This call doesn't exist in this experiment."
NO_APPROVED = "Approve your test cases (step 4) before starting an experiment."
NO_CASES = "There are no test cases in this part of the dataset."
UNKNOWN_MODELS = "Some chosen models aren't in this project any more. Refresh the Keys step."
NO_PROMPT = "Save a prompt (step 2) before starting an experiment."
OTHER_INPUTS = (
    "Prompt version {version} needs the inputs {needs}, but the approved test cases give {have}. "
    "Test a version with the same inputs, or approve test cases for this one."
)
NOT_FINISHED = "Wait until this experiment has finished before running it again."
NO_JUDGE_CHOSEN = (
    "Some of the checks that score the answers are judged by a model, but no judge model is chosen. "
    "Choose a judge model (Test cases step, or `judge:` in verano.yaml) before running."
)
RERUN_PREFIX = "Re-run: "
FINISHED = {ExperimentStatus.COMPLETED, ExperimentStatus.CANCELLED, ExperimentStatus.FAILED}
CANCELLED = "Cancelled by the user."
PAUSED_BY_USER = "Paused by the user. Nothing that finished is lost; press Resume to carry on."
RESUMED = "Resumed."
NOT_RUNNING = "Only a run that is in progress can be paused."
NOT_PAUSED = "Only a paused run can be resumed."
CAP_TOO_LOW = "This run has already spent ${spent}. Raise the budget cap above that, then resume."
RETRY_OPEN_ONLY = "Calls can be retried only in a run that is running or paused."
NOTHING_TO_RETRY = "No call failed for a passing reason, so there is nothing to retry."
RETRYABLE_ERRORS = [
    "provider_unavailable",
    "provider_timeout",
    "rate_limited",
    "provider_error",
    "circuit_open",
    "app_error",
]
LIBRARIES = ("litellm", "deepeval")
APP_PROVIDER = "app"
CANNOT_RUN_WITH = "Some models can't run with these settings: {problems}"
SCOPE_SPLIT = {
    SplitScope.OPTIMIZE: Split.OPTIMIZE,
    SplitScope.VALIDATE: Split.VALIDATE,
    SplitScope.HOLDOUT: Split.HOLDOUT,
}


def experiment_name(profiles: list[ModelProfileOut]) -> str:
    return " vs ".join(profile.display_name for profile in profiles)[:200]


class ExperimentService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        registry: RegistryService,
        prompts: PromptService,
        datasets: DatasetService,
        jobs: JobQueue,
    ) -> None:
        self._session = session
        self._settings = settings
        self._repo = EngineRepository(session)
        self._registry = registry
        self._prompts = prompts
        self._datasets = datasets
        self._specs = TaskSpecRepository(session)
        self._evaluators = EvaluatorSetService(session)
        self._jobs = jobs

    @classmethod
    def from_container(cls, session: AsyncSession, container: Container) -> "ExperimentService":
        settings = container.settings
        registry = RegistryService(session, container)
        prompts = PromptService(session, registry, settings)
        return cls(session, settings, registry, prompts, DatasetService(session, settings), container.jobs)

    async def run_options(self, project: ProjectOut) -> RunOptionsOut:
        """What each chosen model accepts, for the Run step's parameter sets and response format."""
        catalog = self._registry.catalog
        return RunOptionsOut(
            max_param_sets=self._settings.param_sets_max,
            models=[model_options(catalog, profile) for profile in await self._registry.profiles(project.id)],
        )

    async def estimate(self, project: ProjectOut, body: ExperimentCreate) -> ExperimentEstimate:
        plan = await self._plan_inputs(project.id, body)
        return await self._estimate(project.id, plan, body)

    def _planner(self) -> "PlannerService":
        return PlannerService(self._session, self._settings, self._registry)

    async def planner_preview(self, project: ProjectOut, body: ExperimentCreate) -> PlannerPreview:
        """The planner's preview for a request: no side effects, no model call (ADR 0042)."""
        plan = await self._plan_inputs(project.id, body)
        return await self._planner().preview(
            project.id,
            plan.prompt,
            plan.items,
            plan.profiles,
            plan.columns,
            plan.response_format,
            body.budget_cap,
            await self._estimate(project.id, plan, body),
        )

    async def start(
        self,
        project_id: uuid.UUID,
        principal: Principal | None,
        body: ExperimentCreate,
        origin: ExperimentOrigin = ExperimentOrigin.MANUAL,
        prompt_version_id: uuid.UUID | None = None,
        *,
        analysis_plan: AnalysisPlan | None = None,
    ) -> ExperimentOut:
        plan = await self._plan_inputs(project_id, body, prompt_version_id)
        analysis = analysis_plan or build_plan(
            self._settings, await resolved_min_effect(self._session, self._settings, project_id)
        )
        # planner hook (ADR 0042): refuse a request that cannot run, before anything is stored or called
        await self._planner().enforce(
            project_id, plan.prompt, plan.items, plan.profiles, plan.columns, plan.response_format, body.budget_cap
        )
        estimate = await self._estimate(project_id, plan, body)
        evaluator_set_version_id = plan.evaluator_set_version_id
        if body.judge is not None and body.judge != plan.stored_judge:
            judged = await self._evaluators.with_judge(project_id, evaluator_set_version_id, body.judge, principal)
            evaluator_set_version_id = judged.id
        experiment = Experiment(
            project_id=project_id,
            name=body.name or experiment_name(plan.profiles),
            status=ExperimentStatus.DRAFT,
            origin=origin,
            prompt_version_id=plan.prompt.id,
            dataset_version_id=plan.version.id,
            evaluator_set_version_id=evaluator_set_version_id,
            split_scope=body.split_scope,
            config=self._config(body, plan, analysis),
            snapshot=self._snapshot(plan.profiles),
            estimate=estimate.model_dump(mode="json"),
            budget_cap=body.budget_cap,
            optimization=body.optimization.model_dump(mode="json"),
            total_calls=estimate.calls,
            created_by=principal.user_id if principal else None,
        )
        await self._repo.add(experiment)
        await self._plan(experiment, plan.items, plan.profiles, plan.columns)
        await self.transition(experiment, ExperimentStatus.PLANNED)
        await self.transition(experiment, ExperimentStatus.RUNNING, values={"started_at": utcnow()})
        await self._session.commit()
        for ids in chunks(await self._repo.run_ids(experiment.id, RunStatus.PENDING), self._settings.engine_chunk_size):
            self._jobs.enqueue(RUN_CHUNK_JOB, experiment_id=str(experiment.id), run_ids=[str(i) for i in ids])
        return await self.get(project_id, experiment.id)

    async def rerun(
        self,
        project: ProjectOut,
        principal: Principal | None,
        experiment_id: uuid.UUID,
        prompt_version_id: uuid.UUID | None = None,
    ) -> ExperimentOut:
        """A new experiment with the same configuration: the same prompt, test cases, models,
        settings, runs and budget. Its fingerprint matches the original's. With `prompt_version_id` it is the same
        test of another version of the prompt."""
        row = await self._experiment(project.id, experiment_id)
        if row.status not in FINISHED:
            raise Conflict(NOT_FINISHED)
        body = ExperimentCreate(
            name=f"{RERUN_PREFIX}{row.name}"[:200],
            dataset_version_id=row.dataset_version_id,
            evaluator_set_version_id=row.evaluator_set_version_id,
            split_scope=row.split_scope,
            budget_cap=row.budget_cap,
            **request_fields(row.config),
        )
        return await self.start(
            project.id, principal, body, ExperimentOrigin.MANUAL, prompt_version_id or row.prompt_version_id
        )

    async def cancel(self, project: ProjectOut, experiment_id: uuid.UUID) -> ExperimentOut:
        experiment = await self._experiment(project.id, experiment_id)
        await self.stop(experiment, CANCELLED)
        return await self.get(project.id, experiment_id)

    async def stop(self, experiment: Experiment, reason: str) -> bool:
        """Skip every pending call and cancel; finished results are kept. False if it already ended."""
        if not await self.transition(experiment, ExperimentStatus.CANCELLED, reason, {"completed_at": utcnow()}):
            return False
        await self._repo.set_status(experiment.id, RunStatus.PENDING, RunStatus.SKIPPED)
        await self._session.commit()
        return True

    async def transition(
        self,
        experiment: Experiment,
        target: ExperimentStatus,
        reason: str | None = None,
        values: dict[str, Any] | None = None,
    ) -> bool:
        current = experiment.status
        ensure_transition(current, target)
        if not await self._repo.compare_and_set(experiment.id, current, target, values or {}):
            return False
        await self._repo.add(
            ExperimentEvent(experiment_id=experiment.id, from_status=current, to_status=target, reason=reason)
        )
        experiment.status = target
        return True

    async def pause(self, experiment: Experiment, reason: str) -> bool:
        """Stop starting new calls but keep every pending call pending, so Resume carries on exactly where this
        stopped. Calls already in flight finish and are kept."""
        return await self.transition(experiment, ExperimentStatus.PAUSED, reason)

    async def pause_by_user(self, project: ProjectOut, experiment_id: uuid.UUID) -> ExperimentOut:
        experiment = await self._experiment(project.id, experiment_id)
        if experiment.status is not ExperimentStatus.RUNNING:
            raise Conflict(NOT_RUNNING)
        await self.pause(experiment, PAUSED_BY_USER)
        await self._session.commit()
        return await self.get(project.id, experiment_id)

    async def resume(
        self, project: ProjectOut, experiment_id: uuid.UUID, budget_cap: Decimal | None = None
    ) -> ExperimentOut:
        """Continue a paused run: every call that never started is queued once; nothing that finished is repeated.
        If it paused at its spending cap the cap must be raised above what is already spent."""
        experiment = await self._experiment(project.id, experiment_id)
        if experiment.status is not ExperimentStatus.PAUSED:
            raise Conflict(NOT_PAUSED)
        cap = budget_cap if budget_cap is not None else experiment.budget_cap
        spent = await self._repo.spent(experiment.id)
        if cap is not None and spent >= cap:
            raise ValidationFailed(CAP_TOO_LOW.format(spent=f"{spent:.4f}"))
        values: dict[str, Any] = {"budget_cap": cap} if budget_cap is not None else {}
        if not await self.transition(experiment, ExperimentStatus.RUNNING, RESUMED, values):
            raise Conflict(NOT_PAUSED)
        await self._session.commit()
        pending = await self._repo.run_ids(experiment.id, RunStatus.PENDING)
        if pending:
            self._enqueue_pending(experiment.id, pending)
        elif (
            not await self._repo.open_count(experiment.id)  # everything finished while it was paused
            and await self.transition(experiment, ExperimentStatus.EVALUATING)
        ):
            await self._session.commit()
            self._jobs.enqueue(SCORE_JOB, experiment_id=str(experiment.id))
        return await self.get(project.id, experiment_id)

    async def retry_failed(self, project: ProjectOut, experiment_id: uuid.UUID) -> ExperimentOut:
        """Put calls that failed for a passing reason (the provider was down or slow) back to pending, in a run that
        is still open (running or paused). A call that failed for good (a bad request) is left alone."""
        experiment = await self._experiment(project.id, experiment_id)
        if experiment.status not in (ExperimentStatus.RUNNING, ExperimentStatus.PAUSED):
            raise Conflict(RETRY_OPEN_ONLY)
        count = await self._repo.requeue_failed(experiment.id, RETRYABLE_ERRORS)
        if count == 0:
            raise Conflict(NOTHING_TO_RETRY)
        await self._session.commit()
        if experiment.status is ExperimentStatus.RUNNING:
            self._enqueue_pending(experiment.id, await self._repo.run_ids(experiment.id, RunStatus.PENDING))
        return await self.get(project.id, experiment_id)

    def _enqueue_pending(self, experiment_id: uuid.UUID, ids: list[uuid.UUID]) -> None:
        for chunk in chunks(ids, self._settings.engine_chunk_size):
            self._jobs.enqueue(RUN_CHUNK_JOB, experiment_id=str(experiment_id), run_ids=[str(i) for i in chunk])

    async def list_experiments(self, project: ProjectOut, page: PageParams) -> Page[ExperimentOut]:
        rows = await self._repo.experiments(project.id, page)
        numbers = await self._repo.prompt_numbers([row.prompt_version_id for row in rows])
        return to_page([await self._out(row, numbers) for row in rows], page, lambda item: item.id)

    async def get(self, project_id: uuid.UUID, experiment_id: uuid.UUID) -> ExperimentOut:
        return await self._out(await self._experiment(project_id, experiment_id))

    async def get_run(self, project_id: uuid.UUID, experiment_id: uuid.UUID, run_id: uuid.UUID) -> TestCaseRunOut:
        await self._experiment(project_id, experiment_id)
        row = await self._repo.run(experiment_id, run_id)
        if row is None:
            raise NotFound(RUN_NOT_FOUND)
        return TestCaseRunOut.model_validate(row)

    async def experiment_row_any(self, experiment_id: uuid.UUID) -> Experiment | None:
        return await self._repo.experiment(experiment_id)

    async def experiment_row(self, project_id: uuid.UUID, experiment_id: uuid.UUID) -> Experiment:
        return await self._experiment(project_id, experiment_id)

    async def _plan_inputs(
        self, project_id: uuid.UUID, body: ExperimentCreate, prompt_version_id: uuid.UUID | None = None
    ) -> "_PlanInputs":
        version_id = body.dataset_version_id or (await self._datasets.current(project_id)).id
        version = await self._datasets.approved_version(project_id, version_id)
        split = SCOPE_SPLIT.get(body.split_scope)
        items = await self._datasets.items(version.id, ItemFilter(split=split))
        if body.sample_size is not None and body.sample_size < len(items):
            keep = set(sample_ids([item.id for item in items], body.sample_size))
            items = [item for item in items if item.id in keep]
        if not items:
            raise ValidationFailed(NO_CASES)
        wanted = [model.model_profile_id for model in body.models]
        found = {profile.id: profile for profile in await self._registry.profiles(project_id, wanted)}
        if len(found) != len(set(wanted)):
            raise ValidationFailed(UNKNOWN_MODELS)
        columns = expand_columns(
            body.models,
            body.param_sets,
            self._settings.param_sets_max,
            {profile.id: profile.display_name for profile in found.values()},
        )
        for column in columns:
            filter_params(column.params, found[column.profile_id].parameters)
        chosen = prompt_version_id or body.prompt_version_id or await self._latest_prompt(project_id, body.prompt_id)
        prompt = await self._prompts.get_version(project_id, chosen)
        spec = await self._specs.get(project_id, version.task_spec_id) if version.task_spec_id else None
        cases_have = sorted(spec.spec.get("input_variables") or []) if spec else None
        if cases_have is not None and sorted(prompt.required_inputs) != cases_have:
            raise ValidationFailed(
                OTHER_INPUTS.format(
                    version=prompt.version,
                    needs=", ".join(prompt.required_inputs) or "none",
                    have=", ".join(cases_have) or "none",
                )
            )
        chosen_format = resolve_format(body.response_format, spec.spec.get("output_schema") if spec else None)
        apps = {profile_id for profile_id, profile in found.items() if profile.provider == APP_PROVIDER}
        columns = with_format(columns, chosen_format, apps)
        self._refuse_unsupported(columns, found)
        base_version_id = body.evaluator_set_version_id or version.evaluator_set_version_id
        if base_version_id is None:
            raise ValidationFailed(NO_APPROVED)
        evaluators = await self._evaluators.get_version(project_id, base_version_id)
        choice, source = body.judge, "run"
        if choice is None and evaluators.judge is not None:
            choice, source = evaluators.judge, "evaluator_set"
        if choice is None and spec and spec.generator_credential_id and spec.generator_model:
            choice, source = (
                JudgeChoice(credential_id=spec.generator_credential_id, model=spec.generator_model),
                "generator",
            )
        judge, judge_profile = None, None
        if choice is not None:
            judge = {"credential_id": str(choice.credential_id), "model": choice.model, "source": source}
            judge_profile = (await self._registry.call_target(project_id, choice.credential_id, choice.model)).profile
        settings = self._settings
        judge_metrics, judge_checks = judge_plan(
            [e.config for e in evaluators.evaluators],
            settings.scoring_mode == "fast" and settings.combined_judge_enabled,
            settings.combined_judge_min_checks,
            settings.combined_judge_max_checks,
        )
        if judge_metrics and judge_profile is None:
            raise ValidationFailed(NO_JUDGE_CHOSEN)
        return _PlanInputs(
            version=version,
            items=[(item.id, item.inputs) for item in items],
            profiles=[found[m] for m in wanted],
            columns=columns,
            response_format=chosen_format,
            prompt=prompt,
            judge=judge,
            judge_profile=judge_profile,
            judge_metrics=judge_metrics,
            judge_checks=judge_checks,
            evaluator_set_version_id=base_version_id,
            stored_judge=evaluators.judge,
        )

    def _refuse_unsupported(self, columns: list[Column], found: dict[uuid.UUID, ModelProfileOut]) -> None:
        """Settings a model does not accept are refused here, with every reason at once, never dropped later."""
        problems: list[str] = []
        for column in columns:
            for problem in check_run_parameters(self._registry.catalog, found[column.profile_id], column.params):
                label = f" (set '{column.set_name}')" if column.set_name else ""
                line = f"{problem}{label}"
                if line not in problems:
                    problems.append(line)
        if problems:
            raise ValidationFailed(CANNOT_RUN_WITH.format(problems=" ".join(problems)), {"problems": problems})

    async def _estimate(self, project_id: uuid.UUID, plan: "_PlanInputs", body: ExperimentCreate) -> ExperimentEstimate:
        estimate = estimate_experiment(
            self._settings,
            plan.prompt,
            plan.items,
            plan.profiles,
            plan.columns,
            plan.judge_profile,
            plan.judge_metrics,
            plan.judge_checks,
            await self._reusable(project_id, plan, body),
        )
        judge = plan.judge if plan.judge_metrics else None
        return estimate.model_copy(
            update={
                "judge_model": judge["model"] if judge else None,
                "judge_source": judge["source"] if judge else None,
            }
        )

    async def _reusable(
        self, project_id: uuid.UUID, plan: "_PlanInputs", body: ExperimentCreate
    ) -> dict[uuid.UUID, int]:
        """Per column, how many planned calls already have a stored answer, keyed exactly as the engine keys them
        (answer reuse on only). Those make no model call."""
        if not (self._settings.answer_cache_enabled and body.optimization.reuse_answers):
            return {}
        profiles = {profile.id: profile for profile in plan.profiles}
        rendered = {
            item_id: render(plan.prompt.system_template, plan.prompt.user_template, inputs)
            for item_id, inputs in plan.items
        }
        json_mode = self._registry.catalog.json_mode_parameter
        keys: dict[uuid.UUID, list[str]] = {}
        for column in plan.columns:
            profile = profiles[column.profile_id]
            target = await self._registry.call_target(project_id, profile.credential_id, profile.model_name)
            keys[column.column_id] = [
                answer_key(
                    project_id,
                    target,
                    sent_params(target, run_params(column.params, run), json_mode),
                    rendered[item_id],
                    item_id,
                    inputs,
                    run,
                )
                for item_id, inputs in plan.items
                for run in range(1, column.runs + 1)
            ]
        stored = await self._repo.stored_answer_keys(project_id, [key for group in keys.values() for key in group])
        return {column_id: sum(key in stored for key in group) for column_id, group in keys.items()}

    async def _latest_prompt(self, project_id: uuid.UUID, prompt_id: uuid.UUID | None = None) -> uuid.UUID:
        latest = await self._prompts.latest_version_id(project_id, prompt_id)
        if latest is None:
            raise ValidationFailed(NO_PROMPT)
        return latest

    async def _plan(
        self,
        experiment: Experiment,
        items: list[tuple[uuid.UUID, dict[str, Any]]],
        profiles: list[ModelProfileOut],
        columns: list[Column],
    ) -> None:
        by_id = {profile.id: profile for profile in profiles}
        profile_of = {column.column_id: by_id[column.profile_id] for column in columns}
        planned = plan_matrix(
            experiment.id,
            [item_id for item_id, _ in items],
            [(column.column_id, column.runs, column.params) for column in columns],
        )
        await self._repo.insert_runs(
            [
                {
                    "experiment_id": experiment.id,
                    "id": call.id,
                    "dataset_item_id": call.dataset_item_id,
                    "prompt_version_id": experiment.prompt_version_id,
                    "model_profile_id": call.model_profile_id,
                    "credential_id": profile_of[call.model_profile_id].credential_id,
                    "provider": profile_of[call.model_profile_id].provider,
                    "model": profile_of[call.model_profile_id].model_name,
                    "param_set_key": call.param_set_key,
                    "params": call.params,
                    "run_number": call.run_number,
                    "status": RunStatus.PENDING,
                }
                for call in planned
            ]
        )

    @staticmethod
    def _config(body: ExperimentCreate, plan: "_PlanInputs", analysis: AnalysisPlan) -> dict[str, Any]:
        """What the run was set up with. A column's `model_profile_id` is its column id (the model's own id unless the
        run compares parameter sets); `profile_id` is always the model, `params` are the sampling settings that were
        asked for (the response format is kept apart), `ignored_params` the ones the model does not take."""
        by_id = {profile.id: profile for profile in plan.profiles}
        entries = []
        for column in plan.columns:
            profile = by_id[column.profile_id]
            params = {name: value for name, value in column.params.items() if name != FORMAT_PARAM}
            accepted = set(profile.parameters) | PASSTHROUGH_PARAMETERS
            entries.append(
                {
                    "model_profile_id": str(column.column_id),
                    "profile_id": str(column.profile_id),
                    "display_name": column_name(profile.display_name, column.set_name),
                    "param_set": column.set_name,
                    "runs": column.runs,
                    "params": params,
                    "base_params": column.base_params,
                    "overrides": column.overrides,
                    "ignored_params": sorted(set(params) - accepted),
                }
            )
        return {
            "models": entries,
            "param_sets": [{"name": s.name, "params": s.params} for s in body.param_sets],
            "response_format": body.response_format.value,
            "judge": plan.judge,
            "analysis_plan": analysis.model_dump(mode="json"),
            **({"sample_size": body.sample_size} if body.sample_size else {}),
        }

    @staticmethod
    def _snapshot(profiles: list[ModelProfileOut]) -> dict[str, Any]:
        libraries: dict[str, str | None] = {}
        for name in LIBRARIES:
            try:
                libraries[name] = package_version(name)
            except Exception:
                libraries[name] = None
        return {"profiles": [p.model_dump(mode="json") for p in profiles], "libraries": libraries}

    async def _experiment(self, project_id: uuid.UUID, experiment_id: uuid.UUID) -> Experiment:
        row = await self._repo.experiment(experiment_id, project_id)
        if row is None:
            raise NotFound(EXPERIMENT_NOT_FOUND)
        return row

    async def _model_versions(self, row: Experiment) -> list[ModelVersions]:
        found = summarize(await self._repo.returned_models(row.id))
        return [
            ModelVersions(
                model_profile_id=entry["model_profile_id"],
                display_name=entry.get("display_name", ""),
                returned=[
                    ReturnedModelOut(id=r.id, calls=r.calls)
                    for r in found.get(uuid.UUID(str(entry["model_profile_id"])), [])
                ],
                changed=changed_within(found.get(uuid.UUID(str(entry["model_profile_id"])), [])),
            )
            for entry in row.config["models"]
        ]

    async def _out(self, row: Experiment, numbers: dict[uuid.UUID, int] | None = None) -> ExperimentOut:
        numbers = numbers or await self._repo.prompt_numbers([row.prompt_version_id])
        progress: dict[uuid.UUID, ModelProgress] = {}
        for model_id, model, status, count, cost in await self._repo.progress(row.id):
            entry = progress.setdefault(model_id, ModelProgress(model_profile_id=model_id, model=model))
            entry.total += count
            entry.cost += cost or 0
            if status in (RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.SKIPPED):
                setattr(entry, status.value, getattr(entry, status.value) + count)
        scoring = None
        if row.status is ExperimentStatus.EVALUATING:
            answered = sum(p.succeeded + p.failed for p in progress.values())
            scored = await ScoreRepository(self._session).answers_scored(row.id)
            scoring = ScoringProgress(done=min(scored, answered), total=answered)
        eta = None
        if row.status is ExperimentStatus.RUNNING and row.started_at is not None:
            done = sum(p.succeeded + p.failed for p in progress.values())
            left = sum(p.total - p.succeeded - p.failed - p.skipped for p in progress.values())
            eta = eta_seconds(done, left, (utcnow() - row.started_at).total_seconds())
        named = (await self._repo.prompt_names([row.prompt_version_id])).get(row.prompt_version_id)
        return ExperimentOut(
            **{name: getattr(row, name) for name in ExperimentOut.model_fields if hasattr(row, name)},
            prompt_id=named[0] if named else None,
            prompt_name=named[1] if named else None,
            stop_reason=await self._repo.last_reason(row.id),
            progress=list(progress.values()),
            scoring=scoring,
            eta_seconds=eta,
            configuration=run_configuration(row, numbers.get(row.prompt_version_id)),
            model_versions=await self._model_versions(row),
        )


@dataclass(frozen=True)
class _PlanInputs:
    version: DatasetVersion
    items: list[tuple[uuid.UUID, dict[str, Any]]]
    profiles: list[ModelProfileOut]
    columns: list[Column]
    response_format: dict[str, Any] | None
    prompt: PromptVersionOut
    judge: dict[str, Any] | None
    judge_profile: ModelProfileOut | None
    judge_metrics: int
    judge_checks: int
    evaluator_set_version_id: uuid.UUID
    stored_judge: JudgeChoice | None
