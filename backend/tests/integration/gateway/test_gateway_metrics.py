"""
Integration tests for what the gateway reports about itself: its numbers on the metrics page and its trace span.

Retry and limiter waits run on a fake clock, as in test_gateway.py. The span test is the only test that sets the
process's tracer provider (it can be set once); an in-memory exporter collects what the gateway opens.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client.parser import text_string_to_metric_families

from app.core.config import Settings
from app.core.container import Container
from app.core.errors import CircuitOpen, ProviderError
from app.core.metrics import ValkeyMetricsSink
from app.modules.gateway.breaker import CircuitBreaker
from app.modules.gateway.plugins.rate_limiter import ValkeyRateLimiter
from app.modules.gateway.schemas import CallContext, CallPurpose, Message
from app.modules.gateway.service import GatewayService, adaptive_policy
from app.modules.registry.service import RegistryService
from tests.helpers import Session, add_credential

pytestmark = [pytest.mark.integration, pytest.mark.gateway]

MOCK = {"provider": "mock"}


@dataclass
class FakeClock:
    now_s: float = 1_000_000.0
    sleeps: list[float] = field(default_factory=list)

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 3))
        self.now_s += seconds

    def now_ms(self) -> float:
        return self.now_s * 1000


@dataclass
class Kit:
    registry: RegistryService
    limiter: ValkeyRateLimiter
    clock: FakeClock
    container: Container
    settings: Settings
    credential_id: uuid.UUID
    context: CallContext

    def gateway(self, **extra: Any) -> GatewayService:
        sink = ValkeyMetricsSink(self.container.valkey, self.settings.metrics_latency_buckets_s)
        return GatewayService(
            self.registry,
            self.limiter,
            self.container.database.sessions,
            self.settings,
            sleep=self.clock.sleep,
            jitter=lambda: 0.0,
            metrics=sink,
            **extra,
        )

    async def call(self, gateway: GatewayService, model: str) -> Any:
        messages = [Message(role="user", content="hello")]
        return await gateway.complete(model, messages, {}, self.credential_id, CallPurpose.TEST_RUN, self.context)


@pytest.fixture
async def kit(
    client: httpx.AsyncClient, session: Session, container: Container, settings: Settings
) -> AsyncIterator[Kit]:
    credential = await add_credential(client, session, "mock")
    clock = FakeClock()
    limiter = ValkeyRateLimiter(
        container.valkey,
        adaptive_policy(settings),
        settings.rate_limit_acquire_timeout_s,
        settings.rate_limit_state_ttl_s,
        sleep=clock.sleep,
        now_ms=clock.now_ms,
    )
    async with container.database.sessions() as db:
        yield Kit(
            RegistryService(db, container),
            limiter,
            clock,
            container,
            settings,
            uuid.UUID(credential["id"]),
            CallContext(project_id=session.project_id),
        )


@pytest.fixture(scope="module")
def spans() -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return exporter


async def scraped(client: httpx.AsyncClient) -> list[tuple[str, dict[str, str], float]]:
    page = await client.get("/metrics")
    return [
        (s.name, dict(s.labels), s.value)
        for family in text_string_to_metric_families(page.text)
        for s in family.samples
    ]


def total(found: list[tuple[str, dict[str, str], float]], name: str, **labels: str) -> float:
    return sum(
        value
        for sample_name, sample_labels, value in found
        if sample_name == name and labels.items() <= sample_labels.items()
    )


async def test_a_retried_call_shows_its_retries_its_429_its_cost_and_its_overhead_on_the_metrics_page(
    client: httpx.AsyncClient, kit: Kit
) -> None:
    result = await kit.call(kit.gateway(), "recovering")
    assert result.attempts == 3

    found = await scraped(client)
    assert total(found, "verano_llm_retries_total", **MOCK) == 2
    assert total(found, "verano_llm_rate_limited_total", **MOCK) == 1
    assert total(found, "verano_llm_calls_total", outcome="succeeded", **MOCK) == 1
    assert total(found, "verano_llm_cost_dollars_total", **MOCK) > 0
    assert total(found, "verano_gateway_overhead_seconds_count", **MOCK) == 1


async def test_a_retried_call_is_one_span_with_a_retry_event_per_retry(kit: Kit, spans: InMemorySpanExporter) -> None:
    await kit.call(kit.gateway(), "recovering")

    [span] = [finished for finished in spans.get_finished_spans() if finished.name == "llm.call"]
    assert [event.name for event in span.events].count("retry") == 2
    assert span.attributes is not None and span.attributes["verano.attempts"] == 3


async def test_an_open_circuit_shows_on_the_metrics_page_until_a_probe_closes_it(
    client: httpx.AsyncClient, kit: Kit
) -> None:
    now = [1_000.0]
    gateway = kit.gateway(breaker=CircuitBreaker(2, 30.0, lambda: now[0]))
    with pytest.raises((ProviderError, CircuitOpen)):
        await kit.call(gateway, "down")
    with pytest.raises(CircuitOpen):
        await kit.call(gateway, "echo")

    found = await scraped(client)
    assert total(found, "verano_breaker_open", **MOCK) == 1
    assert total(found, "verano_breaker_opened_total", **MOCK) == 1
    assert total(found, "verano_llm_calls_total", outcome="circuit_open", **MOCK) == 2

    now[0] += 31
    await kit.call(gateway, "echo")
    assert total(await scraped(client), "verano_breaker_open", **MOCK) == 0
