"""
Early stopping at run time and its shadow log (ADR 0042, part 8). The rules live in `stopping.py`; this module
feeds them what the experiment has stored and acts on the answer.

* `off`: nothing happens.
* `shadow` (the default): everything runs as normal; the first time the rule would have stopped a subject, one
  `stop_decisions` row says where and why. A subject is a model with one parameter set.
* `on`: the same decision is recorded and, for `stop_runs`, the subject's remaining pending runs are skipped
  the way the budget cap skips pending calls (marked `early_stopped` so savings can count them).

`stop_runs` works while answers arrive. A run's value is "same answer as the case's run 1" (1.0 or 0.0), so
identical answers count as stable; a failed run is missing data and blocks stopping. Quality scores exist only
after the experiment is scored, so `drop_candidate` is replayed then (`record_after_scoring`), in case order,
and is recorded only: it never skips calls. It runs only with `drop_weak_candidates`.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.ids import uuid7
from app.modules.engine.models import Experiment, StopDecision, TestCaseRun
from app.modules.engine.savings import EARLY_STOPPED
from app.modules.engine.schemas import EarlyStopMode, OptimizationOptions, RunStatus, StopKind
from app.modules.engine.stopping import Outcome, first_drop_points, stop_runs
from app.modules.evaluation.metrics import CaseOutcome
from app.modules.planner.schemas import ShadowDecisionOut

SKIP_REASON = "Skipped by early stopping: {why}."


def options_of(experiment: Experiment) -> OptimizationOptions:
    return OptimizationOptions.model_validate(experiment.optimization or {})


def subject_name(model: str, param_set_key: str) -> str:
    return f"{model}#{param_set_key[:8]}"


async def recorded(session: AsyncSession, experiment_id: uuid.UUID, kind: StopKind, subject: str) -> bool:
    found = await session.scalar(
        select(StopDecision.id).where(
            StopDecision.experiment_id == experiment_id, StopDecision.kind == kind, StopDecision.subject == subject
        )
    )
    return found is not None


async def record_decision(
    session: AsyncSession, experiment_id: uuid.UUID, kind: StopKind, subject: str, would_stop_at: int, reason: str
) -> bool:
    """One row per subject; False when it was already recorded. Chunks run in separate sessions, so the check
    alone could race: the unique index decides, and a second insert is ignored."""
    if await recorded(session, experiment_id, kind, subject):
        return False
    inserted = await session.execute(
        insert(StopDecision)
        .values(
            id=uuid7(),
            experiment_id=experiment_id,
            kind=kind,
            subject=subject,
            would_stop_at=would_stop_at,
            reason=reason[:2000],
        )
        .on_conflict_do_nothing()
        .returning(StopDecision.id)
    )
    return inserted.scalar_one_or_none() is not None


async def shadow_decisions(session: AsyncSession, experiment_id: uuid.UUID) -> list[ShadowDecisionOut]:
    rows = await session.scalars(
        select(StopDecision).where(StopDecision.experiment_id == experiment_id).order_by(StopDecision.id)
    )
    return [
        ShadowDecisionOut(kind=r.kind.value, subject=r.subject, would_stop_at=r.would_stop_at, reason=r.reason)
        for r in rows
    ]


class EarlyStopping:
    """The hook the executor calls after each finished call (`await stopping.after_call(experiment, row)`)."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings

    async def after_call(self, experiment: Experiment, row: TestCaseRun) -> None:
        options = options_of(experiment)
        if options.early_stopping is EarlyStopMode.OFF or row.run_number < self._settings.stopping_min_runs:
            return
        subject = subject_name(row.model, row.param_set_key)
        if await recorded(self._session, experiment.id, StopKind.STOP_RUNS, subject):
            return
        found = await self._session.execute(
            select(TestCaseRun.dataset_item_id, TestCaseRun.run_number, TestCaseRun.status, TestCaseRun.raw_output)
            .where(
                TestCaseRun.experiment_id == experiment.id,
                TestCaseRun.model_profile_id == row.model_profile_id,
                TestCaseRun.param_set_key == row.param_set_key,
            )
            .order_by(TestCaseRun.run_number)
        )
        planned = 1
        by_case: dict[uuid.UUID, list[tuple[RunStatus, str | None]]] = defaultdict(list)
        for item, number, status, output in found.all():
            planned = max(planned, number)
            if status in (RunStatus.SUCCEEDED, RunStatus.FAILED):
                by_case[item].append((status, output))
        values: dict[str, Sequence[float | None]] = {
            str(item): [
                1.0
                if status is RunStatus.SUCCEEDED and output == runs[0][1]
                else None
                if status is RunStatus.FAILED
                else 0.0
                for status, output in runs
            ]
            for item, runs in by_case.items()
            if len(runs) >= self._settings.stopping_min_runs
        }
        decision = stop_runs(
            values,
            planned_runs=planned,
            min_runs=self._settings.stopping_min_runs,
            min_cases=self._settings.stopping_min_cases,
            confidence=self._settings.stopping_confidence,
        )
        if decision.outcome is not Outcome.STOP:
            return
        await record_decision(self._session, experiment.id, StopKind.STOP_RUNS, subject, decision.at, decision.reason)
        if options.early_stopping is EarlyStopMode.ON:
            await self._session.execute(
                update(TestCaseRun)
                .where(
                    TestCaseRun.experiment_id == experiment.id,
                    TestCaseRun.model_profile_id == row.model_profile_id,
                    TestCaseRun.param_set_key == row.param_set_key,
                    TestCaseRun.status == RunStatus.PENDING,
                    TestCaseRun.run_number > decision.at,
                )
                .values(
                    status=RunStatus.SKIPPED,
                    error_type=EARLY_STOPPED,
                    error_message=SKIP_REASON.format(why=decision.reason),
                )
            )
        await self._session.commit()


async def record_after_scoring(
    session: AsyncSession, settings: Settings, experiment: Experiment, outcomes: Sequence[CaseOutcome]
) -> None:
    """Replays the scored run in case order and logs where each clearly losing candidate (model) would have been
    dropped. Record only: the calls were already made. Needs `drop_weak_candidates` and a mode other than off."""
    options = options_of(experiment)
    if options.early_stopping is EarlyStopMode.OFF or not options.drop_weak_candidates:
        return
    sums: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for outcome in outcomes:
        if outcome.judged:  # an unscored answer is never evidence (ADR 0016)
            sums[outcome.model][str(outcome.dataset_item_id)].append(outcome.quality)
    scores: dict[str, dict[str, float | None]] = {
        model: {case: sum(q) / len(q) for case, q in cases.items()} for model, cases in sums.items()
    }
    order = sorted({str(o.dataset_item_id) for o in outcomes})
    dropped = first_drop_points(
        order, scores, min_cases=settings.stopping_min_cases, confidence=settings.stopping_confidence
    )
    for model, decision in dropped.items():
        await record_decision(session, experiment.id, StopKind.DROP_CANDIDATE, model, decision.at, decision.reason)
