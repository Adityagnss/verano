"""
The execution planner end to end on the mock provider ($0, no network): a 5,000-line YAML prompt runs uncut on a
model with a big window and is refused at Start (nothing stored, nothing called) on a small one, the preview route
has no side effects, an unknown price under a budget cap is refused, and early stopping (shadow and on), the savings
numbers and the checks order behave as the design says.
"""

import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, update

from app.core.container import Container
from app.core.jobs import InlineJobQueue
from app.modules.engine.models import Experiment, StopDecision, TestCaseRun
from app.modules.gateway.models import LLMCall
from app.modules.registry.models import ModelProfile
from tests.helpers import (
    Session,
    approved_project,
    approved_project_with_cases,
    base,
    judged_project,
    run_good,
    sign_up,
)
from tests.planner_support import big_yaml

pytestmark = [pytest.mark.integration]


def url(session: Session, path: str = "") -> str:
    return f"/api/v1/projects/{session.project_id}/experiments{path}"


async def counts(container: Container) -> tuple[int, int, int]:
    """(experiments, runs, model calls) stored so far."""
    async with container.database.sessions() as db:
        return (
            int(await db.scalar(select(func.count()).select_from(Experiment)) or 0),
            int(await db.scalar(select(func.count()).select_from(TestCaseRun)) or 0),
            int(await db.scalar(select(func.count()).select_from(LLMCall)) or 0),
        )


async def set_profile(container: Container, profile_id: str, **values: Any) -> None:
    async with container.database.sessions() as db:
        await db.execute(update(ModelProfile).where(ModelProfile.id == uuid.UUID(profile_id)).values(**values))
        await db.commit()


