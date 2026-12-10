"""
Every route of the API, called from another workspace, must answer "not found".

A victim has a project with data of every kind (credential, prompt, input file, dataset version with cases, evaluator
set, finished experiment) and an attacker has an account and a project of their own. Three things are checked:
- every route in the API has a row in the case table (`cases.py`), so a new route cannot skip this test;
- every route that names a project or a workspace, called with the victim's id and the attacker's sign-in, answers 404;
- every GET and DELETE route that takes ids of workspace data, called through the attacker's OWN project with the
  victim's ids, answers 404 as well (the project check passes there, so only the lookup itself can refuse).
The DELETE routes run after the GET routes, so a DELETE that leaks cannot hide what a GET returned. A failure lists
every offending route, not only the first.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.modules.projects.access import route_operations
from tests.helpers import Session, approved_project, run_good, sign_up
from tests.integration.tenancy.cases import CASES, Case, Kind

pytestmark = [pytest.mark.integration, pytest.mark.auth]

TENANT_KINDS = (Kind.PROJECT, Kind.ORGANIZATION)
BODYLESS_METHODS = ("GET", "DELETE")
UNKNOWN_ID = str(uuid.UUID(int=7))


@dataclass(frozen=True)
class Tenants:
    victim_project: str
    victim_org: str
    victim_ids: dict[str, str]
    attacker_headers: dict[str, str]
    attacker_project: str


def fill(path: str, values: Mapping[str, str]) -> str:
    """The path with every `{name}` replaced: by its value, or by an id that belongs to nobody."""
    filled = path
    for name in _placeholders(path):
        filled = filled.replace("{" + name + "}", values.get(name, UNKNOWN_ID))
    return filled


def _placeholders(path: str) -> list[str]:
    return [part.split("}")[0] for part in path.split("{")[1:]]


def _rows(response: httpx.Response) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    body = response.json()
    rows: list[dict[str, Any]] = body["items"] if isinstance(body, dict) else body
    return rows


@pytest.fixture
async def tenants(client: httpx.AsyncClient, session: Session, jobs: Any) -> Tenants:
    models = await approved_project(client, session, jobs)
    experiment = await run_good(client, session, jobs, models)
    base = f"/api/v1/projects/{session.project_id}"
    headers = session.headers
    credential = _rows(await client.get(f"{base}/credentials", headers=headers))[0]
    current = await client.get(f"{base}/dataset-versions/current", headers=headers)
    dataset_version = current.json()["id"]
    items = _rows(await client.get(f"{base}/dataset-versions/{dataset_version}/items", headers=headers))
    evaluators = await client.get(f"{base}/dataset-versions/{dataset_version}/evaluators", headers=headers)
    prompt = _rows(await client.get(f"{base}/prompts", headers=headers))[0]
    input_file = _rows(await client.get(f"{base}/input-files", headers=headers))[0]
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    attacker_headers = await sign_up(client, f"attacker-{uuid.uuid4().hex[:8]}@example.com")
    attacker = await client.post("/api/v1/projects", json={"name": "Attacker"}, headers=attacker_headers)
    assert attacker.status_code == 201, attacker.text
    await jobs.drain()
    return Tenants(
        victim_project=str(session.project_id),
        victim_org=me["organizations"][0]["id"],
        victim_ids={
            "experiment": experiment["id"],
            "dataset_version": dataset_version,
            "evaluator_set_version": evaluators.json()["id"],
            "prompt": prompt["id"],
            "prompt_version": prompt["latest_version"]["id"],
            "input_file": input_file["id"],
            "credential": credential["id"],
            "item": items[0]["id"],
            "unknown": UNKNOWN_ID,
        },
        attacker_headers=attacker_headers,
        attacker_project=attacker.json()["id"],
    )


async def send(
    client: httpx.AsyncClient, key: str, case: Case, values: Mapping[str, str], headers: dict[str, str]
) -> httpx.Response:
    method, template = key.split(" ", 1)
    path = fill(template, values)
    query = {name: value for name, value in values.items() if name not in _placeholders(template)}
    if method in BODYLESS_METHODS:
        return await client.request(method, path, params=query, headers=headers)
    return await client.request(method, path, params=query, headers=headers, json=dict(case.body or {}))


def test_every_route_has_a_tenancy_case(app: FastAPI) -> None:
    served = {f"{method} {path}" for method, path in route_operations(app)}
    assert served - CASES.keys() == set(), "routes with no row in cases.py: " + ", ".join(sorted(served - CASES.keys()))
    assert CASES.keys() - served == set(), "rows in cases.py for routes that are gone: " + ", ".join(
        sorted(CASES.keys() - served)
    )
    missing_reason = [key for key, case in CASES.items() if case.kind is Kind.NOT_TENANT_SCOPED and not case.reason]
    stray_reason = [key for key, case in CASES.items() if case.kind in TENANT_KINDS and case.reason]
    assert missing_reason == [], "not tenant scoped, but no reason: " + ", ".join(missing_reason)
    assert stray_reason == [], "a reason on a tenant scoped route: " + ", ".join(stray_reason)


async def test_a_member_of_another_workspace_gets_not_found_on_every_route(
    client: httpx.AsyncClient, tenants: Tenants
) -> None:
    ids = {"project_id": tenants.victim_project, "organization_id": tenants.victim_org}
    failures = []
    for key, case in CASES.items():
        if case.kind not in TENANT_KINDS:
            continue
        named = {name: value for name, value in ids.items() if name in _placeholders(key)}
        response = await send(client, key, case, named, tenants.attacker_headers)
        if response.status_code != 404:
            failures.append(f"{key} answered {response.status_code}")
    assert not failures, "\n".join(failures)


async def test_another_workspaces_ids_are_not_found_through_your_own_project(
    client: httpx.AsyncClient, tenants: Tenants
) -> None:
    with_child = {key: case for key, case in CASES.items() if case.child}
    failures = []
    for method in BODYLESS_METHODS:
        for key, case in with_child.items():
            if not key.startswith(f"{method} "):
                continue
            assert case.child is not None
            values = {"project_id": tenants.attacker_project}
            values |= {param: tenants.victim_ids[kind] for param, kind in case.child.items()}
            response = await send(client, key, case, values, tenants.attacker_headers)
            if response.status_code != 404:
                failures.append(f"{key} answered {response.status_code}")
    assert not failures, "\n".join(failures)
