"""Integration tests for project creation, workspace isolation and cursor pagination."""

import httpx
import pytest

from app.core.container import Container
from tests.helpers import sign_up

pytestmark = [pytest.mark.integration, pytest.mark.projects]


async def test_projects_are_visible_only_inside_their_workspace(client: httpx.AsyncClient) -> None:
    owner = await sign_up(client, "owner@example.com")
    stranger = await sign_up(client, "stranger@example.com")
    project = (await client.post("/api/v1/projects", json={"name": "Triage"}, headers=owner)).json()

    assert (await client.get(f"/api/v1/projects/{project['id']}", headers=owner)).status_code == 200
    hidden = await client.get(f"/api/v1/projects/{project['id']}", headers=stranger)
    assert hidden.status_code == 404
    assert (await client.get("/api/v1/projects", headers=stranger)).json()["items"] == []


async def test_project_list_pages_newest_first_with_an_opaque_cursor(client: httpx.AsyncClient) -> None:
    headers = await sign_up(client, "pager@example.com")
    names = ["one", "two", "three"]
    for name in names:
        await client.post("/api/v1/projects", json={"name": name}, headers=headers)

    first = (await client.get("/api/v1/projects", params={"limit": 2}, headers=headers)).json()
    assert [p["name"] for p in first["items"]] == ["three", "two"]
    second = (
        await client.get("/api/v1/projects", params={"limit": 2, "cursor": first["next_cursor"]}, headers=headers)
    ).json()
    assert ([p["name"] for p in second["items"]], second["next_cursor"]) == (["one"], None)


async def test_a_workspace_cannot_hold_two_projects_with_the_same_name(client: httpx.AsyncClient) -> None:
    headers = await sign_up(client, "dupes@example.com")
    assert (await client.post("/api/v1/projects", json={"name": "Triage"}, headers=headers)).status_code == 201
    again = await client.post("/api/v1/projects", json={"name": "  triage "}, headers=headers)
    assert again.status_code == 409
    other = await sign_up(client, "dupes-other@example.com")
    assert (await client.post("/api/v1/projects", json={"name": "Triage"}, headers=other)).status_code == 201


async def test_a_project_can_be_renamed_and_deleted(client: httpx.AsyncClient) -> None:
    headers = await sign_up(client, "owner-del@example.com")
    stranger = await sign_up(client, "stranger-del@example.com")
    a = (await client.post("/api/v1/projects", json={"name": "A"}, headers=headers)).json()
    b = (await client.post("/api/v1/projects", json={"name": "B"}, headers=headers)).json()

    clash = await client.patch(f"/api/v1/projects/{b['id']}", json={"name": "a"}, headers=headers)
    assert clash.status_code == 409
    renamed = await client.patch(f"/api/v1/projects/{b['id']}", json={"name": "B2"}, headers=headers)
    assert renamed.json()["name"] == "B2"

    assert (await client.delete(f"/api/v1/projects/{a['id']}", headers=stranger)).status_code == 404
    assert (await client.delete(f"/api/v1/projects/{a['id']}", headers=headers)).status_code == 204
    assert (await client.get(f"/api/v1/projects/{a['id']}", headers=headers)).status_code == 404
    assert [p["name"] for p in (await client.get("/api/v1/projects", headers=headers)).json()["items"]] == ["B2"]


async def test_min_effect_defaults_to_the_setting_and_can_be_set_per_project(
    client: httpx.AsyncClient, container: Container
) -> None:
    headers = await sign_up(client, "effect@example.com")
    project = (await client.post("/api/v1/projects", json={"name": "Triage"}, headers=headers)).json()
    url = f"/api/v1/projects/{project['id']}"
    assert (await client.get(url, headers=headers)).json()["min_effect"] == container.settings.analysis_min_effect

    changed = await client.patch(url, json={"name": "Triage", "min_effect": 0.05}, headers=headers)
    assert (changed.status_code, changed.json()["min_effect"]) == (200, 0.05)
    assert (await client.get(url, headers=headers)).json()["min_effect"] == 0.05
    for refused in (0, 1):
        response = await client.patch(url, json={"name": "Triage", "min_effect": refused}, headers=headers)
        assert response.status_code == 422
