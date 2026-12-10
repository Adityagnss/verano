"""Integration test for what the engine reports about itself: the time to the first answer of a run."""

import httpx
import pytest
from prometheus_client.parser import text_string_to_metric_families

from app.core.jobs import InlineJobQueue
from tests.helpers import Session, approved_project

pytestmark = [pytest.mark.integration]


async def test_the_first_answer_of_a_run_is_timed_once(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue
) -> None:
    models = await approved_project(client, session, jobs)
    body = {"models": [{"model_profile_id": models["echo"], "runs": 3}]}
    started = await client.post(
        f"/api/v1/projects/{session.project_id}/experiments", json=body, headers=session.headers
    )
    assert started.status_code == 201, started.text
    await jobs.drain()

    page = await client.get("/metrics")
    counts = [
        s.value
        for family in text_string_to_metric_families(page.text)
        for s in family.samples
        if s.name == "verano_time_to_first_result_seconds_count"
    ]
    assert counts == [1]
