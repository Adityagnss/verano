"""The metrics page: public, Prometheus text, request times by route template, queue depth per queue."""

import httpx
import pytest
from fastapi import FastAPI
from prometheus_client.parser import text_string_to_metric_families

from app.core.container import Container
from tests.helpers import Session

pytestmark = pytest.mark.integration


async def test_the_metrics_page_needs_no_sign_in_and_shows_request_times_by_route_and_queue_depth(
    client: httpx.AsyncClient, session: Session, container: Container, app: FastAPI
) -> None:
    await client.get("/api/v1/projects", headers=session.headers)
    await container.valkey.rpush("evaluation", b"x", b"y", b"z")

    page = await client.get("/metrics")

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/plain")
    found = {
        (s.name, tuple(sorted(s.labels.items()))): s.value
        for family in text_string_to_metric_families(page.text)
        for s in family.samples
    }
    request = (("method", "GET"), ("route", "/api/v1/projects"), ("status", "2xx"))
    assert found[("verano_http_request_duration_seconds_count", request)] == 1
    assert found[("verano_queue_depth", (("queue", "evaluation"),))] == 3
    assert "/metrics" not in app.openapi()["paths"]
