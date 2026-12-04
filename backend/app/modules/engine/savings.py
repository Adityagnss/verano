"""
What an experiment saved (ADR 0042, part 9): calls avoided, cached tokens, estimated against actual cost.

Every number is counted from stored rows. A cost that is unknown stays None, never 0, and `saved_usd` is given
only when it can be computed from recorded figures; otherwise it is None.
"""

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.engine.models import Experiment, TestCaseRun
from app.modules.engine.schemas import RunStatus
from app.modules.evaluation.models import Score
from app.modules.gateway.models import LLMCall
from app.modules.planner.schemas import SavingsOut
from app.modules.registry.domain import PER_MILLION
from app.modules.registry.models import ModelProfile

# Marker on a run skipped by early stopping (set by `shadow.py`), so it is told apart from a budget-cap skip
EARLY_STOPPED = "early_stopped"
# A judge check that was not run because the answer already failed a hard check (set by scoring)
NOT_JUDGED_PREFIX = "not judged: failed"


async def reused_run_count(session: AsyncSession, experiment_id: uuid.UUID) -> int:
    """How many runs were answered from a stored answer instead of a model call.

    Contract with the answer-reuse code (executor `_reuse`): a reused run is a succeeded run recorded with
    `attempts = 0`, because no model call was made for it."""
    count = await session.scalar(
        select(func.count()).where(
            TestCaseRun.experiment_id == experiment_id,
            TestCaseRun.status == RunStatus.SUCCEEDED,
            TestCaseRun.attempts == 0,
        )
    )
    return int(count or 0)


async def savings(session: AsyncSession, experiment: Experiment) -> SavingsOut:
    reused = await reused_run_count(session, experiment.id)
    stopped = int(
        await session.scalar(
            select(func.count()).where(
                TestCaseRun.experiment_id == experiment.id,
                TestCaseRun.status == RunStatus.SKIPPED,
                TestCaseRun.error_type == EARLY_STOPPED,
            )
        )
        or 0
    )
    judge_skipped = int(
        await session.scalar(
            select(func.count()).where(Score.experiment_id == experiment.id, Score.reason.like(f"{NOT_JUDGED_PREFIX}%"))
        )
        or 0
    )
    cached_sum, written_sum, cost, unknown, calls = (
        await session.execute(
            select(
                func.coalesce(func.sum(LLMCall.cached_input_tokens), 0),
                func.coalesce(func.sum(LLMCall.cache_write_tokens), 0),
                func.sum(LLMCall.cost),
                func.count().filter(LLMCall.cost.is_(None)),
                func.count(),
            ).where(LLMCall.experiment_id == experiment.id)
        )
    ).one()
    cached, written = int(cached_sum or 0), int(written_sum or 0)
    if not calls:
        actual = Decimal(0) if await _finished_runs(session, experiment.id) else None  # every answer reused or skipped
    else:
        actual = None if cost is None or unknown else Decimal(cost)  # any call of unknown price: the total is unknown
    estimate = (experiment.estimate or {}).get("total_cost")
    parts = [await _saved(session, experiment, reused), await _cache_saved(session, experiment.id)]
    known = [part for part in parts if part is not None]
    return SavingsOut(
        calls_avoided=reused + stopped + judge_skipped,
        reused_answers=reused,
        judge_skipped=judge_skipped,
        cached_input_tokens=cached,
        cache_write_tokens=written,
        estimated_cost=None if estimate is None else Decimal(str(estimate)),
        actual_cost=actual,
        saved_usd=sum(known, Decimal(0)) if known else None,
        caching_used=cached > 0 or written > 0,
    )


async def _finished_runs(session: AsyncSession, experiment_id: uuid.UUID) -> bool:
    count = await session.scalar(
        select(func.count()).where(
            TestCaseRun.experiment_id == experiment_id,
            TestCaseRun.status.in_([RunStatus.SUCCEEDED, RunStatus.SKIPPED]),
        )
    )
    return bool(count)


async def _saved(session: AsyncSession, experiment: Experiment, reused: int) -> Decimal | None:
    """Money not spent on reused answers: per model, the reused count times the average cost of live calls for the
    same prompt version and model. This experiment's own live calls come first; when it reused every answer, the
    project's earlier live runs of that prompt version and model are used. Reused runs (attempts = 0, cost 0) are
    never a sample. Nothing reused, or a model with no fully priced sample: None."""
    if not reused:
        return None
    per_model = (
        await session.execute(
            select(TestCaseRun.model_profile_id, func.count())
            .where(
                TestCaseRun.experiment_id == experiment.id,
                TestCaseRun.status == RunStatus.SUCCEEDED,
                TestCaseRun.attempts == 0,
            )
            .group_by(TestCaseRun.model_profile_id)
        )
    ).all()
    total = Decimal(0)
    for profile_id, count in per_model:
        average = await _average_live_cost(session, experiment, profile_id, own=True)
        if average is None:
            average = await _average_live_cost(session, experiment, profile_id, own=False)
        if average is None:
            return None
        total += average * count
    return total


async def _average_live_cost(
    session: AsyncSession, experiment: Experiment, profile_id: uuid.UUID | None, own: bool
) -> Decimal | None:
    scope = (
        TestCaseRun.experiment_id == experiment.id
        if own
        else TestCaseRun.experiment_id.in_(
            select(Experiment.id).where(Experiment.project_id == experiment.project_id, Experiment.id != experiment.id)
        )
    )
    count, known, total = (
        await session.execute(
            select(func.count(), func.count(TestCaseRun.cost), func.sum(TestCaseRun.cost)).where(
                scope,
                TestCaseRun.prompt_version_id == experiment.prompt_version_id,
                TestCaseRun.model_profile_id == profile_id,
                TestCaseRun.status == RunStatus.SUCCEEDED,
                TestCaseRun.attempts > 0,
            )
        )
    ).one()
    if not count or known != count or total is None:
        return None
    return Decimal(total) / count


async def _cache_saved(session: AsyncSession, experiment_id: uuid.UUID) -> Decimal | None:
    """What prompt caching saved, from each call's recorded cache tokens and its model's stored prices: cached tokens
    at (input - read) price, less written tokens at the write premium (write - input). None when nothing was cached
    or a price it needs is unknown."""
    rows = (
        await session.execute(
            select(
                func.coalesce(func.sum(LLMCall.cached_input_tokens), 0),
                func.coalesce(func.sum(LLMCall.cache_write_tokens), 0),
                ModelProfile.input_price_per_mtok,
                ModelProfile.cache_read_price_per_mtok,
                ModelProfile.cache_write_price_per_mtok,
            )
            .join(
                ModelProfile,
                (ModelProfile.credential_id == LLMCall.credential_id) & (ModelProfile.litellm_model == LLMCall.model),
                isouter=True,
            )
            .where(LLMCall.experiment_id == experiment_id)
            .group_by(
                ModelProfile.input_price_per_mtok,
                ModelProfile.cache_read_price_per_mtok,
                ModelProfile.cache_write_price_per_mtok,
            )
        )
    ).all()
    saved, any_cache = Decimal(0), False
    for cached, written, price, read, write in rows:
        if not cached and not written:
            continue
        any_cache = True
        if price is None or (cached and read is None):
            return None
        saved += Decimal(cached or 0) * (price - (read or 0)) / PER_MILLION
        saved -= Decimal(written or 0) * ((write or price) - price) / PER_MILLION
    return saved if any_cache else None
