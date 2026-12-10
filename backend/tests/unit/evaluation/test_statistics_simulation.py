"""
Statistics simulation (ROAD_TO_TRUST 4.7): many simulated comparisons with a known true effect show that the
verdict rules keep their promises. Choosing among candidates on validation data and then proving the winner
on a fresh test set must rarely say "proven better" when nothing is better (at most the stated alpha), a gain
of the smallest size worth proving must be found about as often as the plan promises, the interval must cover
the true difference about 95 % of the time for few and for many cases, and a reused test set must never prove
anything. Sizes come from `fixtures/simulation/sizes.yaml`: a fast size runs with the normal tests, the full
size is opt-in (VERANO_TEST_SIMULATION_FULL=1, marker simulation_full). Each test prints its measured rate.
"""

import math
import os
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from pydantic import BaseModel, RootModel

from app.core.config import Settings
from app.core.datafiles import load_yaml
from app.modules.evaluation.agreement import holm_adjust
from app.modules.evaluation.plan import build_plan
from app.modules.evaluation.schemas import AnalysisPlan, VerdictLabel
from app.modules.evaluation.significance import (
    CaseResult,
    bootstrap_p_value,
    compare,
    paired_differences,
    seed_for,
)
from app.modules.evaluation.verdicts import decide

pytestmark = pytest.mark.unit

SIZES_FILE = Path(__file__).resolve().parents[2] / "fixtures" / "simulation" / "sizes.yaml"
FULL_SIZE_FLAG = "VERANO_TEST_SIMULATION_FULL"
PASS_QUALITY = 0.5
BASE_QUALITY = (0.3, 0.7)
COVERAGE_LEVEL = 0.95
SEED_FALSE_PROVEN = 11_000
SEED_POWER = 12_000
SEED_COVERAGE = 13_000
SEED_REUSED = 14_000
REUSED_SCENARIOS = {
    "used once": (1, True),
    "used twice": (2, True),
    "used five times": (5, True),
    "off the test split": (0, False),
}

Pair = tuple[dict[str, CaseResult], dict[str, CaseResult]]


class SimulationSizes(BaseModel):
    trials: int
    population: int
    validate_cases: int
    test_cases: int
    null_min_effect: float
    spread: float
    power_min_effect: float
    power_allowance: float
    coverage_small_n: int
    coverage_large_n: int
    coverage_allowance: float
    reused_effect: float
    sigmas: float


class SimulationFile(RootModel[dict[str, SimulationSizes]]):
    pass


@pytest.fixture(
    params=[
        pytest.param("fast"),
        pytest.param(
            "full",
            marks=[
                pytest.mark.simulation_full,
                pytest.mark.skipif(
                    os.environ.get(FULL_SIZE_FLAG) != "1", reason=f"full-size simulation ({FULL_SIZE_FLAG}=1)"
                ),
            ],
        ),
    ]
)
def sizes(request: pytest.FixtureRequest) -> SimulationSizes:
    return load_yaml(SIZES_FILE, SimulationFile).root[request.param]


def _pair(rng: np.random.Generator, n: int, effect: float, spread: float) -> Pair:
    """`n` cases scored by two sides: the second is the base quality, the first adds a per-case difference."""
    base = rng.uniform(*BASE_QUALITY, n)
    first = base + rng.normal(effect, spread, n)
    return (
        {f"c{i}": CaseResult(float(q), bool(q >= PASS_QUALITY)) for i, q in enumerate(first)},
        {f"c{i}": CaseResult(float(q), bool(q >= PASS_QUALITY)) for i, q in enumerate(base)},
    )


def _plan(settings: Settings, min_effect: float, spread: float, cases: int) -> AnalysisPlan:
    return build_plan(settings, min_effect, spread).model_copy(update={"planned_cases": cases})


def _bound(rate: float, trials: int, sigmas: float) -> float:
    return sigmas * math.sqrt(rate * (1 - rate) / trials)


def _share(trials: int, hit: Callable[[int], bool]) -> float:
    return sum(hit(trial) for trial in range(trials)) / trials


