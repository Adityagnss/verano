"""Unit tests for the metrics table: samples are checked against it and render as Prometheus text."""

import pytest
from prometheus_client.parser import text_string_to_metric_families

from app.core.metrics import (
    GATEWAY_OVERHEAD,
    LLM_CALLS,
    QUEUE_DEPTH,
    Sample,
    Snapshot,
    fields_for,
    label_field,
    render,
    sample,
)

pytestmark = pytest.mark.unit

BUCKETS = [0.01, 0.025, 0.05, 0.1]


def add(table: dict[str, dict[str, float]], s: Sample) -> None:
    stored = table.setdefault(s.name, {})
    for name, value in fields_for(s, BUCKETS).items():
        stored[name] = stored.get(name, 0.0) + value


def test_counters_histograms_and_gauges_render_as_prometheus_text() -> None:
    snapshot = Snapshot()
    for _ in range(2):
        add(snapshot.counters, sample(LLM_CALLS, provider="mock", purpose="generation", outcome="succeeded"))
    add(snapshot.histograms, sample(GATEWAY_OVERHEAD, 0.03, provider="mock"))
    snapshot.gauges[QUEUE_DEPTH] = {label_field((("queue", "evaluation"),)): 3.0}

    found = [
        found
        for family in text_string_to_metric_families(render(snapshot, BUCKETS).decode())
        for found in family.samples
    ]
    values = {s.name: s.value for s in found if "le" not in s.labels}
    buckets = {s.labels["le"]: s.value for s in found if s.name == "verano_gateway_overhead_seconds_bucket"}

    assert values["verano_llm_calls_total"] == 2
    assert values["verano_gateway_overhead_seconds_count"] == 1
    assert values["verano_gateway_overhead_seconds_sum"] == pytest.approx(0.03)
    assert values["verano_queue_depth"] == 3
    assert (buckets["0.025"], buckets["0.05"]) == (0, 1)


def test_a_sample_with_other_labels_than_its_metric_is_refused() -> None:
    with pytest.raises(ValueError, match="takes the labels provider"):
        sample(GATEWAY_OVERHEAD, 0.03, provider="mock", model="x")
