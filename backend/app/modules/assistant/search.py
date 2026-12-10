"""
The search half of Improve (ADR 0036): pure functions, no I/O.

- `fronts` sorts candidates into Pareto fronts by non-domination on quality (higher is better), cost and prompt
  length (lower is better). Front 0 is every candidate no other candidate beats on all three at once.
- `pick_winner` takes front 0 and chooses the highest quality there (ties: cheaper, then shorter, then id).
- `select_on_validation` picks a round's winner from the finalists' differences against the round's starting prompt on
  the selection split: the p-values are Holm-adjusted for the number of candidates compared, only a gain that stays
  significant after that counts, and the largest such gain wins (ties: the smaller key).
- `quick_sample_size` turns `cases_needed` (evaluation/plan.py, the normal-approximation paired test) into the small
  sample used by the quick check.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from statistics import pstdev

from app.modules.evaluation.agreement import holm_adjust
from app.modules.evaluation.plan import cases_needed

QUICK_EFFECT_FACTOR = 2.5


@dataclass(frozen=True)
class Point:
    key: str
    quality: float
    cost: float
    length: int


def dominates(a: Point, b: Point) -> bool:
    """`a` is at least as good as `b` on all three measures and strictly better on one."""
    at_least = a.quality >= b.quality and a.cost <= b.cost and a.length <= b.length
    strictly = a.quality > b.quality or a.cost < b.cost or a.length < b.length
    return at_least and strictly


def fronts(points: list[Point]) -> list[list[str]]:
    """Non-dominated sorting: front 0, then what is left after removing it, and so on. Keys, in input order."""
    remaining = list(points)
    result: list[list[str]] = []
    while remaining:
        front = [p for p in remaining if not any(dominates(other, p) for other in remaining if other is not p)]
        result.append([p.key for p in front])
        taken = {p.key for p in front}
        remaining = [p for p in remaining if p.key not in taken]
    return result


def pick_winner(points: list[Point]) -> str | None:
    if not points:
        return None
    first = set(fronts(points)[0])
    chosen = min((p for p in points if p.key in first), key=lambda p: (-p.quality, p.cost, p.length, p.key))
    return chosen.key


def select_on_validation(entries: Sequence[tuple[str, float | None, float]], alpha: float) -> str | None:
    """`entries` are (key, difference against the starting prompt, p-value). None when no candidate is a clear gain
    after the correction for how many were compared."""
    adjusted = holm_adjust([p_value for _, _, p_value in entries])
    passing = [
        (key, difference)
        for (key, difference, _), p_value in zip(entries, adjusted, strict=True)
        if p_value <= alpha and difference is not None and difference > 0
    ]
    return min(passing, key=lambda item: (-item[1], item[0]))[0] if passing else None


def spread_of(qualities: list[float]) -> float:
    """Spread of per-case quality, floored so an all-equal sample does not ask for 2 cases."""
    return max(pstdev(qualities), 0.05) if len(qualities) > 1 else 0.25


def quick_sample_size(
    available: int, effect: float, spread: float, low: int, high: int, alpha: float, power: float
) -> int:
    """The quick check looks for a big difference only (two and a half times the target), so a small sample is
    enough to drop the clearly weak candidates; the full test and the choice on validation decide the rest."""
    wanted = cases_needed(effect * QUICK_EFFECT_FACTOR, spread, alpha, power)
    return min(available, max(low, min(high, wanted)))