async def big_prompt_version(client: httpx.AsyncClient, session: Session, system: str) -> str:
    prompt = (await client.get(f"{base(session)}/prompts", headers=session.headers)).json()["items"][0]
    created = await client.post(
        f"{base(session)}/prompts/{prompt['id']}/versions", json={"system_template": system}, headers=session.headers
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


# -- large prompt ---------------------------------------------------------------------------------------------


async def test_a_5000_line_prompt_runs_uncut_on_a_big_window_and_is_refused_at_start_on_a_small_one(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    system = big_yaml()
    assert len(system) > 200_000
    version = await big_prompt_version(client, session, system)
    await set_profile(container, models["echo"], context_window=2_000_000, max_output_tokens=1_000, is_selected=True)
    await set_profile(container, models["scripted"], context_window=8_000, max_output_tokens=1_000)

    # too small: refused before anything is stored, queued or called
    before = await counts(container)
    small = {"models": [{"model_profile_id": models["scripted"]}], "prompt_version_id": version}
    refused = await client.post(url(session), json=small, headers=session.headers)
    await jobs.drain()
    assert refused.status_code == 422, refused.text
    message = refused.json()["error"]["message"]
    assert "scripted" in message and "8,000" in message and "tokens too big" in message
    assert "needs about" in message and "Models that would fit: echo" in message
    assert await counts(container) == before

    # the preview gives the same verdict, again with no side effects
    preview = await client.post(
        f"/api/v1/projects/{session.project_id}/planner/preview", json=small, headers=session.headers
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["can_start"] is False and body["blockers"] == [message]
    assert body["fit"][0]["fits"] is False and body["fit"][0]["over_by"] > 0
    assert await counts(container) == before

    # big window: validated, not truncated, started and completed
    big = {"models": [{"model_profile_id": models["echo"]}], "prompt_version_id": version}
    ok_preview = (
        await client.post(f"/api/v1/projects/{session.project_id}/planner/preview", json=big, headers=session.headers)
    ).json()
    assert ok_preview["can_start"] is True and ok_preview["fit"][0]["fits"] is True
    started = await client.post(url(session), json=big, headers=session.headers)
    assert started.status_code == 201, started.text
    await jobs.drain()
    done = (await client.get(url(session, f"/{started.json()['id']}"), headers=session.headers)).json()
    assert done["status"] == "completed"
    async with container.database.sessions() as db:
        rows = list(
            (await db.scalars(select(TestCaseRun).where(TestCaseRun.experiment_id == started.json()["id"]))).all()
        )
    assert len(rows) == 3 and all(r.status == "succeeded" for r in rows)
    assert all(r.rendered_system_prompt == system for r in rows)  # the prompt reached the call whole


async def test_an_unknown_window_is_allowed_and_an_absurd_request_is_refused(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    await set_profile(container, models["echo"], context_window=None)
    body = {"models": [{"model_profile_id": models["echo"]}]}
    preview = (
        await client.post(f"/api/v1/projects/{session.project_id}/planner/preview", json=body, headers=session.headers)
    ).json()
    assert preview["fit"][0]["fits"] is None and preview["can_start"] is True
    assert (await client.post(url(session), json=body, headers=session.headers)).status_code == 201
    await jobs.drain()

    container.settings.fit_abuse_ceiling_tokens = 100
    try:
        before = await counts(container)
        refused = await client.post(url(session), json=body, headers=session.headers)
        assert refused.status_code == 422 and "too big" in refused.text
        assert await counts(container) == before
    finally:
        container.settings.fit_abuse_ceiling_tokens = 4_000_000


# -- price ----------------------------------------------------------------------------------------------------


async def test_unknown_price_with_a_cap_is_refused_without_one_allowed_and_the_estimate_stays_unknown(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    await set_profile(
        container, models["echo"], input_price_per_mtok=None, output_price_per_mtok=None, price_source="unknown"
    )
    both = [{"model_profile_id": models["echo"]}, {"model_profile_id": models["good"]}]
    estimate = (await client.post(url(session, "/estimate"), json={"models": both}, headers=session.headers)).json()
    by_name = {m["display_name"]: m for m in estimate["models"]}
    assert by_name["echo"]["cost"] is None and by_name["good"]["cost"] is not None
    assert estimate["total_cost"] is None and estimate["cost_high"] is None and estimate["price_known"] is False

    before = await counts(container)
    capped = await client.post(url(session), json={"models": both, "budget_cap": "5"}, headers=session.headers)
    assert capped.status_code == 422
    assert "The price of echo is unknown; set a price to use a budget cap." in capped.json()["error"]["message"]
    assert await counts(container) == before
    free = await client.post(url(session), json={"models": both}, headers=session.headers)
    assert free.status_code == 201, free.text
    await jobs.drain()


# -- preview route --------------------------------------------------------------------------------------------


async def test_the_preview_route_is_scoped_like_the_engine_routes_and_has_no_side_effects(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    path = f"/api/v1/projects/{session.project_id}/planner/preview"
    body = {"models": [{"model_profile_id": models["good"], "runs": 3, "params": {"temperature": 0}}]}
    before = await counts(container)
    response = await client.post(path, json=body, headers=session.headers)
    assert response.status_code == 200, response.text
    shown = response.json()
    assert set(shown) == {"fit", "advice", "estimate", "can_start", "blockers"}
    assert set(shown["estimate"]) == {"low", "high", "price_version", "cost_known", "reserved_budget"}
    assert shown["advice"]["repeat_warning"] is not None and "runs 2 to 3" in shown["advice"]["repeat_warning"]
    assert await counts(container) == before  # no experiment, no run, no model call

    assert (await client.post(path, json=body)).status_code == 401
    stranger = {"Authorization": (await sign_up(client, "stranger@example.com"))["Authorization"]}
    engine = await client.post(url(session, "/estimate"), json=body, headers=stranger)
    assert (await client.post(path, json=body, headers=stranger)).status_code == engine.status_code == 404
    missing = f"/api/v1/projects/{uuid.uuid4()}/planner/preview"
    assert (await client.post(missing, json=body, headers=session.headers)).status_code == 404


# -- early stopping and savings -------------------------------------------------------------------------------


async def run_echo(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, models: dict[str, str], **optimization: Any
) -> dict[str, Any]:
    body = {"models": [{"model_profile_id": models["echo"], "runs": 5}], "optimization": optimization}
    started = await client.post(url(session), json=body, headers=session.headers)
    assert started.status_code == 201, started.text
    await jobs.drain()
    experiment: dict[str, Any] = started.json()
    return experiment


async def decisions(container: Container, experiment_id: str) -> list[StopDecision]:
    async with container.database.sessions() as db:
        found = await db.scalars(select(StopDecision).where(StopDecision.experiment_id == experiment_id))
        return list(found.all())


async def run_statuses(container: Container, experiment_id: str) -> dict[str, int]:
    async with container.database.sessions() as db:
        found = await db.execute(
            select(TestCaseRun.status, func.count())
            .where(TestCaseRun.experiment_id == experiment_id)
            .group_by(TestCaseRun.status)
        )
        return {str(status): count for status, count in found.all()}


async def test_shadow_mode_runs_everything_and_only_records_where_it_would_have_stopped(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project_with_cases(client, session, jobs, 40)
    experiment = await run_echo(client, session, jobs, models)  # shadow is the default
    assert await run_statuses(container, experiment["id"]) == {"succeeded": 200}  # nothing skipped
    rows = await decisions(container, experiment["id"])
    assert len(rows) == 1, [(r.kind, r.subject, r.would_stop_at, r.reason) for r in rows]  # once per subject
    assert rows[0].kind.value == "stop_runs" and rows[0].would_stop_at == 2 and "agree" in rows[0].reason

    shown = await client.get(url(session, f"/{experiment['id']}/shadow-decisions"), headers=session.headers)
    assert shown.status_code == 200
    assert shown.json() == [
        {"kind": "stop_runs", "subject": rows[0].subject, "would_stop_at": 2, "reason": rows[0].reason}
    ]

    saved = (await client.get(url(session, f"/{experiment['id']}/savings"), headers=session.headers)).json()
    assert set(saved) == {
        "calls_avoided", "reused_answers", "judge_skipped", "cached_input_tokens", "cache_write_tokens",
        "estimated_cost", "actual_cost", "saved_usd", "caching_used",
    }  # fmt: skip
    assert (saved["calls_avoided"], saved["reused_answers"], saved["judge_skipped"]) == (0, 0, 0)
    assert saved["caching_used"] is False and saved["saved_usd"] is None
    assert saved["actual_cost"] is not None and Decimal(saved["actual_cost"]) > 0

    # scoped: another user's project cannot read it
    stranger = {"Authorization": (await sign_up(client, "outsider@example.com"))["Authorization"]}
    for tail in ("savings", "shadow-decisions"):
        assert (await client.get(url(session, f"/{experiment['id']}/{tail}"), headers=stranger)).status_code == 404
        assert (await client.get(url(session, f"/{experiment['id']}/{tail}"))).status_code == 401
        missing = await client.get(url(session, f"/{uuid.uuid4()}/{tail}"), headers=session.headers)
        assert missing.status_code == 404


async def test_mode_off_does_nothing_and_mode_on_skips_the_rest_of_a_stopped_subject(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project_with_cases(client, session, jobs, 40)
    off = await run_echo(client, session, jobs, models, early_stopping="off")
    assert await run_statuses(container, off["id"]) == {"succeeded": 200}
    assert await decisions(container, off["id"]) == []

    live = await run_echo(client, session, jobs, models, early_stopping="on")
    statuses = await run_statuses(container, live["id"])
    assert statuses.get("skipped", 0) > 0 and statuses["succeeded"] + statuses["skipped"] == 200
    assert len(await decisions(container, live["id"])) == 1
    async with container.database.sessions() as db:
        skipped = list(
            (
                await db.scalars(
                    select(TestCaseRun).where(TestCaseRun.experiment_id == live["id"], TestCaseRun.status == "skipped")
                )
            ).all()
        )
    assert {r.error_type for r in skipped} == {"early_stopped"}
    assert all(r.run_number > 2 for r in skipped)  # the runs that made it stable are kept
    saved = (await client.get(url(session, f"/{live['id']}/savings"), headers=session.headers)).json()
    assert saved["calls_avoided"] == len(skipped)


async def test_savings_count_reused_answers_and_stay_unknown_when_a_cost_is_unknown(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await approved_project(client, session, jobs)
    first = {"model_profile_id": models["echo"], "runs": 1}
    reuse = {"reuse_answers": True}  # answers are stored for reuse only by runs that opted in
    stored = await client.post(url(session), json={"models": [first], "optimization": reuse}, headers=session.headers)
    assert stored.status_code == 201
    await jobs.drain()
    again = {"models": [{**first, "runs": 2}], "optimization": reuse}
    second = (await client.post(url(session), json=again, headers=session.headers)).json()
    await jobs.drain()
    saved = (await client.get(url(session, f"/{second['id']}/savings"), headers=session.headers)).json()
    assert saved["reused_answers"] == 3 and saved["calls_avoided"] == 3  # run 1 of each case; run 2 is a new call
    # the 3 fresh calls have a known cost: money saved = what 3 such calls cost, never diluted by the reused runs
    async with container.database.sessions() as db:
        fresh = list(
            (
                await db.scalars(
                    select(TestCaseRun).where(TestCaseRun.experiment_id == second["id"], TestCaseRun.attempts > 0)
                )
            ).all()
        )
    assert len(fresh) == 3
    spent = sum((r.cost for r in fresh if r.cost is not None), Decimal(0))
    assert abs(Decimal(saved["saved_usd"]) - spent) < Decimal("1e-12")
    assert Decimal(saved["actual_cost"]) == spent

    # the estimate already knows: every answer of an identical run is stored, so it plans no model call
    estimate = (
        await client.post(
            url(session, "/estimate"), json={"models": [first], "optimization": reuse}, headers=session.headers
        )
    ).json()
    assert estimate["calls"] == 0 and estimate["models"][0]["calls"] == 0 and estimate["input_tokens"] == 0
    without = (await client.post(url(session, "/estimate"), json={"models": [first]}, headers=session.headers)).json()
    assert without["calls"] == 3

    # a run that reuses every answer made no call: it cost $0, and it saved what the earlier live runs cost on average
    third = await client.post(url(session), json={"models": [first], "optimization": reuse}, headers=session.headers)
    await jobs.drain()
    whole = (await client.get(url(session, f"/{third.json()['id']}/savings"), headers=session.headers)).json()
    async with container.database.sessions() as db:
        earlier = list(
            (
                await db.scalars(
                    select(TestCaseRun).where(
                        TestCaseRun.experiment_id.in_([stored.json()["id"], second["id"]]), TestCaseRun.attempts > 0
                    )
                )
            ).all()
        )
    average = sum((r.cost for r in earlier if r.cost is not None), Decimal(0)) / len(earlier)
    assert whole["reused_answers"] == 3 and Decimal(whole["actual_cost"]) == 0
    assert abs(Decimal(whole["saved_usd"]) - average * 3) < Decimal("1e-9")

    # one model call of unknown cost makes the total unknown, never a smaller number
    async with container.database.sessions() as db:
        call = await db.scalar(select(LLMCall).where(LLMCall.experiment_id == second["id"]).limit(1))
        assert call is not None
        call.cost = None
        call.cached_input_tokens = 7
        await db.commit()
    after = (await client.get(url(session, f"/{second['id']}/savings"), headers=session.headers)).json()
    assert after["actual_cost"] is None
    assert after["caching_used"] is True and after["cached_input_tokens"] >= 7


# -- checks order ---------------------------------------------------------------------------------------------

IMPOSSIBLE = {
    "evaluator_name": "allowed_values",
    "evaluator_version": "1",
    "config": {"kind": "rule", "allowed_outputs": ["nothing-matches"]},
    "threshold": 0.5,
    "weight": 1.0,
    "required": True,
}
TONE = {
    "evaluator_name": "tone",
    "evaluator_version": "1",
    "config": {"kind": "deepeval", "metric": "g_eval", "criteria": "The answer is polite."},
    "threshold": 0.5,
    "weight": 1.0,
    "required": False,
}


async def rescored(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, experiment: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    path = f"{base(session)}/experiments/{experiment['id']}"
    done = await client.post(f"{path}/rescore", json={"evaluators": [IMPOSSIBLE, TONE]}, headers=session.headers)
    assert done.status_code == 202, done.text
    await jobs.drain()
    results = (await client.get(f"{path}/results", headers=session.headers)).json()
    cases = (await client.get(f"{path}/cases", headers=session.headers)).json()
    answer = cases[0]["outputs"][0]["test_case_run_id"]
    evidence = (await client.get(f"{path}/answers/{answer}/evidence", headers=session.headers)).json()
    return results, {s["evaluator_name"]: s for s in evidence["scores"]}


async def test_rule_checks_run_first_and_judged_checks_are_skipped_only_when_the_run_opted_in(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    models = await judged_project(client, session, jobs, set_judge="judge")

    # off (the default): the failed required rule check changes nothing for the judged check
    plain = await run_good(client, session, jobs, models)
    _, shown = await rescored(client, session, jobs, plain)
    assert shown["allowed_values"]["passed"] is False
    assert shown["tone"]["status"] == "scored"

    # on: judged checks of an answer that failed a required rule check are not judged, and never a pass
    opted = await run_good(client, session, jobs, models, optimization={"skip_judge_on_hard_fail": True})
    run, shown = await rescored(client, session, jobs, opted)
    assert shown["allowed_values"]["passed"] is False
    assert shown["tone"]["status"] == "unscored"
    assert shown["tone"]["reason"] == "not judged: failed allowed_values"
    assert shown["tone"]["passed"] is not True
    async with container.database.sessions() as db:
        judge_calls = await db.scalar(
            select(func.count())
            .select_from(LLMCall)
            .where(LLMCall.experiment_id == opted["id"], LLMCall.purpose == "judge")
        )
    assert judge_calls == 0  # the judge was never called: the free checks ran first
    saved = (await client.get(url(session, f"/{opted['id']}/savings"), headers=session.headers)).json()
    assert saved["judge_skipped"] > 0 and saved["calls_avoided"] == saved["judge_skipped"]
    assert run["evaluation_run"]["status"] == "completed"
