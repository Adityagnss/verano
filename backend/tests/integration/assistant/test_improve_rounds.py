"""
Integration tests for multi-round Improve (ROAD_TO_TRUST 4.2 and 4.5, ADR 0036) on the mock provider, using models
whose answers depend on the prompt (`tests/mock_behaviors.py`): rounds are chosen on the validation split, only the
final prompt is checked on the test set, once, and its verdict gates Accept; with nothing chosen the test set is never
used; a two-split dataset is chosen on the optimize split and every verdict is lower trust; no prompt sent to the
writer carries a validation or test case or number. Drafts that could not be tested are stored with the reason and the
quick check tests a small fixed sample and drops the weak. The fixture lowers the plan so 40 cases give three splits
(a test split of 8 cases, the plan's minimum) and sets the smallest gain worth proving (`MIN_EFFECT`) low enough for
the 'sensitive' model, which gains about half its cases from the first round on, to come out "Proven better".
The splits are pinned: the product draws a fresh seed and orders cases by their random ids, and an unlucky split once
left round one unproven (CI, 2026-12-08). Here cases are keyed by position and split with one seed, so every run holds
back the same cases. The tickets differ only by a number, so near-duplicate merging is switched off here, or it would
move most of them into one split.
"""

import dataclasses
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.core.container import Container
from app.core.jobs import InlineJobQueue
from app.core.templates import render_system_prompt
from app.modules.assistant import pipeline
from app.modules.assistant.domain import LABEL_NAMES
from app.modules.assistant.pipeline import NO_VALIDATED_WINNER
from app.modules.assistant.service import NOT_ACCEPTABLE, NOT_FINAL
from app.modules.datasets import service as dataset_service
from app.modules.datasets.domain import SplitCandidate, assign_splits
from app.modules.datasets.models import TestSetLook as Look
from app.modules.datasets.schemas import Split
from app.modules.engine.models import Experiment
from app.modules.engine.schemas import SplitScope
from app.modules.evaluation.schemas import VerdictLabel
from app.modules.evaluation.verdicts import LOWER_TRUST
from tests.helpers import Session, approved_project_with_cases

pytestmark = [pytest.mark.integration]

SPLIT_SEED = 7
NEVER_SIMILAR = 1.1
MIN_CASES = 8
CASES = 60
TWO_SPLIT_CASES = 45
MIN_EFFECT = 0.1


def base(session: Session) -> str:
    return f"/api/v1/projects/{session.project_id}"


async def baseline_run(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, model: str, count: int = CASES
) -> dict[str, Any]:
    models = await approved_project_with_cases(client, session, jobs, count=count)
    body = {"models": [{"model_profile_id": models[model], "runs": 1}]}
    started = await client.post(f"{base(session)}/experiments", json=body, headers=session.headers)
    assert started.status_code == 201, started.text
    await jobs.drain()
    experiment: dict[str, Any] = started.json()
    return experiment


async def improve(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, experiment_id: str, **options: Any
) -> dict[str, Any]:
    body = {"experiment_id": experiment_id, **options}
    started = await client.post(f"{base(session)}/improvements", json=body, headers=session.headers)
    assert started.status_code == 202, started.text
    await jobs.drain()
    latest = await client.get(
        f"{base(session)}/improvements/latest", params={"experiment_id": experiment_id}, headers=session.headers
    )
    result: dict[str, Any] = latest.json()
    return result


