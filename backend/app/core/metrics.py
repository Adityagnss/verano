"""
Verano's own metrics in Prometheus text format.

Samples from the API and every worker process are added up in Valkey (counters and histogram buckets as
hash fields), so one scrape of the API's `/metrics` shows the whole install. Valkey losing them is a counter
reset to Prometheus. Recording never fails a request or a call: a Valkey error is logged at debug and dropped.
Queue depth is read at scrape time with LLEN on each Celery queue name (the queues Celery is configured with,
plus any a job names; the kombu Redis transport keeps a queue without priorities in a list named after it).
The breaker gauge counts live flags, one per process whose circuit is open, each expiring after
`breaker_open_seconds`.
`METRICS` is the one table of metric names, kinds, help texts and labels; `sample` checks every emitted sample
against it. `families` and `render` are pure: a `Snapshot` in, Prometheus text out. `MetricsMiddleware` times
every API request by route template and status class; `metrics_router` serves the page without sign-in.
FastAPI keeps the full template of a route in an included router (prefix and all) in the scope's `fastapi` entry,
while `scope["route"]` holds only the router-relative path; `route_template` reads the full one (a test pins it).
"""

import json
import logging
import math
import os
import socket
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from http import HTTPStatus
from typing import Any, Protocol

from fastapi import APIRouter, Request
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, HistogramMetricFamily
from prometheus_client.metrics_core import Metric
from prometheus_client.registry import Collector
from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.jobs import JOBS
from app.workers.celery_app import celery_app

log = logging.getLogger(__name__)


class MetricKind(StrEnum):
    COUNTER = "counter"
    HISTOGRAM = "histogram"
    FLAG_GAUGE = "flag_gauge"
    SCRAPE_GAUGE = "scrape_gauge"


@dataclass(frozen=True)
class MetricSpec:
    name: str
    kind: MetricKind
    help: str
    labels: tuple[str, ...]


LLM_CALLS = "verano_llm_calls_total"
LLM_RETRIES = "verano_llm_retries_total"
LLM_RATE_LIMITED = "verano_llm_rate_limited_total"
LLM_COST = "verano_llm_cost_dollars_total"
GATEWAY_OVERHEAD = "verano_gateway_overhead_seconds"
RATE_LIMIT_WAIT = "verano_rate_limit_wait_seconds"
BREAKER_OPENED = "verano_breaker_opened_total"
BREAKER_OPEN = "verano_breaker_open"
QUEUE_DEPTH = "verano_queue_depth"
LEASE_EXPIRIES = "verano_lease_expiries_total"
FIRST_RESULT = "verano_time_to_first_result_seconds"
HTTP_DURATION = "verano_http_request_duration_seconds"

METRICS: dict[str, MetricSpec] = {
    spec.name: spec
    for spec in (
        MetricSpec(
            LLM_CALLS,
            MetricKind.COUNTER,
            "Model calls by outcome: succeeded, failed or circuit_open.",
            ("provider", "purpose", "outcome"),
        ),
        MetricSpec(
            LLM_RETRIES,
            MetricKind.COUNTER,
            "Attempts retried after a passing provider error.",
            ("provider", "error"),
        ),
        MetricSpec(LLM_RATE_LIMITED, MetricKind.COUNTER, "429 answers from providers.", ("provider",)),
        MetricSpec(
            LLM_COST,
            MetricKind.COUNTER,
            "Cost of calls with a known price, in dollars.",
            ("provider", "purpose"),
        ),
        MetricSpec(
            GATEWAY_OVERHEAD,
            MetricKind.HISTOGRAM,
            "Time a call spent in Verano itself: the whole call minus provider time, rate-limit waits and "
            "retry backoff.",
            ("provider",),
        ),
        MetricSpec(
            RATE_LIMIT_WAIT,
            MetricKind.HISTOGRAM,
            "Time an attempt waited for a rate-limit slot.",
            ("provider",),
        ),
        MetricSpec(BREAKER_OPENED, MetricKind.COUNTER, "Times a provider's circuit opened.", ("provider",)),
        MetricSpec(
            BREAKER_OPEN,
            MetricKind.FLAG_GAUGE,
            "Processes whose circuit for this provider is open now.",
            ("provider",),
        ),
        MetricSpec(QUEUE_DEPTH, MetricKind.SCRAPE_GAUGE, "Jobs waiting in each background queue.", ("queue",)),
        MetricSpec(
            LEASE_EXPIRIES,
            MetricKind.COUNTER,
            "Work returned to pending because its worker's lease ran out.",
            ("kind",),
        ),
        MetricSpec(
            FIRST_RESULT,
            MetricKind.HISTOGRAM,
            "Time from starting a run to its first saved answer.",
            (),
        ),
        MetricSpec(
            HTTP_DURATION,
            MetricKind.HISTOGRAM,
            "API request time by route template and status class.",
            ("method", "route", "status"),
        ),
    )
}

