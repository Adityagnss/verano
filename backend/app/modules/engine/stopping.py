"""
Early stopping rules (ADR 0042, part 8). Pure functions, no I/O: they take the results seen so far and say
whether to carry on. Nothing here changes what is tested; `shadow.py` records or applies the decisions.

Two decisions, one sequential test:

* `stop_runs`: for one model and parameter set, further repeated runs add nothing once the runs agree.
* `drop_candidate`: among several prompts or models, a candidate that is clearly behind the leader after a
  sample of cases is not run on the remaining cases.

Why a sequential boundary: checking a fixed-sample test again and again as results arrive inflates false
"clearly behind" calls. The drop rule therefore uses an O'Brien-Fleming-type alpha-spending boundary
(Lan-DeMets approximation): at information fraction t = n / planned cases the paired score difference must
reach |z| >= z(1 - alpha / 2) / sqrt(t). Early looks need a very large gap, the last look is close to the
ordinary test, and the overall false-positive rate stays near alpha however often it is checked. alpha is
1 - `stopping_confidence` split over the number of rivals (Bonferroni, the same widening as ADR 0018). The
unit is the test case, as in the compare rule (ADR 0016/0018): the cases judged on both sides, one number per
case, and the same floor `MIN_CASES` ("clearly better" needs at least that many) applies underneath the
configured minimum.

Never stop on thin or missing data: below the minimum runs or cases the answer is always `continue`, and a run
that is failed, unscored or missing makes its case unstable (ADR 0016: unjudged is never evidence). When every
planned run or case is in and the rule did not fire, the outcome is `inconclusive`, never a guess.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from statistics import NormalDist

from app.modules.evaluation.significance import MIN_CASES

# Largest average run-to-run spread (in score units, 0 to 1) still called stable when runs are not identical
STABLE_SPREAD = 0.05


class Outcome(StrEnum):
    CONTINUE = "continue"
    STOP = "stop"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    reason: str
    at: int  # runs per case (stop_runs) or cases compared (drop_candidate) when it was taken


def _continue(why: str, at: int = 0) -> Decision:
    return Decision(Outcome.CONTINUE, why, at)


def boundary(confidence: float, fraction: float, comparisons: int = 1) -> float:
    """The z value the paired difference must reach at information fraction `fraction` (0 to 1]."""
    alpha = (1 - confidence) / max(comparisons, 1)
    return NormalDist().inv_cdf(1 - alpha / 2) / math.sqrt(min(max(fraction, 1e-9), 1.0))


def stop_runs(
    runs_by_case: Mapping[str, Sequence[float | None]],
    *,
    planned_runs: int,
    min_runs: int,
    min_cases: int,
    confidence: float,
) -> Decision:
    """Whether more repeated runs of this model are pointless. `runs_by_case` holds each case's run values so
    far (a score, or 1.0/0.0 for "same answer as run 1"); None is a run that failed or was not judged.

    Rule: every case needs `min_runs` runs and no None; at least `min_cases` such cases. A case's spread is
    max - min over its runs. Stop when all spreads are 0 (the runs agree), or when the upper confidence bound
    of the mean spread (normal, `confidence`) is at most STABLE_SPREAD. If every case already has all
    `planned_runs` and the rule did not fire, the outcome is inconclusive."""
    cases = len(runs_by_case)
    floor = max(min_cases, MIN_CASES)
    if cases < floor:
        return _continue(f"{cases} cases so far, need {floor}")
    seen = min((len(v) for v in runs_by_case.values()), default=0)
    if seen < min_runs:
        return _continue(f"{seen} runs per case so far, need {min_runs}", seen)
    if any(value is None for runs in runs_by_case.values() for value in runs):
        return _continue("a run failed or was not judged", seen)
    spreads = [
        max(r for r in runs if r is not None) - min(r for r in runs if r is not None) for runs in runs_by_case.values()
    ]
    mean = sum(spreads) / cases
    if mean == 0:
        return Decision(Outcome.STOP, f"all {seen} runs agree on all {cases} cases", seen)
    sd = math.sqrt(sum((s - mean) ** 2 for s in spreads) / (cases - 1))
    upper = mean + NormalDist().inv_cdf(1 - (1 - confidence) / 2) * sd / math.sqrt(cases)
    if upper <= STABLE_SPREAD:
        return Decision(Outcome.STOP, f"runs differ by at most {upper:.3f} on average ({cases} cases)", seen)
    if seen >= planned_runs:
        return Decision(Outcome.INCONCLUSIVE, "all planned runs are in and the runs still differ", seen)
    return _continue("the runs still differ", seen)


def _z(diffs: list[float]) -> float:
    n = len(diffs)
    mean = sum(diffs) / n
    sd = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1))
    if sd == 0:
        return math.copysign(math.inf, mean) if mean else 0.0
    return mean / (sd / math.sqrt(n))


def drop_candidate(
    scores: Mapping[str, Mapping[str, float | None]],
    *,
    planned_cases: int,
    min_cases: int,
    confidence: float,
) -> dict[str, Decision]:
    """For each candidate, whether it is clearly behind the leader. `scores[candidate][case]` is the case's
    quality (runs already averaged); None or a missing case means not judged and is left out of that pair.

    The leader is the candidate with the best mean over the cases it has. A rival is compared with the leader
    on the cases judged on both sides: with n of them (n >= max(min_cases, MIN_CASES)) the paired mean
    difference over its standard error must be <= -boundary(confidence, n / planned_cases, rivals). A rival
    whose differences are all identical and negative is behind. The leader is never dropped."""
    means = {
        c: sum(v for v in s.values() if v is not None) / count
        for c, s in scores.items()
        if (count := sum(v is not None for v in s.values()))
    }
    if len(scores) < 2 or not means:
        return {c: _continue("nothing to compare with") for c in scores}
    leader = max(means, key=lambda c: means[c])
    floor = max(min_cases, MIN_CASES)
    out: dict[str, Decision] = {leader: _continue("leading")}
    for name, own in scores.items():
        if name == leader:
            continue
        theirs = scores[leader]
        diffs = [a - b for case, a in own.items() if a is not None and (b := theirs.get(case)) is not None]
        n = len(diffs)
        if n < floor:
            out[name] = _continue(f"{n} cases compared, need {floor}", n)
            continue
        z = _z(diffs)
        gap = -sum(diffs) / n
        need = boundary(confidence, n / max(planned_cases, n), len(scores) - 1)
        if z <= -need:
            out[name] = Decision(Outcome.STOP, f"behind the leader by {gap:.3f} after {n} cases (z {z:.2f})", n)
        elif n >= planned_cases:
            out[name] = Decision(Outcome.INCONCLUSIVE, f"no clear gap after all {n} cases", n)
        else:
            out[name] = _continue(f"behind by {gap:.3f}, not clear yet", n)
    return out


def first_drop_points(
    order: Sequence[str],
    scores: Mapping[str, Mapping[str, float | None]],
    *,
    min_cases: int,
    confidence: float,
) -> dict[str, Decision]:
    """Replays a finished run in case order: the first look (after each case) at which each candidate would have
    been dropped, so shadow mode can say "would have dropped C after 40 cases"."""
    found: dict[str, Decision] = {}
    for n in range(1, len(order) + 1):
        seen = set(order[:n])
        partial = {c: {k: v for k, v in s.items() if k in seen} for c, s in scores.items()}
        decided = drop_candidate(partial, planned_cases=len(order), min_cases=min_cases, confidence=confidence)
        for name, decision in decided.items():
            if decision.outcome is Outcome.STOP and name not in found:
                found[name] = decision
    return found
