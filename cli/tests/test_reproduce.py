"""
`verano reproduce`: a bundle is imported and run again, the new bundle is compared, and the exit code tells
whether the verdict holds.
"""

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.conftest import Run
from tests.platform import FakePlatform
from verano import client, runner

CASE = "a" * 64
PROJECT = "shop"


def make_bundle(experiment_id: str, label: str | None = None, against: str | None = None) -> dict[str, Any]:
    verdict = None if label is None else {"label": label}
    return {
        "bundle_version": 1,
        "kind": "verano.experiment",
        "verano": {"version": "1.0.0", "commit": None},
        "experiment": {"id": experiment_id, "split_scope": "all"},
        "dataset": {"split_mode": "three_way", "cases": [{"content_hash": CASE, "split": "test", "data": None}]},
        "prompt": {"system_template": "Tag the ticket.", "user_template": None},
        "models": [
            {
                "provider": "openai",
                "model": "gpt-4o-mini",
                "param_set": None,
                "runs": 2,
                "params": {},
                "price_version": "2026-10",
                "reported_models": ["gpt-4o-mini-2024-07-18"],
            }
        ],
        "evaluators": {"checks": [], "judge": None},
        "analysis_plan": {"min_effect": 0.03},
        "results": {"verdict": verdict, "against_experiment_id": against},
    }


@dataclass
class FakeBundles(FakePlatform):
    reproduced: dict[str, Any] = field(default_factory=dict)
    imports: list[dict[str, Any]] = field(default_factory=list)
    fetches: list[dict[str, str]] = field(default_factory=list)

    def route(self, request: httpx.Request, path: str) -> httpx.Response:
        parts = path.strip("/").split("/")
        if parts[0] == "projects" and len(parts) > 2 and parts[2] in {"bundles", "experiments"}:
            if request.method == "POST":
                self.imports.append(json.loads(request.content))
                made = {"experiment_id": f"new-{len(self.imports)}", "cases_matched": True}
                return httpx.Response(201, json=made)
            if len(parts) == 4:
                return httpx.Response(200, json={"status": "completed"})
            if parts[-1] == "bundle":
                self.fetches.append({"experiment": parts[3], **request.url.params})
                return httpx.Response(200, json=self.reproduced)
        return super().route(request, path)


@pytest.fixture
def bundles(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeBundles:
    fake = FakeBundles()
    fake.tokens["t"] = {"id": "t", "token": "vrn_ci"}
    fake.add_project(PROJECT)
    monkeypatch.setattr(client, "TRANSPORT", httpx.MockTransport(fake))
    monkeypatch.setattr(runner, "POLL_S", 0)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("VERANO_API_TOKEN", "vrn_ci")
    monkeypatch.setenv("VERANO_URL", "http://verano.test")
    monkeypatch.chdir(tmp_path)
    return fake


def save(tmp_path: Path, name: str, bundle: dict[str, Any]) -> str:
    path = tmp_path / name
    path.write_text(json.dumps(bundle))
    return str(path)


def exported(tmp_path: Path) -> tuple[dict[str, Any], str, str]:
    main, other = make_bundle("e1", "proven_better", "e0"), make_bundle("e0")
    return main, save(tmp_path, "main.json", main), save(tmp_path, "against.json", other)


def test_reproduce_reports_a_clean_match_and_exits_0(bundles: FakeBundles, run: Run, tmp_path: Path) -> None:
    main, main_file, against_file = exported(tmp_path)
    bundles.reproduced = copy.deepcopy(main)
    result = run("reproduce", main_file, "-p", PROJECT, "--against", against_file, "--yes")
    assert result.code == 0, result.err
    assert "Clean match: the setup is the same and the verdict still holds." in result.out
    assert "This reruns 4 model calls on openai/gpt-4o-mini." in result.err
    assert [b["experiment"]["id"] for b in bundles.imports] == ["e0", "e1"]
    assert bundles.fetches == [{"experiment": "new-2", "include_cases": "false", "against": "new-1"}]


def test_reproduce_exits_2_when_the_verdict_no_longer_holds_and_names_what_changed(
    bundles: FakeBundles, run: Run, tmp_path: Path
) -> None:
    _, main_file, against_file = exported(tmp_path)
    again = make_bundle("e1", "no_clear_difference", "e0")
    again["models"][0]["price_version"] = "2026-12"
    bundles.reproduced = again
    result = run("reproduce", main_file, "-p", PROJECT, "--against", against_file, "--yes")
    assert result.code == 2
    assert "changed  Price list: openai/gpt-4o-mini: 2026-10 → 2026-12" in result.out
    assert "verdict  proven_better → no_clear_difference (no longer holds)" in result.out
    assert "The verdict no longer holds" in result.err


def test_without_yes_and_nobody_to_ask_nothing_is_imported(bundles: FakeBundles, run: Run, tmp_path: Path) -> None:
    _, main_file, _ = exported(tmp_path)
    result = run("reproduce", main_file, "-p", PROJECT)
    assert result.code == 1
    assert "nobody is here to confirm the cost" in result.err
    assert ("POST", "/projects/p1/bundles") not in bundles.calls
    assert bundles.imports == []