COUNTER_KEY = "verano:metrics:c:{name}"
HISTOGRAM_KEY = "verano:metrics:h:{name}"
FLAG_PREFIX = "verano:metrics:g"
FIRST_KEY = "verano:metrics:first:{key}"
SEP = "\x1f"
UNMATCHED_ROUTE = "unmatched"
FASTAPI_SCOPE_KEY = "fastapi"
EFFECTIVE_ROUTE_KEY = "effective_route_context"

TOTAL_SUFFIX = "_total"
SUM_FIELD = "sum"
COUNT_FIELD = "count"
BUCKET_PREFIX = "le="
INF_BUCKET = "+Inf"
STORED_KEYS = {MetricKind.COUNTER: COUNTER_KEY, MetricKind.HISTOGRAM: HISTOGRAM_KEY}

Labels = tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Sample:
    name: str
    value: float
    labels: Labels


def check_labels(name: str, kinds: Iterable[MetricKind], labels: Iterable[str]) -> MetricSpec:
    spec = METRICS.get(name)
    if spec is None or spec.kind not in kinds:
        raise ValueError(f"{name} is not a metric that can be recorded this way")
    if set(labels) != set(spec.labels):
        raise ValueError(f"{name} takes the labels {', '.join(spec.labels) or 'none'}")
    return spec


def sample(name: str, value: float = 1.0, **labels: str) -> Sample:
    check_labels(name, STORED_KEYS, labels)
    return Sample(name, value, tuple(sorted(labels.items())))


def label_field(labels: Labels) -> str:
    return json.dumps(dict(labels), sort_keys=True, separators=(",", ":"))


def fields_for(s: Sample, buckets: Sequence[float]) -> dict[str, float]:
    lf = label_field(s.labels)
    if METRICS[s.name].kind is MetricKind.COUNTER:
        return {lf: s.value}
    fields = {f"{lf}{SEP}{SUM_FIELD}": s.value, f"{lf}{SEP}{COUNT_FIELD}": 1.0}
    fields.update({f"{lf}{SEP}{BUCKET_PREFIX}{b!r}": 1.0 for b in buckets if s.value <= b})
    return fields


@dataclass
class Snapshot:
    counters: dict[str, dict[str, float]] = field(default_factory=dict)
    histograms: dict[str, dict[str, float]] = field(default_factory=dict)
    gauges: dict[str, dict[str, float]] = field(default_factory=dict)


def label_values(spec: MetricSpec, lf: str) -> list[str]:
    stored = json.loads(lf)
    return [stored[label] for label in spec.labels]


def counter_family(spec: MetricSpec, snapshot: Snapshot, buckets: Sequence[float]) -> Metric:
    family = CounterMetricFamily(spec.name.removesuffix(TOTAL_SUFFIX), spec.help, labels=spec.labels)
    for lf, value in snapshot.counters.get(spec.name, {}).items():
        family.add_metric(label_values(spec, lf), value)
    return family