@pytest.mark.parametrize("rounds", [1, 3, 6])
def test_false_proven_rate_stays_at_or_below_alpha_with_one_three_and_six_rounds(
    sizes: SimulationSizes, rounds: int
) -> None:
    settings = Settings(_env_file=None)
    plan = _plan(settings, sizes.null_min_effect, sizes.spread, sizes.test_cases)
    rng = np.random.default_rng(SEED_FALSE_PROVEN + rounds)

    def proven(trial: int) -> bool:
        winner = False
        for round_ in range(rounds):
            data = [
                paired_differences(*_pair(rng, sizes.validate_cases, 0.0, sizes.spread))
                for _ in range(sizes.population)
            ]
            adjusted = holm_adjust([bootstrap_p_value(d, seed_for(trial, round_, c)) for c, d in enumerate(data)])
            winner = winner or any(
                p <= plan.alpha and float(np.mean(d)) > 0 for p, d in zip(adjusted, data, strict=True)
            )
        if not winner:
            return False
        first, second = _pair(rng, sizes.test_cases, 0.0, sizes.spread)
        found = compare(first, second, seed=seed_for(trial, "test"), min_cases=settings.analysis_min_cases)
        return decide(found, plan, 0, False).label is VerdictLabel.PROVEN_BETTER

    rate = _share(sizes.trials, proven)
    print(f"false proven_better rate, {rounds} rounds, {sizes.trials} trials: {rate:.4f} (alpha {plan.alpha})")
    assert rate <= plan.alpha + _bound(plan.alpha, sizes.trials, sizes.sigmas)


def test_power_at_min_effect_is_close_to_the_planned_power(sizes: SimulationSizes) -> None:
    settings = Settings(_env_file=None)
    cases = build_plan(settings, sizes.power_min_effect, sizes.spread).planned_cases
    rng = np.random.default_rng(SEED_POWER)

    def found_clear(trial: int) -> bool:
        first, second = _pair(rng, cases, sizes.power_min_effect, sizes.spread)
        found = compare(first, second, seed=seed_for(trial, "power"), min_cases=settings.analysis_min_cases)
        return found.low is not None and found.low > 0

    rate = _share(sizes.trials, found_clear)
    print(
        f"power at the minimum effect, {cases} cases, {sizes.trials} trials: {rate:.4f} "
        f"(planned {settings.analysis_power})"
    )
    allowed = _bound(settings.analysis_power, sizes.trials, sizes.sigmas) + sizes.power_allowance
    assert abs(rate - settings.analysis_power) <= allowed


@pytest.mark.parametrize("size_field", ["coverage_small_n", "coverage_large_n"])
def test_the_interval_covers_the_true_difference_about_95_percent_for_small_and_large_n(
    sizes: SimulationSizes, size_field: str
) -> None:
    settings = Settings(_env_file=None)
    cases = getattr(sizes, size_field)
    rng = np.random.default_rng(SEED_COVERAGE + cases)

    def covered(trial: int) -> bool:
        first, second = _pair(rng, cases, sizes.power_min_effect, sizes.spread)
        found = compare(first, second, seed=seed_for(trial, "coverage"), min_cases=settings.analysis_min_cases)
        return found.low is not None and found.high is not None and found.low <= sizes.power_min_effect <= found.high

    rate = _share(sizes.trials, covered)
    print(f"interval coverage, {cases} cases, {sizes.trials} trials: {rate:.4f} (stated {COVERAGE_LEVEL})")
    allowed = _bound(COVERAGE_LEVEL, sizes.trials, sizes.sigmas) + sizes.coverage_allowance
    assert abs(rate - COVERAGE_LEVEL) <= allowed


def test_a_reused_test_set_never_gives_proven_better(sizes: SimulationSizes) -> None:
    settings = Settings(_env_file=None)
    cases = build_plan(settings, sizes.reused_effect, sizes.spread).planned_cases
    plan = _plan(settings, sizes.null_min_effect, sizes.spread, cases)
    rng = np.random.default_rng(SEED_REUSED)
    clear_wins = dict.fromkeys(REUSED_SCENARIOS, 0)
    for trial in range(sizes.trials):
        first, second = _pair(rng, cases, sizes.reused_effect, sizes.spread)
        found = compare(first, second, seed=seed_for(trial, "reused"), min_cases=settings.analysis_min_cases)
        for name, (uses, on_holdout) in REUSED_SCENARIOS.items():
            label = decide(found, plan, uses, False, on_holdout=on_holdout).label
            assert label is not VerdictLabel.PROVEN_BETTER, name
            if found.low is not None and found.low > plan.min_effect:
                assert label is VerdictLabel.BETTER_REUSED, name
                clear_wins[name] += 1
    print(f"clear wins on a reused test set out of {sizes.trials}: {clear_wins}")
    assert all(clear_wins.values())
