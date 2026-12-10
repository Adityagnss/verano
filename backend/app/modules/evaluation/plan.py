"""
The pre-registered analysis plan (pure, no I/O).

- `cases_needed` is the number of cases needed to see a difference of a given size with a given spread, for the
  normal-approximation paired test.
- `build_plan` writes the plan an experiment stores before it runs: metric, aggregation, the smallest gain worth
  proving, alpha, power, the spread of per-case differences (assumed, or measured when Improve has seen the cases)
  and the planned number of cases.
- `minimum_test_cases` is the one number of test cases a project needs for a proof. Every screen, check and warning
  reads it from here, so no other code keeps its own minimum.
"""

import math
from statistics import NormalDist

from app.core.config import Settings
from app.modules.evaluation.schemas import AnalysisPlan
from app.modules.evaluation.significance import SPREAD_FLOOR

FEWEST_CASES = 2
NO_EFFECT = "The difference to detect must be above zero."


def cases_needed(effect: float, spread: float, alpha: float, power: float) -> int:
    """Paired-difference sample size: n = ((z(1-alpha/2) + z(power)) * spread / effect) ** 2, rounded up.
    `effect` is the quality difference worth detecting; `spread` is the standard deviation of the per-case
    difference (the per-case quality spread is a safe stand-in)."""
    if effect <= 0:
        raise ValueError(NO_EFFECT)
    normal = NormalDist()
    z = normal.inv_cdf(1 - alpha / 2) + normal.inv_cdf(power)
    return max(FEWEST_CASES, math.ceil((z * max(spread, SPREAD_FLOOR) / effect) ** 2))


def build_plan(settings: Settings, min_effect: float, spread: float | None = None) -> AnalysisPlan:
    """The plan for a project's `min_effect`. A `spread` of None uses the server's assumed spread."""
    used = settings.analysis_assumed_spread if spread is None else spread
    needed = cases_needed(min_effect, used, settings.analysis_alpha, settings.analysis_power)
    return AnalysisPlan(
        metric=settings.analysis_metric,
        aggregation=settings.analysis_aggregation,
        min_effect=min_effect,
        alpha=settings.analysis_alpha,
        power=settings.analysis_power,
        spread=used,
        spread_source="assumed" if spread is None else "measured",
        planned_cases=max(settings.analysis_min_cases, needed),
    )


def minimum_test_cases(settings: Settings, min_effect: float) -> int:
    """The number of test cases the plan for `min_effect` calls for."""
    return build_plan(settings, min_effect).planned_cases
