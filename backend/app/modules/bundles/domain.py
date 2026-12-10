"""
Bundle logic that needs no database (pure): removing anything secret, checking the cases against their fingerprints,
finding the models a bundle needs, pointing a stored configuration at this project's models, and the diff between
two bundles. The diff works on the bundles as plain JSON (`model_dump(mode="json")`) so the command-line tool can
repeat it line for line.
What the diff leaves out on purpose: ids, creation times and the config hash (they are different in every
installation), and the numbers in the results and the test-set count (a rerun is allowed to move a little; the
question is whether the verdict still holds). A verdict reached on a reused test set counts as the same as the
proven one, because a reused test set is the history of one installation, not a different result.
"""

import json
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.modules.bundles.schemas import BundleCase, BundleCaseResult, BundleModel
from app.modules.datasets.domain import case_content_hash
from app.modules.datasets.schemas import Split
from app.modules.evaluation.significance import CaseResult

SECRET_KEYS = frozenset({"credential_id"})
NO_JUDGE_VERSION = "no version reported"
HOLDS_AS = {"better_on_reused_test_set": "proven_better"}


def scrub(value: Any) -> Any:
    """The value without any `SECRET_KEYS` key, at any depth of dicts and lists."""
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items() if key not in SECRET_KEYS}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value


def mismatched_cases(cases: Sequence[BundleCase]) -> list[uuid.UUID]:
    """The cases whose data no longer gives the fingerprint they were exported with."""
    return [
        case.id
        for case in cases
        if case.data is not None
        and case_content_hash(case.data.inputs, case.data.expected_output, case.data.rubric, case.data.context)
        != case.content_hash
    ]


def frozen_rows(cases: Sequence[BundleCase]) -> list[dict[str, Any]]:
    """The cases that carry their data, as dataset rows with the split and a recomputed fingerprint."""
    return [
        {
            **case.data.model_dump(),
            "category": case.category,
            "source": case.source,
            "split": case.split,
            "content_hash": case_content_hash(
                case.data.inputs, case.data.expected_output, case.data.rubric, case.data.context
            ),
        }
        for case in cases
        if case.data is not None
    ]


def case_pairs(cases: Sequence[BundleCase]) -> list[tuple[str, Split]]:
    return sorted((case.content_hash, case.split) for case in cases)


def missing_models(models: Sequence[BundleModel], available: set[tuple[str, str]]) -> list[str]:
    return sorted({f"{m.provider}/{m.model}" for m in models if (m.provider, m.model) not in available})


def remap_models(
    config: dict[str, Any], models: Sequence[BundleModel], targets: Mapping[tuple[str, str], uuid.UUID]
) -> dict[str, Any]:
    """The configuration with every model entry pointing at this project's profile of the same model."""
    by_column = {m.model_profile_id: m for m in models}
    entries = []
    for entry in config["models"]:
        model = by_column[uuid.UUID(entry["model_profile_id"])]
        entries.append({**entry, "profile_id": str(targets[(model.provider, model.model)])})
    return {**config, "models": entries}


def case_result_entries(per_model: Mapping[uuid.UUID, Mapping[str, CaseResult]]) -> list[BundleCaseResult]:
    entries = [
        BundleCaseResult(case_id=uuid.UUID(case), model_profile_id=model, quality=found.quality, passed=found.passed)
        for model, cases in per_model.items()
        for case, found in cases.items()
    ]
    return sorted(entries, key=lambda e: (e.model_profile_id, e.case_id))


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _model_key(model: dict[str, Any]) -> str:
    return f"{model['provider']}/{model['model']}" + (f" · {model['param_set']}" if model.get("param_set") else "")


def _judge(bundle: dict[str, Any]) -> str | None:
    judge = bundle["evaluators"]["judge"]
    return None if judge is None else f"{judge['model']} ({judge['version'] or NO_JUDGE_VERSION})"


@dataclass(frozen=True)
class DiffCheck:
    key: str
    label: str
    read: Callable[[dict[str, Any]], Any]


CHECKS = (
    DiffCheck("verano_version", "Verano version", lambda b: b["verano"]["version"]),
    DiffCheck("verano_commit", "Verano commit", lambda b: b["verano"]["commit"]),
    DiffCheck(
        "cases", "Test cases", lambda b: sorted(f"{c['content_hash']}:{c['split']}" for c in b["dataset"]["cases"])
    ),
    DiffCheck(
        "split",
        "Split",
        lambda b: f"{b['experiment']['split_scope']} ({b['dataset']['split_mode'] or 'unknown'})",
    ),
    DiffCheck(
        "prompt",
        "Prompt",
        lambda b: _canon([b["prompt"]["system_template"], b["prompt"]["user_template"]]),
    ),
    DiffCheck(
        "models",
        "Models and settings",
        lambda b: sorted(
            _canon([m["provider"], m["model"], m["param_set"], m["runs"], m["params"]]) for m in b["models"]
        ),
    ),
    DiffCheck(
        "reported_models",
        "Model the provider reported",
        lambda b: {_model_key(m): ", ".join(m["reported_models"]) or None for m in b["models"]},
    ),
    DiffCheck("price_version", "Price list", lambda b: {_model_key(m): m["price_version"] for m in b["models"]}),
    DiffCheck("evaluators", "Checks", lambda b: _canon(b["evaluators"]["checks"])),
    DiffCheck("judge", "Judge", _judge),
    DiffCheck("plan", "Analysis plan", lambda b: _canon(b["analysis_plan"])),
)


@dataclass(frozen=True)
class DiffEntry:
    key: str
    label: str
    before: Any
    after: Any


def verdict_holds(before: str | None, after: str | None) -> bool | None:
    """None when the first bundle has no verdict, False when the second lost it or reached another one."""
    if before is None:
        return None
    if after is None:
        return False
    return HOLDS_AS.get(before, before) == HOLDS_AS.get(after, after)


@dataclass(frozen=True)
class BundleDiff:
    changes: list[DiffEntry]
    verdict_before: str | None
    verdict_after: str | None
    verdict_holds: bool | None

    @property
    def clean(self) -> bool:
        return not self.changes and self.verdict_holds is not False


def _verdict_label(bundle: dict[str, Any]) -> str | None:
    label: str | None = (bundle["results"]["verdict"] or {}).get("label")
    return label


def diff_bundles(old: dict[str, Any], new: dict[str, Any]) -> BundleDiff:
    read = [(check, check.read(old), check.read(new)) for check in CHECKS]
    changes = [DiffEntry(check.key, check.label, before, after) for check, before, after in read if before != after]
    before, after = _verdict_label(old), _verdict_label(new)
    return BundleDiff(changes, before, after, verdict_holds(before, after))
