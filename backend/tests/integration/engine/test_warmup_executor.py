"""The executor's warm-up scheduling on the mock provider (ADR 0042, part 4): the order calls reach the provider."""

import asyncio
from typing import Any

import httpx
import pytest

from app.core.jobs import InlineJobQueue
from app.modules.gateway.domain import CachePlan
from app.modules.gateway.plugins.mock_provider import MockLLM
from app.modules.gateway.service import GatewayService
from tests.helpers import Session, approved_project

pytestmark = [pytest.mark.integration]


@pytest.fixture
def timeline(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    events: list[str] = []
    real = MockLLM.acompletion

    async def slow(self: MockLLM, model: str, *args: Any, **kwargs: Any) -> Any:
        events.append("begin")
        await asyncio.sleep(0.05)
        try:
            return await real(self, model, *args, **kwargs)
        finally:
            events.append("end")

    monkeypatch.setattr(MockLLM, "acompletion", slow)
    return events


async def run(client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, models: dict[str, str]) -> None:
    body = {"models": [{"model_profile_id": models["echo"], "runs": 1}]}
    created = await client.post(
        f"/api/v1/projects/{session.project_id}/experiments", json=body, headers=session.headers
    )
    assert created.status_code == 201, created.text
    await jobs.drain()


def plan(pays_off: bool, warm: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    async def cache_plan(self: GatewayService, target: Any, messages: Any, planned: int) -> CachePlan:
        return CachePlan(pays_off, "shared-prefix", 100, "test")

    async def is_warm(self: GatewayService, prefix_key: str) -> bool:
        return warm

    monkeypatch.setattr(GatewayService, "cache_plan", cache_plan)
    monkeypatch.setattr(GatewayService, "is_warm", is_warm)


async def test_a_cold_paying_prefix_runs_one_call_to_the_end_before_the_others_begin(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    timeline: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = await approved_project(client, session, jobs)
    timeline.clear()
    plan(True, False, monkeypatch)
    await run(client, session, jobs, models)
    assert timeline.count("begin") == 3
    assert timeline[:2] == ["begin", "end"]  # one call alone first
    assert timeline[2:4] == ["begin", "begin"]  # then the rest together


@pytest.mark.parametrize(("pays_off", "warm"), [(True, True), (False, False)])
async def test_a_warm_or_non_caching_prefix_dispatches_every_call_at_once(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    timeline: list[str],
    monkeypatch: pytest.MonkeyPatch,
    pays_off: bool,
    warm: bool,
) -> None:
    models = await approved_project(client, session, jobs)
    timeline.clear()
    plan(pays_off, warm, monkeypatch)
    await run(client, session, jobs, models)
    assert timeline[:3] == ["begin", "begin", "begin"]
