"""Unit tests for the pre-registered analysis plan: the number of cases a proof needs and what feeds it."""

import pytest

from app.core.config import Settings
from app.modules.evaluation.plan import build_plan, minimum_test_cases

pytestmark = pytest.mark.unit

MIN_EFFECT = 0.03
TIGHT_SPREAD = 0.01


def test_the_default_plan_needs_546_cases_to_detect_a_three_point_gain() -> None:
    plan = build_plan(Settings(_env_file=None), MIN_EFFECT)
    assert plan.planned_cases == 546
    assert plan.spread_source == "assumed"
    assert plan.metric == "quality"


def test_a_measured_spread_replaces_the_assumed_one_and_the_floor_still_applies() -> None:
    settings = Settings(_env_file=None)
    plan = build_plan(settings, MIN_EFFECT, spread=TIGHT_SPREAD)
    assert plan.planned_cases == settings.analysis_min_cases
    assert plan.spread_source == "measured"
    assert minimum_test_cases(settings, MIN_EFFECT) == build_plan(settings, MIN_EFFECT).planned_cases
