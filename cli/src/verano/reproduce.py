"""
`verano reproduce bundle.json`: run an exported experiment again and show what changed.

The bundle is imported into the project (the cases are matched by their fingerprints, or added), run on the models the
project has, and the new run is fetched as a bundle and compared with the old one. The diff table here mirrors
`backend/app/modules/bundles/domain.py` (`CHECKS`, `HOLDS_AS`, `diff_bundles`) and must change with it. A verdict is a
comparison of two experiments, so `--against` brings the bundle of the second one and both are run again. Exit codes:
0 reproduced (setup changes alone still exit 0), 1 an error, 2 the verdict no longer holds.
"""

import copy
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import typer

from verano import auth, runner, ui
from verano.client import ApiClient
from verano.errors import CliError, GateFailed

BUNDLE_KIND = "verano.experiment"
BUNDLE_VERSION = 1
NO_JUDGE_VERSION = "no version reported"
HOLDS_AS = {"better_on_reused_test_set": "proven_better"}
SHOWN_CHARS = 80
SPLIT_ALL = "all"
EXPORT_HINT = "Export one from the API: GET /api/v1/projects/<project>/experiments/<experiment>/bundle"
VERDICT_HINT = (
    "Export it with ?against=<experiment id> to carry a verdict, then pass that experiment's bundle with --against."
)


def load_bundle(path: Path) -> dict[str, Any]:
    try:
        bundle = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        reason = error.strerror if isinstance(error, OSError) and error.strerror else str(error)
        raise CliError(f"Can't read {path}: {reason}.") from error
    if (
        not isinstance(bundle, dict)
        or bundle.get("kind") != BUNDLE_KIND
        or bundle.get("bundle_version") != BUNDLE_VERSION
    ):
        raise CliError(f"{path} is not a Verano experiment bundle (version {BUNDLE_VERSION}).", EXPORT_HINT)
    return bundle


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


def _fmt(value: Any) -> str:
    text = "none" if value is None else str(value)
    return text if len(text) <= SHOWN_CHARS else text[: SHOWN_CHARS - 1] + "…"


def describe(entry: DiffEntry) -> str:
    before, after = entry.before, entry.after
    if isinstance(before, dict) and isinstance(after, dict):
        changed = sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))
        return "; ".join(f"{key}: {_fmt(before.get(key))} → {_fmt(after.get(key))}" for key in changed)
    if isinstance(before, list) and isinstance(after, list):
        return f"{len(before)} → {len(after)}, contents differ"
    return f"{_fmt(before)} → {_fmt(after)}"


def planned_calls(bundle: dict[str, Any]) -> int:
    scope = bundle["experiment"]["split_scope"]
    cases = [c for c in bundle["dataset"]["cases"] if scope == SPLIT_ALL or c["split"] == scope]
    return int(sum(model["runs"] for model in bundle["models"])) * len(cases)


class Reproduction:
    def __init__(
        self,
        api: ApiClient,
        project_id: str,
        *,
        yes: bool,
        interactive: bool,
        max_cost: Decimal | None,
        timeout_s: float,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.api = api
        self.project_id = project_id
        self.yes = yes
        self.interactive = interactive
        self.max_cost = max_cost
        self.timeout_s = timeout_s
        self.sleep = sleep
        self.clock = clock

    def confirm(self, bundles: list[dict[str, Any]]) -> None:
        calls = sum(planned_calls(bundle) for bundle in bundles)
        models = sorted({f"{m['provider']}/{m['model']}" for bundle in bundles for m in bundle["models"]})
        ui.info(f"This reruns {calls} model calls on {', '.join(models)}. Real providers charge for them.")
        if self.yes:
            return
        if not self.interactive:
            raise CliError(
                "Nothing was started: nobody is here to confirm the cost.", "Pass --yes to run without asking."
            )
        if not typer.confirm("Start?", default=False, err=True):
            raise CliError("Nothing was started.")

    def start(self, bundle: dict[str, Any]) -> str:
        params: dict[str, Any] = {"run": "true"}
        if self.max_cost:
            params["budget_cap"] = str(self.max_cost)
        imported = self.api.request("POST", f"/projects/{self.project_id}/bundles", json=bundle, params=params)
        ui.info("The test cases were matched." if imported["cases_matched"] else "The test cases were added.")
        if imported["experiment_id"] is None:
            raise CliError("Verano imported the bundle but did not start a run.")
        return str(imported["experiment_id"])

    def wait(self, experiment_id: str) -> None:
        deadline = self.clock() + self.timeout_s
        while True:
            experiment = self.api.get(f"/projects/{self.project_id}/experiments/{experiment_id}")
            if experiment["status"] in runner.FINISHED:
                break
            if self.clock() > deadline:
                raise CliError(
                    f"The rerun did not finish within {int(self.timeout_s)} seconds.", "Use --timeout to wait longer."
                )
            self.sleep(runner.POLL_S)
        if experiment["status"] != "completed":
            raise CliError(f"The rerun ended as {experiment['status']}.")

    def fetch(self, experiment_id: str, against_id: str | None) -> dict[str, Any]:
        bundle: dict[str, Any] = self.api.get(
            f"/projects/{self.project_id}/experiments/{experiment_id}/bundle", include_cases="false", against=against_id
        )
        return bundle


def _report(diff: BundleDiff) -> None:
    if diff.clean:
        ending = "the verdict still holds." if diff.verdict_before else "the bundle carries no verdict."
        typer.echo(f"Clean match: the setup is the same and {ending}")
    for entry in diff.changes:
        typer.echo(f"changed  {entry.label}: {describe(entry)}")
    if diff.verdict_before is not None and not diff.clean:
        suffix = " (still holds)" if diff.verdict_holds else " (no longer holds)"
        typer.echo(f"verdict  {diff.verdict_before or 'none'} → {diff.verdict_after or 'none'}{suffix}")
    if diff.verdict_before is None:
        ui.info(VERDICT_HINT)


def command(
    bundle_path: Path, against_path: Path | None, project: str, yes: bool, max_cost: float | None, timeout: int
) -> None:
    bundle = load_bundle(bundle_path)
    against = load_bundle(against_path) if against_path is not None else None
    if against is not None:
        wanted, given = bundle["results"]["against_experiment_id"], against["experiment"]["id"]
        if wanted != given:
            raise CliError(
                f"This bundle's verdict was against experiment {wanted or 'none'}, but --against is experiment {given}."
            )
    api = auth.client()
    pid = str(runner.find_project(api, project)["id"])
    rerun = Reproduction(
        api,
        pid,
        yes=yes,
        interactive=sys.stdin.isatty() and sys.stderr.isatty(),
        max_cost=None if max_cost is None else Decimal(str(max_cost)),
        timeout_s=float(timeout),
    )
    rerun.confirm([bundle] if against is None else [against, bundle])
    against_id = None if against is None else rerun.start(against)
    main_id = rerun.start(bundle)
    for experiment_id in (against_id, main_id):
        if experiment_id is not None:
            rerun.wait(experiment_id)
    reproduced = rerun.fetch(main_id, against_id)
    compared = bundle
    if against is None:
        compared = copy.deepcopy(bundle)
        compared["results"]["verdict"] = None
    diff = diff_bundles(compared, reproduced)
    _report(diff)
    if diff.verdict_holds is False:
        raise GateFailed(
            f"The verdict no longer holds: it was {diff.verdict_before}, now {diff.verdict_after or 'none'}.",
            "See what changed above.",
        )
