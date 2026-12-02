"""Early stopping rules: pure, deterministic, never a decision on thin or missing data."""

import math
from typing import Any

import pytest

from app.modules.engine.stopping import Outcome, boundary, drop_candidate, first_drop_points, stop_runs

pytestmark = pytest.mark.unit

KW: dict[str, Any] = {"planned_runs": 5, "min_runs": 2, "min_cases": 20, "confidence": 0.95}


def cases(count: int, runs: list[float | None]) -> dict[str, list[float | None]]:
    return {f"c{i}": list(runs) for i in range(count)}


def test_below_the_minimum_runs_or_cases_it_never_stops() -> None:
    assert stop_runs(cases(19, [1.0, 1.0, 1.0]), **KW).outcome is Outcome.CONTINUE  # too few cases
    assert stop_runs(cases(30, [1.0]), **KW).outcome is Outcome.CONTINUE  # too few runs
    assert stop_runs({}, **KW).outcome is Outcome.CONTINUE
    low = {**KW, "min_cases": 1}  # the evidence floor under the setting still holds
    assert stop_runs(cases(5, [1.0, 1.0]), **low).outcome is Outcome.CONTINUE


def test_runs_that_agree_stop_at_the_runs_seen() -> None:
    decision = stop_runs(cases(20, [1.0, 1.0]), **KW)
    assert (decision.outcome, decision.at) == (Outcome.STOP, 2)


def test_runs_that_keep_differing_continue_then_are_inconclusive_when_all_are_in() -> None:
    unstable = cases(20, [1.0, 0.0])
    assert stop_runs(unstable, **KW).outcome is Outcome.CONTINUE
    assert stop_runs(cases(20, [1.0, 0.0, 1.0, 0.0, 1.0]), **KW).outcome is Outcome.INCONCLUSIVE


def test_an_unscored_or_unjudged_case_is_never_stable() -> None:
    data = cases(30, [1.0, 1.0])
    data["c3"] = [1.0, None]
    decision = stop_runs(data, **KW)
    assert decision.outcome is Outcome.CONTINUE and "failed or was not judged" in decision.reason
    all_in = cases(30, [1.0, 1.0, 1.0, 1.0, 1.0])
    all_in["c0"][2] = None
    assert stop_runs(all_in, **KW).outcome is Outcome.CONTINUE  # even with every planned run in: not a guess


def test_a_tiny_average_spread_counts_as_stable() -> None:
    data = cases(40, [1.0, 1.0])
    data["c0"] = [1.0, 0.98]
    assert stop_runs(data, **KW).outcome is Outcome.STOP


def test_the_drop_boundary_needs_far_more_evidence_early_than_late() -> None:
    needs = [boundary(0.95, n / 100) for n in (5, 10, 20, 40, 60, 80, 100)]
    assert needs == sorted(needs, reverse=True) and len(set(needs)) == len(needs)
    assert needs[0] > 2 * needs[-1]
    assert math.isclose(needs[-1], 1.959964, rel_tol=1e-5)  # the last look is the ordinary test
    assert boundary(0.95, 0.5, comparisons=3) > boundary(0.95, 0.5)  # more rivals widen it


def scores(own: list[float], leader: list[float]) -> dict[str, dict[str, float | None]]:
    return {
        "A": {f"c{i}": v for i, v in enumerate(leader)},
        "B": {f"c{i}": v for i, v in enumerate(own)},
    }


def test_a_clear_loser_is_dropped_and_the_leader_never_is() -> None:
    leader = [1.0] * 30
    loser = [0.0, 0.1] * 15
    out = drop_candidate(scores(loser, leader), planned_cases=60, min_cases=20, confidence=0.95)
    assert out["A"].outcome is Outcome.CONTINUE
    assert out["B"].outcome is Outcome.STOP and out["B"].at == 30


def test_a_near_tie_is_never_dropped() -> None:
    leader = [0.9, 0.8, 0.9, 0.85] * 10
    near = [0.88, 0.82, 0.9, 0.84] * 10
    out = drop_candidate(scores(near, leader), planned_cases=40, min_cases=20, confidence=0.95)
    assert out["B"].outcome is not Outcome.STOP
    assert out["B"].outcome is Outcome.INCONCLUSIVE  # every planned case is in and no clear gap


def test_the_same_gap_is_enough_late_but_not_early() -> None:
    leader = [0.9 + 0.01 * (i % 3) for i in range(100)]
    own = [v - 0.10 - 0.05 * (i % 4) for i, v in enumerate(leader)]
    early = drop_candidate(scores(own[:20], leader[:20]), planned_cases=1000, min_cases=20, confidence=0.95)
    late = drop_candidate(scores(own, leader), planned_cases=100, min_cases=20, confidence=0.95)
    assert early["B"].outcome is Outcome.CONTINUE  # 20 of 1000 cases: the bar is very high
    assert late["B"].outcome is Outcome.STOP


def test_unjudged_cases_are_left_out_and_too_few_compared_cases_continue() -> None:
    data = scores([0.0] * 30, [1.0] * 30)
    for i in range(15):
        data["B"][f"c{i}"] = None  # not judged: not evidence
    out = drop_candidate(data, planned_cases=30, min_cases=20, confidence=0.95)
    assert out["B"].outcome is Outcome.CONTINUE and out["B"].at == 15
    assert drop_candidate({"A": {"c": 1.0}}, planned_cases=1, min_cases=1, confidence=0.95)["A"].outcome is (
        Outcome.CONTINUE
    )


def test_replay_finds_the_first_look_at_which_a_loser_would_have_gone() -> None:
    order = [f"c{i}" for i in range(40)]
    data = scores([0.0, 0.1] * 20, [1.0] * 40)
    found = first_drop_points(order, data, min_cases=20, confidence=0.95)
    assert set(found) == {"B"}
    assert 20 <= found["B"].at <= 40
    tie = first_drop_points(order, scores([0.9, 0.8] * 20, [0.9, 0.8] * 20), min_cases=20, confidence=0.95)
    assert tie == {}
