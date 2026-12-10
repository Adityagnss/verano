"""
Integration tests for experiment bundles on the mock provider: a bundle exported from one project is imported into
another, which runs it again and reaches the same result; a changed price list is the only change a rerun reports;
and a bundle carries no credentials and can drop its case data.
"""

import json
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from sqlalchemy import update

from app.core.container import Container
from app.core.jobs import InlineJobQueue
from app.modules.bundles.domain import diff_bundles
from app.modules.bundles.service import NO_CASE_DATA
from app.modules.registry.models import ModelProfile
from tests.helpers import Session, add_credential, approved_project, base, judged_project

pytestmark = [pytest.mark.integration]


@dataclass
class Reproduction:
    original: dict[str, Any]
    copy: dict[str, Any]
    original_experiment: dict[str, Any]
    copied_experiment: dict[str, Any]
    first_matched: bool
    second_matched: bool


async def new_project(client: httpx.AsyncClient, session: Session, name: str) -> Session:
    created = await client.post("/api/v1/projects", json={"name": name}, headers=session.headers)
    assert created.status_code == 201, created.text
    return Session(headers=session.headers, user_id=session.user_id, project_id=uuid.UUID(created.json()["id"]))


async def select_every_model(client: httpx.AsyncClient, session: Session) -> None:
    listed = await client.get(f"{base(session)}/models", params={"limit": 200}, headers=session.headers)
    chosen = {"selected": [model["id"] for model in listed.json()["items"]]}
    assert (
        await client.put(f"{base(session)}/models/selection", json=chosen, headers=session.headers)
    ).status_code == 204


async def get_json(client: httpx.AsyncClient, session: Session, path: str, **params: Any) -> dict[str, Any]:
    found = await client.get(f"{base(session)}{path}", params=params, headers=session.headers)
    assert found.status_code == 200, found.text
    body: dict[str, Any] = found.json()
    return body


async def reproduce(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    price_version: str | None = None,
) -> Reproduction:
    """Runs an old and a new prompt version in `session`'s project, exports the new one against the old one and the
    old one alone, imports both into a second project (running them again), and exports the new rerun against the
    old one without case data."""
    models = await approved_project(client, session, jobs)
    prompt = (await get_json(client, session, "/prompts"))["items"][0]
    second = await client.post(
        f"{base(session)}/prompts/{prompt['id']}/versions",
        json={"system_template": "Classify the ticket. Reply with exactly one word."},
        headers=session.headers,
    )
    run = {"models": [{"model_profile_id": models["echo"], "runs": 1}]}
    ids = []
    for version in (prompt["latest_version"], second.json()):
        started = await client.post(
            f"{base(session)}/experiments", json={**run, "prompt_version_id": version["id"]}, headers=session.headers
        )
        assert started.status_code == 201, started.text
        ids.append(started.json()["id"])
    await jobs.drain()
    old_id, new_id = ids

    original = await get_json(client, session, f"/experiments/{new_id}/bundle", against=old_id, include_cases=True)
    earlier = await get_json(client, session, f"/experiments/{old_id}/bundle", include_cases=True)

    other = await new_project(client, session, "Second install")
    credential = await add_credential(client, other, "mock")
    await select_every_model(client, other)
    if price_version is not None:
        async with container.database.sessions() as db:
            await db.execute(
                update(ModelProfile)
                .where(ModelProfile.credential_id == uuid.UUID(credential["id"]))
                .values(price_version=price_version)
            )
            await db.commit()
    imported = []
    for bundle in (earlier, original):
        sent = await client.post(f"{base(other)}/bundles", params={"run": True}, json=bundle, headers=other.headers)
        assert sent.status_code == 201, sent.text
        imported.append(sent.json())
    await jobs.drain()
    copy = await get_json(
        client,
        other,
        f"/experiments/{imported[1]['experiment_id']}/bundle",
        against=imported[0]["experiment_id"],
        include_cases=False,
    )
    return Reproduction(
        original=original,
        copy=copy,
        original_experiment=await get_json(client, session, f"/experiments/{new_id}"),
        copied_experiment=await get_json(client, other, f"/experiments/{imported[1]['experiment_id']}"),
        first_matched=imported[0]["cases_matched"],
        second_matched=imported[1]["cases_matched"],
    )


async def test_a_bundle_round_trips_on_the_mock_provider_and_the_reproduction_matches_with_the_same_verdict(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    found = await reproduce(client, session, jobs, container)
    diff = diff_bundles(found.original, found.copy)
    assert (found.first_matched, found.second_matched) == (False, True)
    assert diff.changes == []
    assert diff.verdict_holds is True
    assert diff.verdict_after == "not_enough_data"
    assert found.copied_experiment["config"]["analysis_plan"] == found.original_experiment["config"]["analysis_plan"]


async def test_a_reproduction_with_another_price_list_reports_only_that_change_and_the_verdict_still_holds(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    found = await reproduce(client, session, jobs, container, price_version="test-prices-2")
    diff = diff_bundles(found.original, found.copy)
    assert [change.key for change in diff.changes] == ["price_version"]
    assert diff.verdict_holds is True


async def test_a_bundle_holds_no_credentials_and_without_case_data_keeps_only_the_fingerprints(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue
) -> None:
    models = await judged_project(client, session, jobs, set_judge="scripted")
    started = await client.post(
        f"{base(session)}/experiments",
        json={"models": [{"model_profile_id": models["echo"], "runs": 1}]},
        headers=session.headers,
    )
    assert started.status_code == 201, started.text
    await jobs.drain()
    path = f"{base(session)}/experiments/{started.json()['id']}/bundle"
    assert started.json()["config"]["judge"]["credential_id"] == models["_credential"]

    exported = await client.get(path, params={"include_cases": False}, headers=session.headers)
    assert exported.status_code == 200, exported.text
    credentials = (await client.get(f"{base(session)}/credentials", headers=session.headers)).json()
    assert "credential_id" not in exported.text
    assert all(item["id"] not in exported.text for item in credentials)
    cases = json.loads(exported.text)["dataset"]["cases"]
    assert cases and all(c["data"] is None and len(c["content_hash"]) == 64 for c in cases)

    other = await new_project(client, session, "Without the cases")
    await add_credential(client, other, "mock")
    await select_every_model(client, other)
    refused = await client.post(f"{base(other)}/bundles", json=exported.json(), headers=other.headers)
    assert refused.status_code == 422
    assert refused.json()["error"]["message"] == NO_CASE_DATA
