"""
Failure drill for the engine: a worker is killed in the middle of a run. Its calls keep a lease that runs out, the lease
sweeper returns them to pending, the run finishes, no call is made twice, and the metrics page counts the expiries.
The killed worker looks like it does in the database: rows still "running" whose lease ran out, and no answer saved.
"""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import select, update

from app.core.container import Container
from app.core.jobs import InlineJobQueue
from app.core.metrics import LEASE_EXPIRIES
from app.core.security import utcnow
from app.modules.engine.models import Experiment, TestCaseRun
from app.modules.engine.schemas import RunStatus
from app.modules.engine.sweeper import LeaseSweeper
from app.modules.gateway.models import LLMCall
from tests.helpers import Session, approved_project

pytestmark = [pytest.mark.integration]

RUNS = 3
CASES = 3
KILLED = 4
EXPIRED_AGO = timedelta(seconds=5)
CALLS_KIND = "calls"


async def run_states(container: Container, experiment_id: str) -> dict[str, tuple[str, Any]]:
    async with container.database.sessions() as db:
        rows = (await db.execute(select(TestCaseRun.id, TestCaseRun.status, TestCaseRun.llm_call_id))).all()
    return {str(row.id): (row.status.value, row.llm_call_id) for row in rows}


async def experiment_status(container: Container, experiment_id: str) -> str:
    async with container.database.sessions() as db:
        experiment = await db.get(Experiment, experiment_id)
    assert experiment is not None
    return str(experiment.status)


async def lease_expiries(client: httpx.AsyncClient, kind: str) -> float:
    page = await client.get("/metrics")
    [value] = [
        s.value
        for family in text_string_to_metric_families(page.text)
        for s in family.samples
        if s.name == LEASE_EXPIRIES and s.labels == {"kind": kind}
    ]
    return value


async def test_a_worker_killed_mid_run_loses_its_lease_the_run_resumes_and_no_call_is_made_twice(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = await approved_project(client, session, jobs)
    held: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(jobs, "enqueue", lambda name, **kwargs: held.append((name, kwargs)))
    body = {"models": [{"model_profile_id": models["echo"], "runs": RUNS}]}
    started = await client.post(
        f"/api/v1/projects/{session.project_id}/experiments", json=body, headers=session.headers
    )
    assert started.status_code == 201, started.text
    experiment_id = started.json()["id"]
    monkeypatch.undo()

    async with container.database.sessions() as db:
        pending = list(
            (await db.scalars(select(TestCaseRun.id).where(TestCaseRun.experiment_id == experiment_id))).all()
        )
        assert len(pending) == RUNS * CASES
        await db.execute(
            update(TestCaseRun)
            .where(TestCaseRun.id.in_(pending[:KILLED]))
            .values(status=RunStatus.RUNNING, started_at=utcnow(), lease_expires_at=utcnow() - EXPIRED_AGO)
        )
        await db.commit()
    for name, kwargs in held:
        jobs.enqueue(name, **kwargs)
    await jobs.drain()

    assert await experiment_status(container, experiment_id) == "running"
    before = await run_states(container, experiment_id)
    assert sorted(status for status, _ in before.values()) == ["running"] * KILLED + ["succeeded"] * (
        RUNS * CASES - KILLED
    )
    answered = {run_id: call_id for run_id, (status, call_id) in before.items() if status == "succeeded"}

    async with container.database.sessions() as db:
        swept = await LeaseSweeper(db, container.settings, container.jobs, metrics=container.metrics).sweep()
    assert swept.calls == KILLED
    await jobs.drain()

    after = await run_states(container, experiment_id)
    assert {status for status, _ in after.values()} == {"succeeded"}
    assert {run_id: after[run_id][1] for run_id in answered} == answered
    assert await experiment_status(container, experiment_id) == "completed"
    async with container.database.sessions() as db:
        recorded = list(
            (await db.scalars(select(LLMCall.test_case_run_id).where(LLMCall.test_case_run_id.is_not(None)))).all()
        )
    assert sorted(map(str, recorded)) == sorted(after)
    assert await lease_expiries(client, CALLS_KIND) == KILLED
