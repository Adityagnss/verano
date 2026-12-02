"""
Integration tests for budget reservation (ADR 0042, part 2) on real Postgres: the ledger's arithmetic, the key safety
property (concurrent reservations never hold more than the cap), the sweeper's release of stale holds, and the
executor's use of it on the mock provider.
"""

import asyncio
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, func, select, update

from app.core.container import Container
from app.core.errors import ProviderAuthError, ProviderTimeout
from app.core.jobs import InlineJobQueue
from app.core.security import utcnow
from app.modules.engine.executor import ChunkExecutor
from app.modules.engine.models import BudgetReservation, Experiment, TestCaseRun
from app.modules.engine.reservation import ReservationLedger, release_stale
from app.modules.engine.schemas import ReservationStatus
from app.modules.gateway.models import LLMCall
from app.modules.gateway.schemas import CallPurpose, CallStatus
from app.modules.gateway.service import GatewayService
from app.modules.registry.models import ModelProfile
from tests.helpers import Session, approved_project

pytestmark = [pytest.mark.integration]
RUN_CALLS = select(func.count()).select_from(LLMCall).where(LLMCall.test_case_run_id.is_not(None))


def url(session: Session, path: str = "") -> str:
    return f"/api/v1/projects/{session.project_id}/experiments{path}"


async def paused_experiment(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    models: dict[str, str],
    **body: Any,
) -> str:
    """An experiment row with a clean ledger: it ran, then its calls and holds are wiped, so a test starts with the
    whole cap free and decides every hold itself."""
    payload = {"models": [{"model_profile_id": models["echo"], "runs": 1}], **body}
    created = await client.post(url(session), json=payload, headers=session.headers)
    assert created.status_code == 201, created.text
    experiment_id: str = created.json()["id"]
    await jobs.drain()
    async with container.database.sessions() as db, db.begin():
        await db.execute(delete(LLMCall).where(LLMCall.experiment_id == uuid.UUID(experiment_id)))
        await db.execute(delete(BudgetReservation).where(BudgetReservation.experiment_id == uuid.UUID(experiment_id)))
        await db.execute(
            update(TestCaseRun).where(TestCaseRun.experiment_id == uuid.UUID(experiment_id)).values(status="pending")
        )
    return experiment_id


async def totals(container: Container, experiment_id: str) -> dict[str, Decimal]:
    async with container.database.sessions() as db:
        rows = await db.execute(
            select(BudgetReservation.status, func.coalesce(func.sum(BudgetReservation.amount), 0))
            .where(BudgetReservation.experiment_id == experiment_id)
            .group_by(BudgetReservation.status)
        )
        return {status.value: Decimal(total) for status, total in rows.all()}


