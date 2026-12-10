"""
Integration tests for the test-set use count: a look is recorded once per experiment (and once per session), and the
count is defined by shared test-case content, so a new version that copies looked-at cases is not fresh.
"""

import uuid
from typing import Any

import httpx
import pytest

from app.core.container import Container
from app.core.jobs import InlineJobQueue
from app.modules.datasets.schemas import LookPurpose
from app.modules.datasets.service import DatasetService
from tests.helpers import Session, add_credential, add_golden, add_input_files, create_prompt, many_tickets

pytestmark = [pytest.mark.integration, pytest.mark.datasets]

SEED = 7
CASES = 40


def base(session: Session) -> str:
    return f"/api/v1/projects/{session.project_id}"


async def load_cases(client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue) -> None:
    tickets = many_tickets(CASES)
    await add_input_files(client, session, jobs, [text for text, _ in tickets])
    golden = "ticket,expected\n" + "".join(f"{text},{label}\n" for text, label in tickets)
    await add_golden(client, session, jobs, "golden.csv", golden.encode(), {"expected_output": "expected"})


async def approve_from_golden(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, spec_id: str, seed: int
) -> str:
    await load_cases(client, session, jobs)
    started = await client.post(
        f"{base(session)}/generations", json={"task_spec_id": spec_id, "golden_only": True}, headers=session.headers
    )
    await jobs.drain()
    version_id: str = started.json()["id"]
    approved = await client.post(
        f"{base(session)}/dataset-versions/{version_id}/approve", json={"split_seed": seed}, headers=session.headers
    )
    assert approved.status_code == 200, approved.text
    return version_id


async def project_with_first_version(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue
) -> tuple[str, str, str]:
    """The approved first version's id, its task spec id and the id of one experiment scored on it."""
    credential = await add_credential(client, session, "mock")
    version = await create_prompt(client, session, system_template="Classify the support ticket. Reply with one word.")
    spec_body = {"prompt_version_id": version["id"], "credential_id": credential["id"], "model": "scripted"}
    spec: dict[str, Any] = (
        await client.post(f"{base(session)}/task-specs", json=spec_body, headers=session.headers)
    ).json()
    await client.put(f"{base(session)}/task-specs/{spec['id']}", json={"spec": spec["spec"]}, headers=session.headers)
    first = await approve_from_golden(client, session, jobs, spec["id"], SEED)
    models = (await client.get(f"{base(session)}/models", params={"limit": 200}, headers=session.headers)).json()[
        "items"
    ]
    echo = next(m["id"] for m in models if m["model_name"] == "echo")
    run = {"models": [{"model_profile_id": echo, "runs": 1}]}
    experiment = await client.post(f"{base(session)}/experiments", json=run, headers=session.headers)
    assert experiment.status_code == 201, experiment.text
    await jobs.drain()
    return first, spec["id"], experiment.json()["id"]


async def test_a_new_version_that_copies_looked_at_test_cases_counts_as_used(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    first, spec_id, experiment_id = await project_with_first_version(client, session, jobs)
    async with container.database.sessions() as db:
        datasets = DatasetService(db, container.settings)
        await datasets.record_test_look(
            session.project_id, uuid.UUID(first), uuid.UUID(experiment_id), None, LookPurpose.COMPARE, reused=False
        )
        await db.commit()
    second = await approve_from_golden(client, session, jobs, spec_id, SEED)

    async with container.database.sessions() as db:
        datasets = DatasetService(db, container.settings)
        assert await datasets.test_set_uses(session.project_id, uuid.UUID(second)) == 1
        assert await datasets.test_set_uses(uuid.uuid4(), uuid.UUID(second)) == 0


async def rerun(client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, experiment_id: str) -> uuid.UUID:
    again = await client.post(f"{base(session)}/experiments/{experiment_id}/rerun", headers=session.headers)
    assert again.status_code == 201, again.text
    await jobs.drain()
    return uuid.UUID(again.json()["id"])


async def test_record_test_look_is_idempotent_per_experiment_and_per_session(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, container: Container
) -> None:
    first, _, experiment_id = await project_with_first_version(client, session, jobs)
    started = await client.post(
        f"{base(session)}/improvements", json={"experiment_id": experiment_id}, headers=session.headers
    )
    assert started.status_code == 202, started.text
    await jobs.drain()
    version, improving = uuid.UUID(first), uuid.UUID(started.json()["id"])
    compared, final, restarted = uuid.UUID(experiment_id), await rerun(client, session, jobs, experiment_id), None
    restarted = await rerun(client, session, jobs, experiment_id)
    async with container.database.sessions() as db:
        datasets = DatasetService(db, container.settings)
        once = await datasets.record_test_look(
            session.project_id, version, compared, None, LookPurpose.COMPARE, reused=False
        )
        again = await datasets.record_test_look(
            session.project_id, version, compared, None, LookPurpose.COMPARE, reused=False
        )
        assert again.id == once.id
        assert await datasets.test_set_uses(session.project_id, version) == 1

        tested = await datasets.record_test_look(
            session.project_id, version, final, improving, LookPurpose.IMPROVE, reused=True
        )
        moved = await datasets.record_test_look(
            session.project_id, version, restarted, improving, LookPurpose.IMPROVE, reused=True
        )
        assert moved.id == tested.id != once.id
        assert (await datasets.look_for_experiment(restarted)) is not None
        assert await datasets.look_for_experiment(final) is None
