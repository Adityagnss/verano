"""
Failure drills for the two services Verano depends on: Postgres and Valkey are restarted in the middle of work.
Valkey runs without persistence, the worst case: a restart loses everything it held. Both run on their own containers
(never the session ones), published on fixed host ports so a restart keeps the address. After a Postgres restart a held
run finishes with each call made once; after a Valkey restart calls go through and the rate limits start fresh.
"""

import asyncio
import socket
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import litellm
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from app.core.config import Settings
from app.core.container import Container
from app.core.jobs import InlineJobQueue
from app.main import create_app
from app.modules.engine.models import Experiment
from app.modules.gateway import service as gateway_service
from app.modules.gateway.models import LLMCall
from app.modules.gateway.plugins.mock_provider import install_mock_provider
from tests.helpers import ROOT, TEST_CONTAINER_LABELS, Session, add_credential, approved_project, compose_image, sign_up

pytestmark = [pytest.mark.integration]

READY_ATTEMPTS = 120
READY_POLL_S = 0.25
POSTGRES_PORT = 5432
VALKEY_PORT = 6379
VALKEY_WITHOUT_PERSISTENCE = "valkey-server --save '' --appendonly no"
RUNS = 3
CASES = 3
HeldJobs = list[tuple[str, dict[str, Any]]]


@dataclass
class Restartable:
    client: httpx.AsyncClient
    queue: InlineJobQueue
    container: Container
    postgres: PostgresContainer
    valkey: RedisContainer


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


async def wait_ready(container: Any, command_line: list[str]) -> None:
    for _ in range(READY_ATTEMPTS):
        if container.get_wrapped_container().exec_run(command_line).exit_code == 0:
            return
        await asyncio.sleep(READY_POLL_S)
    raise AssertionError(f"{command_line[0]} did not become ready")


async def restart(container: Any, command_line: list[str]) -> None:
    container.get_wrapped_container().restart()
    await wait_ready(container, command_line)


@pytest.fixture(scope="module")
async def restartable(settings: Settings) -> AsyncIterator[Restartable]:
    postgres = (
        PostgresContainer(compose_image("postgres"), driver="asyncpg")
        .with_kwargs(labels=TEST_CONTAINER_LABELS)
        .with_bind_ports(POSTGRES_PORT, free_port())
    )
    valkey = (
        RedisContainer(compose_image("valkey"))
        .with_kwargs(labels=TEST_CONTAINER_LABELS)
        .with_command(VALKEY_WITHOUT_PERSISTENCE)
        .with_bind_ports(VALKEY_PORT, free_port())
    )
    with postgres, valkey:
        own = settings.model_copy(
            update={
                "database_url": postgres.get_connection_url(),
                "valkey_url": f"redis://{valkey.get_container_host_ip()}:{valkey.get_exposed_port(VALKEY_PORT)}/0",
            }
        )
        alembic = Config(str(ROOT / "alembic.ini"))
        alembic.set_main_option("script_location", str(ROOT / "migrations"))
        alembic.attributes["database_url"] = own.database_url
        await asyncio.to_thread(command.upgrade, alembic, "head")
        litellm.disable_aiohttp_transport = True
        install_mock_provider(own)
        queue = InlineJobQueue()
        app = create_app(own, jobs=queue)
        async with app.router.lifespan_context(app):
            queue.container = app.state.container
            gateway_service._BREAKER = None
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="https://verano.test") as http:
                yield Restartable(http, queue, app.state.container, postgres, valkey)
            await queue.drain()
        gateway_service._BREAKER = None


async def test_a_run_cut_by_a_postgres_restart_finishes_afterwards_with_each_call_made_once(
    restartable: Restartable, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, queue, container = restartable.client, restartable.queue, restartable.container
    headers = await sign_up(client, f"owner-{uuid.uuid4().hex[:8]}@example.com")
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    project = await client.post("/api/v1/projects", json={"name": "Support triage"}, headers=headers)
    session = Session(headers=headers, user_id=uuid.UUID(me["user"]["id"]), project_id=uuid.UUID(project.json()["id"]))
    models = await approved_project(client, session, queue)
    held: HeldJobs = []
    monkeypatch.setattr(queue, "enqueue", lambda name, **kwargs: held.append((name, kwargs)))
    body = {"models": [{"model_profile_id": models["echo"], "runs": RUNS}]}
    started = await client.post(f"/api/v1/projects/{session.project_id}/experiments", json=body, headers=headers)
    assert started.status_code == 201, started.text
    experiment_id = started.json()["id"]
    monkeypatch.undo()

    await restart(restartable.postgres, ["pg_isready", "-U", restartable.postgres.username])
    for name, kwargs in held:
        queue.enqueue(name, **kwargs)
    await queue.drain()

    async with container.database.sessions() as db:
        experiment = await db.get(Experiment, experiment_id)
        calls = list(
            (await db.scalars(select(LLMCall.test_case_run_id).where(LLMCall.test_case_run_id.is_not(None)))).all()
        )
        distinct = await db.scalar(
            select(func.count(func.distinct(LLMCall.test_case_run_id))).where(LLMCall.test_case_run_id.is_not(None))
        )
    assert experiment is not None and experiment.status == "completed"
    assert len(calls) == RUNS * CASES == distinct


async def test_after_a_valkey_restart_calls_go_through_and_rate_limits_start_fresh(restartable: Restartable) -> None:
    client, container = restartable.client, restartable.container
    headers = await sign_up(client, f"owner-{uuid.uuid4().hex[:8]}@example.com")
    project = await client.post("/api/v1/projects", json={"name": "Support triage"}, headers=headers)
    session = Session(headers=headers, user_id=uuid.uuid4(), project_id=uuid.UUID(project.json()["id"]))
    credential = await add_credential(client, session, "mock")
    body = {
        "credential_id": credential["id"],
        "model": "echo",
        "messages": [{"role": "user", "content": "hello gateway"}],
    }
    url = f"/api/v1/projects/{session.project_id}/llm-calls"
    assert (await client.post(url, json=body, headers=headers)).status_code == 200
    assert await container.valkey.keys("*")

    await restart(restartable.valkey, ["valkey-cli", "ping"])
    assert not await container.valkey.keys("*")

    assert (await client.post(url, json=body, headers=headers)).status_code == 200
    assert (await client.get("/metrics")).status_code == 200
