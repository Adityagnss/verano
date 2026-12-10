"""Unit tests for the verdict rule table: each rule gives its label, a short run says how many cases are missing,
a comparison off the test split counts as reused, and the evidence carries the numbers behind the label."""

from dataclasses import replace
from typing import Any

import pytest

from app.core.config import Settings
from app.modules.evaluation.plan import build_plan
from app.modules.evaluation.schemas import VerdictLabel
from app.modules.evaluation.significance import Comparison, Label
from app.modules.evaluation.verdicts import decide

pytestmark = pytest.mark.unit

MIN_EFFECT = 0.03
PLANNED = 40
PLAN = build_plan(Settings(_env_file=None), MIN_EFFECT).model_copy(update={"planned_cases": PLANNED})
FOUND = Comparison(
    label=Label.CLEAR,
    cases=PLANNED,
    only_first=0,
    only_second=0,
    mean_first=0.8,
    mean_second=0.7,
    difference=0.1,
    low=0.06,
    high=0.14,
    level=0.95,
    comparisons=1,
    first_better=True,
    pass_rate_first=0.8,
    pass_rate_second=0.6,
    first_only_passed=9,
    second_only_passed=1,
    mcnemar_p=0.02,
    difference_spread=0.2,
)


@pytest.mark.parametrize(
    ("changes", "uses", "expected"),
    [
        ({"cases": 10}, 0, VerdictLabel.NOT_ENOUGH_DATA),
        ({"low": -0.2, "high": -0.1}, 0, VerdictLabel.WORSE),
        ({"low": -0.05, "high": 0.1}, 0, VerdictLabel.NO_CLEAR_DIFFERENCE),
        ({"low": 0.02, "high": 0.1}, 0, VerdictLabel.BETTER_SMALL),
        ({}, 0, VerdictLabel.PROVEN_BETTER),
        ({}, 2, VerdictLabel.BETTER_REUSED),
    ],
    ids=["too few cases", "high below zero", "interval holds zero", "lower end small", "fresh win", "used twice"],
)
def test_each_rule_of_the_verdict_table_gives_its_label(
    changes: dict[str, Any], uses: int, expected: VerdictLabel
) -> None:
    assert decide(replace(FOUND, **changes), PLAN, uses, False).label is expected


def test_not_enough_data_says_how_many_more_cases_are_needed() -> None:
    short = decide(replace(FOUND, cases=15), PLAN, 0, False)
    assert (short.label, short.more_cases_needed) == (VerdictLabel.NOT_ENOUGH_DATA, PLANNED - 15)
    assert decide(FOUND, PLAN, 0, False).more_cases_needed is None
    assert decide(replace(FOUND, low=None, high=None), PLAN, 0, False).more_cases_needed is None


def test_a_comparison_off_the_test_split_is_treated_as_reused() -> None:
    found = decide(FOUND, PLAN, 0, False, on_holdout=False)
    assert (found.label, found.reused, found.test_set_uses_before) == (VerdictLabel.BETTER_REUSED, True, 0)
    assert decide(FOUND, PLAN, 0, False).reused is False


def test_evidence_reports_effect_size_pass_rate_and_achieved_power() -> None:
    evidence = decide(FOUND, PLAN, 1, True)
    assert evidence.effect_size_dz == pytest.approx(0.5)
    assert evidence.pass_rate_difference == pytest.approx(0.2)
    assert evidence.achieved_power == pytest.approx(0.156, abs=0.001)  # cdf(sqrt(40) * 0.03 / 0.2 - 1.96)
    assert (evidence.mcnemar_p, evidence.level, evidence.comparisons) == (0.02, 0.95, 1)
    assert (evidence.min_effect, evidence.planned_cases, evidence.plan) == (MIN_EFFECT, PLANNED, PLAN)
    assert (evidence.test_set_uses_before, evidence.reused, evidence.lower_trust) == (1, True, True)