def histogram_family(spec: MetricSpec, snapshot: Snapshot, buckets: Sequence[float]) -> Metric:
    family = HistogramMetricFamily(spec.name, spec.help, labels=spec.labels)
    series: dict[str, dict[str, float]] = {}
    for stored, value in snapshot.histograms.get(spec.name, {}).items():
        lf, name = stored.split(SEP, 1)
        series.setdefault(lf, {})[name] = value
    for lf, values in series.items():
        counts = [(repr(b), values.get(f"{BUCKET_PREFIX}{b!r}", 0.0)) for b in buckets]
        counts.append((INF_BUCKET, values.get(COUNT_FIELD, 0.0)))
        family.add_metric(label_values(spec, lf), counts, values.get(SUM_FIELD, 0.0))
    return family


def gauge_family(spec: MetricSpec, snapshot: Snapshot, buckets: Sequence[float]) -> Metric:
    family = GaugeMetricFamily(spec.name, spec.help, labels=spec.labels)
    for lf, value in snapshot.gauges.get(spec.name, {}).items():
        family.add_metric(label_values(spec, lf), value)
    return family


FAMILY_BUILDERS: dict[MetricKind, Callable[[MetricSpec, Snapshot, Sequence[float]], Metric]] = {
    MetricKind.COUNTER: counter_family,
    MetricKind.HISTOGRAM: histogram_family,
    MetricKind.FLAG_GAUGE: gauge_family,
    MetricKind.SCRAPE_GAUGE: gauge_family,
}


def families(snapshot: Snapshot, buckets: Sequence[float]) -> list[Metric]:
    return [FAMILY_BUILDERS[spec.kind](spec, snapshot, buckets) for spec in METRICS.values()]


class SnapshotCollector(Collector):
    def __init__(self, snapshot: Snapshot, buckets: Sequence[float]) -> None:
        self.snapshot = snapshot
        self.buckets = buckets

    def collect(self) -> Iterable[Metric]:
        return families(self.snapshot, self.buckets)


def render(snapshot: Snapshot, buckets: Sequence[float]) -> bytes:
    registry = CollectorRegistry(auto_describe=False)
    registry.register(SnapshotCollector(snapshot, buckets))
    return generate_latest(registry)


class MetricsSink(Protocol):
    async def emit(self, *samples: Sample) -> None: ...

    async def flag(self, name: str, ttl_s: float, **labels: str) -> None: ...

    async def unflag(self, name: str, **labels: str) -> None: ...

    async def first(self, key: str, ttl_s: int) -> bool: ...


class NullMetricsSink:
    async def emit(self, *samples: Sample) -> None:
        return None

    async def flag(self, name: str, ttl_s: float, **labels: str) -> None:
        return None

    async def unflag(self, name: str, **labels: str) -> None:
        return None

    async def first(self, key: str, ttl_s: int) -> bool:
        return False


def flag_key(name: str, labels: dict[str, str]) -> str:
    check_labels(name, (MetricKind.FLAG_GAUGE,), labels)
    instance = f"{socket.gethostname()}:{os.getpid()}"
    return SEP.join([FLAG_PREFIX, name, label_field(tuple(sorted(labels.items()))), instance])


class ValkeyMetricsSink:
    def __init__(self, valkey: Redis, buckets: Sequence[float]) -> None:
        self.valkey = valkey
        self.buckets = buckets

    async def emit(self, *samples: Sample) -> None:
        if not samples:
            return
        try:
            async with self.valkey.pipeline(transaction=False) as pipe:
                for s in samples:
                    key = STORED_KEYS[METRICS[s.name].kind].format(name=s.name)
                    for stored, amount in fields_for(s, self.buckets).items():
                        pipe.hincrbyfloat(key, stored, amount)
                await pipe.execute()
        except RedisError:
            log.debug("could not record metrics", exc_info=True)

    async def flag(self, name: str, ttl_s: float, **labels: str) -> None:
        key = flag_key(name, labels)
        try:
            await self.valkey.set(key, 1, ex=math.ceil(ttl_s))
        except RedisError:
            log.debug("could not set the metric flag %s", name, exc_info=True)

    async def unflag(self, name: str, **labels: str) -> None:
        key = flag_key(name, labels)
        try:
            await self.valkey.delete(key)
        except RedisError:
            log.debug("could not clear the metric flag %s", name, exc_info=True)

    async def first(self, key: str, ttl_s: int) -> bool:
        try:
            return bool(await self.valkey.set(FIRST_KEY.format(key=key), 1, nx=True, ex=ttl_s))
        except RedisError:
            log.debug("could not mark the first result of %s", key, exc_info=True)
            return False


