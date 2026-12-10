"""
Guards the Prometheus alert rules shipped in infra/observability: every metric they mention is one Verano exports.
"""

import re

import pytest
import yaml

from app.core.metrics import METRICS
from tests.helpers import ROOT

pytestmark = pytest.mark.unit

RULES_FILE = ROOT.parent / "infra/observability/verano-alerts.yml"
METRIC_NAME = re.compile(r"verano_[a-z0-9_]+")
HISTOGRAM_SUFFIX = re.compile(r"_(bucket|sum|count)$")


def test_every_alert_uses_a_metric_verano_exports() -> None:
    rules = [rule for group in yaml.safe_load(RULES_FILE.read_text())["groups"] for rule in group["rules"]]
    used = {HISTOGRAM_SUFFIX.sub("", name) for rule in rules for name in METRIC_NAME.findall(rule["expr"])}
    assert rules and used - set(METRICS) == set()