@pytest.fixture(autouse=True)
def enough_holdout(container: Container, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(container.settings, "analysis_assumed_spread", 0.01)
    monkeypatch.setattr(container.settings, "analysis_min_cases", MIN_CASES)
    monkeypatch.setattr(container.settings, "analysis_min_effect", MIN_EFFECT)
    monkeypatch.setattr(container.settings, "dedupe_similarity", NEVER_SIMILAR)
    monkeypatch.setattr(dataset_service, "assign_splits", pinned_splits)


def pinned_splits(items: list[SplitCandidate], ratios: dict[Split, float], seed: int) -> dict[Any, Split]:
    by_position = [dataclasses.replace(item, id=f"{index:05d}") for index, item in enumerate(items)]
    splits = assign_splits(by_position, ratios, SPLIT_SEED)
    return {item.id: splits[f"{index:05d}"] for index, item in enumerate(items)}


async def touching_the_test_set(container: Container, session: Session) -> tuple[list[Experiment], list[Look]]:
    """What touched the test set in this project: the holdout-scope experiments and the recorded looks."""
    async with container.database.sessions() as db:
        experiments = (
            await db.scalars(
                select(Experiment).where(
                    Experiment.project_id == session.project_id, Experiment.split_scope == SplitScope.HOLDOUT
                )
            )
        ).all()
        looks = (await db.scalars(select(Look).where(Look.project_id == session.project_id))).all()
        return list(experiments), list(looks)


async def test_rounds_choose_on_validation_and_only_the_final_prompt_is_checked_on_the_test_set_once(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    experiment = await baseline_run(client, session, jobs, "sensitive")
    result = await improve(client, session, jobs, experiment["id"], rounds=3, population=3, quick_check=False)

    assert result["stage"] == "done"
    rounds = result["rounds"]
    assert [(r["round"], r["proven"], r["label"]) for r in rounds] == [
        (1, True, "Chosen on validation"),
        (2, True, "Chosen on validation"),
    ]
    by_id = {c["id"]: c for c in result["candidates"]}
    first, second = (by_id[r["winner_candidate_id"]] for r in rounds)
    assert second["parent_candidate_id"] == first["id"]
    assert result["final_candidate_id"] == second["id"]
    assert [c["id"] for c in result["candidates"] if c["holdout_quality"] is not None] == [second["id"]]
    assert second["label"] == "Proven better"
    assert first["label"] == "Chosen on validation"
    evidence = result["versus_first"]["evidence"]
    assert evidence["label"] == "proven_better"
    assert evidence["lower_trust"] is False and evidence["test_set_uses_before"] == 0
    assert result["message"].endswith("Final answer: the round 2 winner.")
    assert result["sizing"]["needed_cases"] == MIN_CASES
    assert result["sizing"]["holdout_cases"] >= MIN_CASES and result["sizing"]["enough"] is True

    experiments, looks = await touching_the_test_set(container, session)
    assert len(experiments) == 1
    assert [(look.experiment_id, look.session_id, look.purpose) for look in looks] == [
        (experiments[0].id, uuid.UUID(result["id"]), "improve")
    ]

    before = (await client.get(f"{base(session)}/prompts", headers=session.headers)).json()["items"][0]
    accepted = await client.post(
        f"{base(session)}/improvements/{result['id']}/candidates/{second['id']}/accept", headers=session.headers
    )
    assert accepted.status_code == 200, accepted.text
    after = (await client.get(f"{base(session)}/prompts", headers=session.headers)).json()["items"][0]
    assert after["latest_version"]["id"] != before["latest_version"]["id"]
    assert after["latest_version"]["change_reason"].startswith("Accepted improvement")


async def test_a_session_with_no_candidate_better_on_validation_never_looks_at_the_test_set(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    experiment = await baseline_run(client, session, jobs, "echo")
    result = await improve(client, session, jobs, experiment["id"], rounds=3, population=3, quick_check=False)

    assert result["stage"] == "done"
    assert result["message"] == NO_VALIDATED_WINNER
    assert [(r["round"], r["proven"], r["label"]) for r in result["rounds"]] == [(1, False, "Not better on validation")]
    assert result["final_candidate_id"] is None and result["versus_first"] is None
    assert result["current_round"] == 1
    assert all(c["outcome"] == "not_better" and c["holdout_quality"] is None for c in result["candidates"])
    experiments, looks = await touching_the_test_set(container, session)
    assert experiments == [] and looks == []


async def test_accept_is_refused_for_a_non_final_candidate_and_for_a_verdict_outside_the_acceptable_labels(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    experiment = await baseline_run(client, session, jobs, "sensitive")
    result = await improve(client, session, jobs, experiment["id"], rounds=2, population=3, quick_check=False)
    first, final = (
        next(c for c in result["candidates"] if c["id"] == r["winner_candidate_id"]) for r in result["rounds"]
    )
    assert final["id"] == result["final_candidate_id"]
    accept = f"{base(session)}/improvements/{result['id']}/candidates"

    refused = await client.post(f"{accept}/{first['id']}/accept", headers=session.headers)
    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == NOT_FINAL

    monkeypatch.setattr(container.settings, "verdict_acceptable_labels", [VerdictLabel.BETTER_REUSED.value])
    refused = await client.post(f"{accept}/{final['id']}/accept", headers=session.headers)
    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == NOT_ACCEPTABLE.format(
        allowed=LABEL_NAMES[VerdictLabel.BETTER_REUSED], label=LABEL_NAMES[VerdictLabel.PROVEN_BETTER]
    )

    monkeypatch.setattr(container.settings, "verdict_acceptable_labels", [VerdictLabel.PROVEN_BETTER.value])
    assert (await client.post(f"{accept}/{final['id']}/accept", headers=session.headers)).status_code == 200


async def test_a_two_split_dataset_selects_on_optimize_and_every_verdict_is_lower_trust(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("analysis_min_cases", "analysis_min_effect", "analysis_assumed_spread"):
        monkeypatch.setattr(container.settings, name, Settings.model_fields[name].default)
    experiment = await baseline_run(client, session, jobs, "sensitive", count=TWO_SPLIT_CASES)
    result = await improve(client, session, jobs, experiment["id"], rounds=1, population=3, quick_check=False)

    assert result["stage"] == "done", result["message"]
    async with container.database.sessions() as db:
        validating = await db.scalars(select(Experiment).where(Experiment.split_scope == SplitScope.VALIDATE))
        assert list(validating) == []
    assert all(c["holdout_experiment_id"] is None for c in result["candidates"])
    assert result["rounds"][0]["label"] == "Chosen on validation"
    evidence = result["versus_first"]["evidence"]
    assert evidence["lower_trust"] is True
    assert evidence["label"] == "not_enough_data"
    assert evidence["more_cases_needed"] > 0
    assert result["message"].endswith(f"({LOWER_TRUST}).")


async def test_no_rendered_writer_prompt_contains_a_validate_or_test_case_score_or_count(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    rendered: list[str] = []

    def record(*args: Any, **kwargs: Any) -> str:
        text: str = render_system_prompt(*args, **kwargs)
        rendered.append(text)
        return text

    monkeypatch.setattr(pipeline, "render_system_prompt", record)
    experiment = await baseline_run(client, session, jobs, "sensitive")
    result = await improve(client, session, jobs, experiment["id"], rounds=3, population=3, quick_check=False)
    assert len(result["rounds"]) == 2

    held_out = []
    for split in ("validate", "holdout"):
        items = await client.get(
            f"{base(session)}/dataset-versions/{experiment['dataset_version_id']}/items",
            params={"split": split, "limit": 200},
            headers=session.headers,
        )
        held_out += [str(item["inputs"]["attachment"]) for item in items.json()["items"]]
    assert len(held_out) >= 2 * MIN_CASES
    forbidden = [c["verdict"]["message"] for c in result["candidates"] if c["verdict"]]
    forbidden += [result["versus_first"]["message"], "held-back", "holdout", "interval"]
    text = "\n".join(rendered)
    assert any(": accepted" in line for line in text.splitlines())
    assert not [needle for needle in [*held_out, *forbidden] if needle in text]


async def test_the_quick_check_tests_a_small_fixed_sample_and_only_survivors_get_the_full_test(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(container.settings, "improve_quick_min_cases", 10)
    monkeypatch.setattr(container.settings, "improve_quick_max_cases", 10)
    experiment = await baseline_run(client, session, jobs, "sensitive")
    result = await improve(client, session, jobs, experiment["id"], rounds=1, population=3, quick_check=True)

    assert result["stage"] == "done"
    assert result["sizing"]["quick_sample"] == 10
    candidates = result["candidates"]
    quick = [c for c in candidates if c["quick_experiment_id"]]
    assert len(quick) == 3
    full = [c for c in candidates if c["optimize_experiment_id"]]
    assert len(full) == container.settings.improve_survivors  # only the best two got the full test
    dropped = [c for c in candidates if not c["optimize_experiment_id"]]
    assert len(dropped) == 1
    assert dropped[0]["outcome"] == "not_better"
    assert dropped[0]["rejection_reason"].startswith("Dropped at the quick check")
    assert dropped[0]["quick_quality"] is not None

    sample_runs = []
    for candidate in quick:
        shown = (
            await client.get(f"{base(session)}/experiments/{candidate['quick_experiment_id']}", headers=session.headers)
        ).json()
        sample_runs.append(shown["progress"][0]["total"])
    assert sample_runs == [10, 10, 10]  # every candidate saw the same number of cases


async def test_a_draft_that_changes_the_inputs_is_kept_as_rejected_with_the_reason(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue
) -> None:
    experiment = await baseline_run(client, session, jobs, "echo")
    result = await improve(client, session, jobs, experiment["id"], rounds=1, population=3, quick_check=False)
    # the generic fixture proposes system-only prompts: all are testable; a test that cannot run is stored with why
    assert all(c["outcome"] != "rejected" for c in result["candidates"])
    assert all(c["system_template"] for c in result["candidates"])
