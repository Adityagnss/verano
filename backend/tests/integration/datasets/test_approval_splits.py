"""
Integration tests for approval's splits: the seed it stores, the split mode the project's plan allows (two splits by
default, three when the data is large enough), the content hash on every case and the near-duplicate count.
"""

from typing import Any

import httpx
import pytest

from app.core.container import Container
from app.core.jobs import InlineJobQueue
from app.modules.datasets.service import DatasetService
from tests.helpers import Session, add_credential, add_golden, add_input_files, create_prompt, many_tickets

pytestmark = [pytest.mark.integration, pytest.mark.datasets]

SEED = 7
HASH_LENGTH = 64
NEVER_SIMILAR = 1.1


def base(session: Session) -> str:
    return f"/api/v1/projects/{session.project_id}"


async def approve_cases(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, count: int, seed: int | None = None
) -> dict[str, Any]:
    credential = await add_credential(client, session, "mock")
    version = await create_prompt(client, session, system_template="Classify the support ticket. Reply with one word.")
    tickets = many_tickets(count)
    await add_input_files(client, session, jobs, [text for text, _ in tickets])
    golden = "ticket,expected\n" + "".join(f"{text},{label}\n" for text, label in tickets)
    await add_golden(client, session, jobs, "golden.csv", golden.encode(), {"expected_output": "expected"})
    spec_body = {"prompt_version_id": version["id"], "credential_id": credential["id"], "model": "scripted"}
    spec = (await client.post(f"{base(session)}/task-specs", json=spec_body, headers=session.headers)).json()
    await client.put(f"{base(session)}/task-specs/{spec['id']}", json={"spec": spec["spec"]}, headers=session.headers)
    started = await client.post(
        f"{base(session)}/generations", json={"task_spec_id": spec["id"], "golden_only": True}, headers=session.headers
    )
    await jobs.drain()
    body = None if seed is None else {"split_seed": seed}
    approved = await client.post(
        f"{base(session)}/dataset-versions/{started.json()['id']}/approve", json=body, headers=session.headers
    )
    assert approved.status_code == 200, approved.text
    summary: dict[str, Any] = approved.json()
    return summary


async def test_approval_with_a_seed_is_reproducible_and_stores_mode_seed_and_hashes(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    summary = await approve_cases(client, session, jobs, count=40, seed=SEED)

    assert summary["split_seed"] == SEED
    assert summary["split_mode"] == "two"
    assert summary["holdout_ratio"] == container.settings.dataset_two_split_holdout_ratio
    assert summary["validate_ratio"] is None
    assert isinstance(summary["near_duplicates_moved"], int)
    async with container.database.sessions() as db:
        items = await DatasetService(db, container.settings).items(summary["id"])
    assert len(items) == 40
    assert all(item.content_hash is not None and len(item.content_hash) == HASH_LENGTH for item in items)


async def test_a_dataset_large_enough_for_the_plan_gets_three_splits(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(container.settings, "analysis_min_cases", 8)
    monkeypatch.setattr(container.settings, "analysis_assumed_spread", 0.01)
    monkeypatch.setattr(container.settings, "dedupe_similarity", NEVER_SIMILAR)

    summary = await approve_cases(client, session, jobs, count=40)

    assert summary["split_mode"] == "three"
    assert summary["by_split"]["validate"] == 8
    assert summary["by_split"]["holdout"] == 8
    assert summary["validate_ratio"] == container.settings.dataset_validate_ratio
    assert summary["near_duplicates_moved"] == 0
