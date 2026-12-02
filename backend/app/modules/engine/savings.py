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
    cached_sum, written_sum, cost, unknown = (
        await session.execute(
            select(
                func.coalesce(func.sum(LLMCall.cached_input_tokens), 0),
                func.coalesce(func.sum(LLMCall.cache_write_tokens), 0),
                func.sum(LLMCall.cost),
                func.count().filter(LLMCall.cost.is_(None)),
            ).where(LLMCall.experiment_id == experiment.id)
        )
    ).one()
    cached, written = int(cached_sum or 0), int(written_sum or 0)
    actual = None if cost is None or unknown else Decimal(cost)  # any call of unknown price: the total is unknown
    estimate = (experiment.estimate or {}).get("total_cost")
    return SavingsOut(
        calls_avoided=reused + stopped + judge_skipped,
        reused_answers=reused,
        judge_skipped=judge_skipped,
        cached_input_tokens=cached,
        cache_write_tokens=written,
        estimated_cost=None if estimate is None else Decimal(str(estimate)),
        actual_cost=actual,
        saved_usd=await _saved(session, experiment.id, reused),
        caching_used=cached > 0 or written > 0,
    )


async def _saved(session: AsyncSession, experiment_id: uuid.UUID, reused: int) -> Decimal | None:
    """Money not spent on reused answers: their number times the average cost of the experiment's own live model
    calls (never the reused runs themselves), only when every one of those calls has a known cost. Nothing reused,
    or any unknown: None."""
    if not reused:
        return None
    count, known, total = (
        await session.execute(
            select(func.count(), func.count(TestCaseRun.cost), func.sum(TestCaseRun.cost)).where(
                TestCaseRun.experiment_id == experiment_id,
                TestCaseRun.status == RunStatus.SUCCEEDED,
                TestCaseRun.attempts > 0,  # a reused run (attempts = 0, cost 0) is not a sample of a call's cost
            )
        )
    ).one()
    if not count or known != count or total is None:
        return None
    return Decimal(total) / count * reused