async def test_the_ledger_reserves_under_the_cap_refuses_over_it_and_settles_and_releases(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    experiment_id = await paused_experiment(client, session, jobs, container, models, budget_cap="1")
    ledger = ReservationLedger(container.database.sessions)
    eid = uuid.UUID(experiment_id)

    first = await ledger.reserve(eid, None, Decimal("0.6"))
    assert first is not None
    assert await ledger.reserve(eid, None, Decimal("0.5")) is None  # 1 - 0 - 0.6 = 0.4 left
    second = await ledger.reserve(eid, None, Decimal("0.4"))  # exactly what is left
    assert second is not None
    assert await ledger.reserve(eid, None, Decimal("0.0001")) is None

    await ledger.settle(first, Decimal("0.1"))  # the real cost was lower: the rest of the hold is given back...
    async with container.database.sessions() as db:
        # ...but the settled money counts as spent only through llm_calls, so a settled row no longer holds anything
        row = await db.get(BudgetReservation, first.id)
        assert row is not None and row.status is ReservationStatus.SETTLED and row.actual_amount == Decimal("0.1")
    await ledger.release(second)
    assert (await totals(container, experiment_id)).get("held", Decimal(0)) == 0
    assert await ledger.reserve(eid, None, Decimal("1")) is not None  # all the cap is free again


async def test_an_ambiguous_hold_keeps_counting_against_the_cap(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    experiment_id = await paused_experiment(client, session, jobs, container, models, budget_cap="1")
    ledger = ReservationLedger(container.database.sessions)
    eid = uuid.UUID(experiment_id)
    held = await ledger.reserve(eid, None, Decimal("0.9"))
    assert held is not None
    await ledger.mark_ambiguous(held)
    assert await ledger.reserve(eid, None, Decimal("0.2")) is None
    assert (await totals(container, experiment_id)) == {"ambiguous": Decimal("0.9")}


async def test_concurrent_reservations_near_the_cap_never_hold_more_than_the_cap(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    experiment_id = await paused_experiment(client, session, jobs, container, models, budget_cap="1")
    eid = uuid.UUID(experiment_id)
    # every call has its own ledger and so its own session, like separate workers
    ledgers = [ReservationLedger(container.database.sessions) for _ in range(12)]
    outcomes = await asyncio.gather(*(ledger.reserve(eid, None, Decimal("0.3")) for ledger in ledgers))
    granted = [o for o in outcomes if o is not None]
    assert len(granted) == 3  # 0.9 fits, a fourth 0.3 would take 1.2
    assert sum(held.amount for held in granted) <= Decimal(1)
    assert sum((await totals(container, experiment_id)).values()) <= Decimal(1)


async def test_the_sweeper_releases_an_ambiguous_hold_once_the_call_is_recorded_or_the_wait_is_over(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    experiment_id = await paused_experiment(client, session, jobs, container, models, budget_cap="1")
    eid = uuid.UUID(experiment_id)
    ledger = ReservationLedger(container.database.sessions)
    async with container.database.sessions() as db:
        runs = list((await db.scalars(select(TestCaseRun).where(TestCaseRun.experiment_id == eid))).all())
    recorded, silent = runs[0], runs[1]
    holds = [await ledger.reserve(eid, run.id, Decimal("0.1")) for run in (recorded, silent)]
    assert all(holds)
    for held in holds:
        assert held is not None
        await ledger.mark_ambiguous(held)
    now = utcnow()
    async with container.database.sessions() as db, db.begin():
        # nothing is stale yet and no call is recorded: both holds stay
        assert await release_stale(db, now, 900) == 0
        db.add(
            LLMCall(
                project_id=session.project_id,
                experiment_id=eid,
                test_case_run_id=recorded.id,
                purpose=CallPurpose.TEST_RUN,
                status=CallStatus.FAILED,
                provider="mock",
                model="echo",
                params={},
                request_messages=[],
                labels={},
                attempts=1,
                trace_id="0" * 32,
                span_id="0" * 16,
                started_at=now,
                completed_at=now,
            )
        )
    async with container.database.sessions() as db, db.begin():
        assert await release_stale(db, now, 900) == 1  # the call has an outcome: its hold is let go
    assert await totals(container, experiment_id) == {"released": Decimal("0.1"), "ambiguous": Decimal("0.1")}
    async with container.database.sessions() as db, db.begin():
        assert await release_stale(db, now + timedelta(seconds=901), 900) == 1  # the wait is over for the other
    assert await totals(container, experiment_id) == {"released": Decimal("0.2")}


async def test_held_money_of_an_old_dead_worker_is_released_by_age_and_a_young_one_is_kept(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    experiment_id = await paused_experiment(client, session, jobs, container, models, budget_cap="1")
    eid = uuid.UUID(experiment_id)
    ledger = ReservationLedger(container.database.sessions)
    old = await ledger.reserve(eid, None, Decimal("0.1"))
    young = await ledger.reserve(eid, None, Decimal("0.2"))
    assert old is not None and young is not None
    async with container.database.sessions() as db, db.begin():
        await db.execute(
            update(BudgetReservation)
            .where(BudgetReservation.id == old.id)
            .values(created_at=utcnow() - timedelta(seconds=1000))
        )
    async with container.database.sessions() as db, db.begin():
        assert await release_stale(db, utcnow(), 900) == 1
    assert await totals(container, experiment_id) == {"released": Decimal("0.1"), "held": Decimal("0.2")}


# The executor ------------------------------------------------------------------------------------------------------


async def test_without_a_cap_no_reservation_is_made(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    created = await client.post(
        url(session), json={"models": [{"model_profile_id": models["echo"], "runs": 2}]}, headers=session.headers
    )
    await jobs.drain()
    done = (await client.get(url(session, f"/{created.json()['id']}"), headers=session.headers)).json()
    assert done["status"] == "completed" and done["progress"][0]["succeeded"] == 6
    async with container.database.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(BudgetReservation)) == 0


async def test_a_cap_that_covers_the_run_settles_every_hold_and_leaves_nothing_held(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    created = await client.post(
        url(session),
        json={"models": [{"model_profile_id": models["echo"], "runs": 2}], "budget_cap": "5"},
        headers=session.headers,
    )
    await jobs.drain()
    assert (await totals(container, created.json()["id"])).keys() == {"settled"}
    async with container.database.sessions() as db:
        rows = list((await db.scalars(select(BudgetReservation))).all())
    assert len(rows) == 6 and all(r.actual_amount is not None and r.actual_amount <= r.amount for r in rows)


async def test_a_call_that_cannot_be_reserved_goes_back_to_pending_and_the_run_pauses(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    created = await client.post(
        url(session),
        json={"models": [{"model_profile_id": models["echo"], "runs": 2}], "budget_cap": "0.0000001"},
        headers=session.headers,
    )
    await jobs.drain()
    experiment = (await client.get(url(session, f"/{created.json()['id']}"), headers=session.headers)).json()
    assert experiment["status"] == "paused" and "budget cap" in experiment["stop_reason"]
    async with container.database.sessions() as db:
        statuses = {r.status.value for r in (await db.scalars(select(TestCaseRun))).all()}
        assert await db.scalar(RUN_CALLS) == 0  # nothing was dispatched
    assert statuses == {"pending"}


async def test_with_pause_at_cap_off_an_unreservable_call_stops_the_run_as_budget_reached(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(container.settings, "engine_pause_at_cap", False)
    models = await approved_project(client, session, jobs)
    created = await client.post(
        url(session),
        json={"models": [{"model_profile_id": models["echo"], "runs": 1}], "budget_cap": "0.0000001"},
        headers=session.headers,
    )
    await jobs.drain()
    experiment = (await client.get(url(session, f"/{created.json()['id']}"), headers=session.headers)).json()
    assert experiment["status"] == "cancelled"
    assert "reached" in experiment["stop_reason"]


async def test_an_unknown_price_with_a_cap_pauses_with_the_plain_message_and_sends_nothing(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    experiment_id = await paused_experiment(client, session, jobs, container, models)
    eid = uuid.UUID(experiment_id)
    # the price is gone and a cap is set: the run must not guess a cost
    async with container.database.sessions() as db, db.begin():
        await db.execute(
            update(ModelProfile)
            .where(ModelProfile.id == uuid.UUID(models["echo"]))
            .values(input_price_per_mtok=None, output_price_per_mtok=None)
        )
        await db.execute(update(Experiment).where(Experiment.id == eid).values(budget_cap=Decimal(5), status="running"))
    run_ids = await pending_runs(container, eid)
    async with container.database.sessions() as db:
        await ChunkExecutor.from_container(db, container).run_chunk(eid, run_ids)
    experiment = (await client.get(url(session, f"/{experiment_id}"), headers=session.headers)).json()
    assert experiment["status"] == "paused" and "price" in experiment["stop_reason"]
    async with container.database.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(LLMCall).where(LLMCall.experiment_id == eid)) == 0
        assert await db.scalar(select(func.count()).select_from(BudgetReservation)) == 0


async def pending_runs(container: Container, eid: uuid.UUID) -> list[uuid.UUID]:
    async with container.database.sessions() as db:
        rows = await db.scalars(select(TestCaseRun.id).where(TestCaseRun.experiment_id == eid))
        return list(rows.all())


async def test_a_timeout_leaves_the_hold_ambiguous_but_an_auth_error_releases_it(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = await approved_project(client, session, jobs)
    real = GatewayService.complete_target
    seen: list[int] = []

    async def failing(self: GatewayService, *args: Any, **kwargs: Any) -> Any:
        seen.append(1)
        if len(seen) == 1:
            raise ProviderTimeout("timed out")
        if len(seen) == 2:
            raise ProviderAuthError("bad key")
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(GatewayService, "complete_target", failing)
    created = await client.post(
        url(session),
        json={"models": [{"model_profile_id": models["echo"], "runs": 1}], "budget_cap": "5"},
        headers=session.headers,
    )
    await jobs.drain()
    async with container.database.sessions() as db:
        rows = list((await db.scalars(select(BudgetReservation).order_by(BudgetReservation.created_at))).all())
    by_status = sorted(r.status.value for r in rows)
    assert by_status == ["ambiguous", "released", "settled"]
    assert created.status_code == 201


async def test_a_chunk_delivered_twice_repeats_no_finished_call_and_reserves_nothing_twice(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    created = await client.post(
        url(session),
        json={"models": [{"model_profile_id": models["echo"], "runs": 1}], "budget_cap": "5"},
        headers=session.headers,
    )
    await jobs.drain()
    eid = uuid.UUID(created.json()["id"])
    async with container.database.sessions() as db:
        run_ids = [r.id for r in (await db.scalars(select(TestCaseRun).where(TestCaseRun.experiment_id == eid))).all()]
        await db.execute(update(Experiment).where(Experiment.id == eid).values(status="running"))
        await db.commit()
    async with container.database.sessions() as db:
        await ChunkExecutor.from_container(db, container).run_chunk(eid, run_ids)  # the same chunk again
    async with container.database.sessions() as db:
        assert await db.scalar(RUN_CALLS) == 3
        assert await db.scalar(select(func.count()).select_from(BudgetReservation)) == 3


async def test_resuming_with_a_cap_at_or_below_what_was_spent_is_refused(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    experiment_id = await paused_experiment(client, session, jobs, container, models, budget_cap="1")
    eid = uuid.UUID(experiment_id)
    now = utcnow()
    async with container.database.sessions() as db, db.begin():
        db.add(
            LLMCall(
                project_id=session.project_id,
                experiment_id=eid,
                test_case_run_id=uuid.uuid4(),
                purpose=CallPurpose.TEST_RUN,
                status=CallStatus.SUCCEEDED,
                provider="mock",
                model="echo",
                params={},
                request_messages=[],
                labels={},
                attempts=1,
                cost=Decimal("0.5"),
                trace_id="0" * 32,
                span_id="0" * 16,
                started_at=now,
                completed_at=now,
            )
        )
        await db.execute(update(Experiment).where(Experiment.id == eid).values(status="paused"))
    refused = await client.post(
        url(session, f"/{experiment_id}/resume"), json={"budget_cap": "0.5"}, headers=session.headers
    )
    assert refused.status_code == 422 and "Raise the budget cap" in refused.text
