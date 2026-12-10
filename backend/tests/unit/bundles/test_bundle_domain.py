"""
Unit tests for the pure bundle logic: what the diff reports between two bundles, when a verdict still counts as the
same, and finding cases whose data no longer matches their fingerprint.
"""

import copy
import uuid
from typing import Any

import pytest

from app.modules.bundles.domain import diff_bundles, mismatched_cases
from app.modules.bundles.schemas import BundleCase, CaseData
from app.modules.datasets.domain import case_content_hash
from app.modules.datasets.schemas import ItemSource, Split

pytestmark = [pytest.mark.unit]


def bundle(label: str | None = "proven_better") -> dict[str, Any]:
    return {
        "verano": {"version": "0.1.0", "commit": "abc123"},
        "experiment": {"split_scope": "holdout"},
        "dataset": {"split_mode": "three", "cases": [{"content_hash": "a" * 64, "split": "holdout"}]},
        "prompt": {"system_template": "Classify.", "user_template": None},
        "models": [
            {
                "provider": "mock",
                "model": "echo",
                "param_set": None,
                "runs": 1,
                "params": {},
                "price_version": "prices-1",
                "reported_models": ["echo-2026-01"],
            }
        ],
        "evaluators": {"checks": [{"evaluator_name": "exact_match"}], "judge": {"model": "echo", "version": "j1"}},
        "analysis_plan": {"min_effect": 0.03},
        "results": {"verdict": None if label is None else {"label": label}},
    }


def case(data: CaseData, content_hash: str) -> BundleCase:
    return BundleCase(
        id=uuid.uuid4(),
        content_hash=content_hash,
        split=Split.HOLDOUT,
        category="billing",
        source=ItemSource.GOLDEN,
        data=data,
    )


def test_the_diff_names_each_change_and_says_when_the_verdict_no_longer_holds() -> None:
    old = bundle()
    new = copy.deepcopy(old)
    new["evaluators"]["judge"]["version"] = "j2"
    new["models"][0]["reported_models"] = ["echo-2026-02"]
    new["verano"]["commit"] = "def456"
    new["analysis_plan"]["min_effect"] = 0.05
    new["results"]["verdict"]["label"] = "no_clear_difference"

    found = diff_bundles(old, new)

    assert [change.key for change in found.changes] == ["verano_commit", "reported_models", "judge", "plan"]
    assert found.verdict_holds is False
    assert found.clean is False


def test_a_reused_test_set_does_not_count_as_a_changed_verdict() -> None:
    found = diff_bundles(bundle("proven_better"), bundle("better_on_reused_test_set"))
    assert found.changes == []
    assert found.verdict_holds is True
    assert found.clean is True


def test_a_case_whose_data_does_not_match_its_fingerprint_is_found() -> None:
    data = CaseData(inputs={"ticket": "Charged twice"}, expected_output="billing", rubric=None, context=[])
    right = case_content_hash(data.inputs, data.expected_output, data.rubric, data.context)
    changed = data.model_copy(update={"expected_output": "shipping"})
    cases = [case(data, right), case(changed, right), case(data, right).model_copy(update={"data": None})]
    assert mismatched_cases(cases) == [cases[1].id]
