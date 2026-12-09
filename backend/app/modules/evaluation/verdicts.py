"""
The verdict on one comparison (ROAD_TO_TRUST 4.4), pure, no I/O. The label comes from an ordered rule table: the
first rule that applies gives the label, so a reader can check any verdict against the numbers beside it.

| Order | Label                     | Applies when                                                              |
|-------|---------------------------|---------------------------------------------------------------------------|
| 1     | not_enough_data           | fewer cases than the plan calls for, or no interval could be made          |
| 2     | worse                     | the whole interval is below zero                                           |
| 3     | no_clear_difference       | the interval reaches zero (its lower end is not above zero)                |
| 4     | better_but_small          | above zero, but the lower end is not above the smallest gain worth proving |
| 5     | proven_better             | the lower end is above that gain, on a test set not looked at before       |
| 6     | better_on_reused_test_set | the same, but the test set was looked at before, or it was not the test split |

A comparison made on a split other than the test split, on either side, counts as reused: only a fresh test set
proves anything. The verdict carries the plan, the case counts, the effect size, the pass-rate difference, McNemar's
p-value and the power the cases gave, so none of it has to be recomputed to be believed.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.modules.evaluation.schemas import AnalysisPlan, VerdictEvidence, VerdictLabel
from app.modules.evaluation.significance import Comparison, achieved_power, dz_from

LOWER_TRUST = "lower trust: no separate test set"


@dataclass(frozen=True)
class Facts:
    """What the rules look at."""

    cases: int
    planned: int
    low: float | None
    high: float | None
    min_effect: float
    fresh: bool


@dataclass(frozen=True)
class Rule:
    label: VerdictLabel
    applies: Callable[[Facts], bool]


RULES: tuple[Rule, ...] = (
    Rule(VerdictLabel.NOT_ENOUGH_DATA, lambda f: f.cases < f.planned or f.low is None or f.high is None),
    Rule(VerdictLabel.WORSE, lambda f: f.high is not None and f.high < 0),
    Rule(VerdictLabel.NO_CLEAR_DIFFERENCE, lambda f: f.low is not None and f.low <= 0),
    Rule(VerdictLabel.BETTER_SMALL, lambda f: f.low is not None and f.low <= f.min_effect),
    Rule(VerdictLabel.PROVEN_BETTER, lambda f: f.fresh),
    Rule(VerdictLabel.BETTER_REUSED, lambda f: True),
)


def decide(
    found: Comparison, plan: AnalysisPlan, uses_before: int, lower_trust: bool, *, on_holdout: bool = True
) -> VerdictEvidence:
    """The verdict and its evidence for `found`, judged by `plan`. `uses_before` is how often this test set was
    looked at before; `on_holdout` is False when either side was not scored on the test split alone."""
    reused = uses_before > 0 or not on_holdout
    facts = Facts(found.cases, plan.planned_cases, found.low, found.high, plan.min_effect, not reused)
    label = next(rule.label for rule in RULES if rule.applies(facts))
    short = found.cases < plan.planned_cases
    first, second = found.pass_rate_first, found.pass_rate_second
    return VerdictEvidence(
        label=label,
        difference=found.difference,
        low=found.low,
        high=found.high,
        level=found.level,
        cases=found.cases,
        planned_cases=plan.planned_cases,
        more_cases_needed=plan.planned_cases - found.cases if label is VerdictLabel.NOT_ENOUGH_DATA and short else None,
        effect_size_dz=dz_from(found.difference, found.difference_spread),
        pass_rate_difference=first - second if first is not None and second is not None else None,
        mcnemar_p=found.mcnemar_p,
        achieved_power=achieved_power(found.cases, plan.min_effect, found.difference_spread or plan.spread, plan.alpha),
        min_effect=plan.min_effect,
        test_set_uses_before=uses_before,
        reused=reused,
        lower_trust=lower_trust,
        comparisons=found.comparisons,
        plan=plan,
    )