def build_metrics(settings: Settings, valkey: Redis) -> MetricsSink:
    return (
        ValkeyMetricsSink(valkey, settings.metrics_latency_buckets_s) if settings.metrics_enabled else NullMetricsSink()
    )


async def read_snapshot(valkey: Redis, queues: Sequence[str]) -> Snapshot:
    snapshot = Snapshot()
    tables = {MetricKind.COUNTER: snapshot.counters, MetricKind.HISTOGRAM: snapshot.histograms}
    stored = [spec for spec in METRICS.values() if spec.kind in tables]
    async with valkey.pipeline(transaction=False) as pipe:
        for spec in stored:
            pipe.hgetall(STORED_KEYS[spec.kind].format(name=spec.name))
        for queue in queues:
            pipe.llen(queue)
        results: list[Any] = await pipe.execute()
    for spec, values in zip(stored, results[: len(stored)], strict=True):
        tables[spec.kind][spec.name] = {name.decode(): float(value) for name, value in values.items()}
    depth = METRICS[QUEUE_DEPTH]
    snapshot.gauges[QUEUE_DEPTH] = {
        label_field(((depth.labels[0], queue),)): float(waiting)
        for queue, waiting in zip(queues, results[len(stored) :], strict=True)
    }
    for spec in METRICS.values():
        if spec.kind is MetricKind.FLAG_GAUGE:
            snapshot.gauges[spec.name] = await count_flags(valkey, spec.name)
    return snapshot


async def count_flags(valkey: Redis, name: str) -> dict[str, float]:
    counts: Counter[str] = Counter()
    async for key in valkey.scan_iter(match=f"{FLAG_PREFIX}{SEP}{name}{SEP}*"):
        counts[key.decode().split(SEP)[2]] += 1
    return {lf: float(count) for lf, count in counts.items()}


def metrics_router(settings: Settings) -> APIRouter:
    router = APIRouter()

    @router.get(settings.metrics_path, include_in_schema=False)
    async def metrics(request: Request) -> Response:
        queues = sorted({spec.queue for _, spec in JOBS.items()} | set(celery_app.conf.task_queues))
        snapshot = await read_snapshot(request.app.state.container.valkey, queues)
        return Response(render(snapshot, settings.metrics_latency_buckets_s), media_type=CONTENT_TYPE_LATEST)

    return router


def route_template(scope: Scope) -> str:
    effective = scope.get(FASTAPI_SCOPE_KEY, {}).get(EFFECTIVE_ROUTE_KEY)
    return str(getattr(effective or scope.get("route"), "path", UNMATCHED_ROUTE))


class MetricsMiddleware:
    def __init__(self, app: ASGIApp, skip: frozenset[str]) -> None:
        self.app = app
        self.skip = skip

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in self.skip:
            await self.app(scope, receive, send)
            return
        status = HTTPStatus.INTERNAL_SERVER_ERROR

        async def capture(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        started = time.perf_counter()
        try:
            await self.app(scope, receive, capture)
        finally:
            seconds = time.perf_counter() - started
            recorded = sample(
                HTTP_DURATION, seconds, method=scope["method"], route=route_template(scope), status=f"{status // 100}xx"
            )
            await scope["app"].state.container.metrics.emit(recorded)
