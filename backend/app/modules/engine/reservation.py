"""
Budget reservation (ADR 0042, part 2): money is held before a call is sent, so calls in flight can never take the
spend past the cap together.

`max_call_cost` is the most one call can cost: the whole input at the full input price (no cache discount) plus the
largest answer at the output price; None when a price is unknown. `ReservationLedger` keeps the holds in
`budget_reservations`. `reserve` locks the experiment row, so across workers only one reservation is decided at a
time, and grants it only when `cap - spent - held` covers the amount. A call that succeeded is settled against its
real cost, one that clearly never reached the model is released, and one whose outcome is unknown (a timeout) stays
held as `ambiguous` and keeps counting against the cap until `release_stale` lets it go: when the call's outcome was
recorded, or after `engine_ambiguous_hold_s`. Every method opens its own short session, so a lock is never held while
a model is thinking.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import (
    CircuitOpen,
    ContentPolicyBlocked,
    InvalidParameter,
    ModelNotFound,
    ProviderAuthError,
    ProviderBadRequest,
    RateLimited,
    ValidationFailed,
)
from app.core.security import utcnow
from app.modules.engine.models import BudgetReservation, Experiment
from app.modules.engine.schemas import ReservationStatus
from app.modules.gateway.models import LLMCall
from app.modules.gateway.spend import SpendLimitReached
from app.modules.registry.schemas import ModelProfileOut

MILLION = Decimal(1_000_000)
OPEN = (ReservationStatus.HELD, ReservationStatus.AMBIGUOUS)
# Errors where the provider certainly did not process the request: the hold is given back
CLEAN_FAILURES = (
    ProviderAuthError,
    ProviderBadRequest,
    ContentPolicyBlocked,
    ModelNotFound,
    RateLimited,
    InvalidParameter,
    ValidationFailed,
    CircuitOpen,
    SpendLimitReached,
)


def max_call_cost(
    profile: ModelProfileOut, input_tokens: int, max_output_tokens: int | None, default_output_tokens: int
) -> Decimal | None:
    """The most this call can cost, or None when the model's price is unknown."""
    if profile.input_price_per_mtok is None or profile.output_price_per_mtok is None:
        return None
    output = max_output_tokens or profile.max_output_tokens or default_output_tokens
    return (input_tokens * profile.input_price_per_mtok + output * profile.output_price_per_mtok) / MILLION


def is_clean_failure(error: BaseException) -> bool:
    return isinstance(error, CLEAN_FAILURES)


@dataclass(frozen=True)
class Reservation:
    id: uuid.UUID
    amount: Decimal


class ReservationLedger:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def reserve(self, experiment_id: uuid.UUID, run_id: uuid.UUID | None, amount: Decimal) -> Reservation | None:
        """Hold `amount` when the cap leaves room for it, else None. The experiment row stays locked until the hold
        is saved, so two workers can never both take the last of the budget."""
        async with self._sessions() as session, session.begin():
            cap = await session.scalar(
                select(Experiment.budget_cap).where(Experiment.id == experiment_id).with_for_update()
            )
            if cap is None:
                return None
            spent = await session.scalar(
                select(func.coalesce(func.sum(LLMCall.cost), 0)).where(LLMCall.experiment_id == experiment_id)
            )
            held = await session.scalar(
                select(func.coalesce(func.sum(BudgetReservation.amount), 0)).where(
                    BudgetReservation.experiment_id == experiment_id, BudgetReservation.status.in_(OPEN)
                )
            )
            if Decimal(cap) - Decimal(spent or 0) - Decimal(held or 0) < amount:
                return None
            row = BudgetReservation(
                experiment_id=experiment_id, test_case_run_id=run_id, amount=amount, status=ReservationStatus.HELD
            )
            session.add(row)
            await session.flush()
            return Reservation(row.id, amount)

    async def settle(self, reservation: Reservation, actual_cost: Decimal | None) -> None:
        """The call finished: the hold becomes its real cost (the reserved amount when the cost is unknown)."""
        actual = reservation.amount if actual_cost is None else actual_cost
        await self._close(reservation, ReservationStatus.SETTLED, actual)

    async def release(self, reservation: Reservation) -> None:
        await self._close(reservation, ReservationStatus.RELEASED, None)

    async def mark_ambiguous(self, reservation: Reservation) -> None:
        """The outcome is unknown: keep holding the money."""
        async with self._sessions() as session, session.begin():
            await session.execute(
                update(BudgetReservation)
                .where(BudgetReservation.id == reservation.id, BudgetReservation.status == ReservationStatus.HELD)
                .values(status=ReservationStatus.AMBIGUOUS)
            )

    async def _close(self, reservation: Reservation, status: ReservationStatus, actual: Decimal | None) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                update(BudgetReservation)
                .where(BudgetReservation.id == reservation.id, BudgetReservation.status.in_(OPEN))
                .values(status=status, actual_amount=actual, settled_at=utcnow())
            )


async def release_stale(session: AsyncSession, now: datetime, hold_seconds: int) -> int:
    """Let go of holds nobody will settle: any hold older than `hold_seconds` (a worker died or a call timed out),
    and an ambiguous hold whose call has a recorded outcome (that cost is already counted as spent)."""
    outcome_known = exists().where(
        LLMCall.test_case_run_id == BudgetReservation.test_case_run_id,
        LLMCall.experiment_id == BudgetReservation.experiment_id,
    )
    result = await session.execute(
        update(BudgetReservation)
        .where(
            BudgetReservation.status.in_(OPEN),
            or_(
                BudgetReservation.created_at <= now - timedelta(seconds=hold_seconds),
                and_(BudgetReservation.status == ReservationStatus.AMBIGUOUS, outcome_known),
            ),
        )
        .values(status=ReservationStatus.RELEASED, settled_at=now)
    )
    return int(getattr(result, "rowcount", 0) or 0)
