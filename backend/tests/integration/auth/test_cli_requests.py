"""Integration tests for the command line's browser sign-in: a code approved by a signed-in person becomes one token."""

import httpx
import pytest

from tests.helpers import sign_up

pytestmark = [pytest.mark.integration, pytest.mark.auth]

REQUESTS = "/api/v1/auth/cli-requests"
UNISSUED_CODE = "BCDF-GHJK"


async def start(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.post(REQUESTS, json={"token_name": "verano init on laptop"})
    assert response.status_code == 201, response.text
    started: dict[str, str] = response.json()
    return started


async def test_a_code_approved_in_the_browser_gives_the_cli_one_working_token_once(client: httpx.AsyncClient) -> None:
    headers = await sign_up(client, "init@example.com")
    started = await start(client)
    poll = {"device_code": started["device_code"]}
    waiting = await client.post(f"{REQUESTS}/token", json=poll)
    assert waiting.json()["status"] == "pending"
    assert waiting.json()["token"] is None

    typed = started["user_code"].replace("-", "").lower()
    approved = await client.post(f"{REQUESTS}/{typed}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    assert approved.json()["token_name"] == "verano init on laptop"

    answer = (await client.post(f"{REQUESTS}/token", json=poll)).json()
    assert answer["status"] == "approved"
    assert answer["email"] == "init@example.com"
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {answer['token']}"})
    assert me.status_code == 200
    assert (await client.post(f"{REQUESTS}/token", json=poll)).status_code == 404


async def test_an_api_token_cannot_approve_a_cli_sign_in(client: httpx.AsyncClient) -> None:
    headers = await sign_up(client, "init-token@example.com")
    minted = (await client.post("/api/v1/auth/tokens", json={"name": "ci"}, headers=headers)).json()
    started = await start(client)

    refused = await client.post(
        f"{REQUESTS}/{started['user_code']}/approve", headers={"Authorization": f"Bearer {minted['token']}"}
    )
    assert refused.status_code == 403

    poll = await client.post(f"{REQUESTS}/token", json={"device_code": started["device_code"]})
    assert poll.json()["status"] == "pending"


async def test_an_unknown_code_is_not_found(client: httpx.AsyncClient) -> None:
    headers = await sign_up(client, "init-unknown@example.com")
    response = await client.post(f"{REQUESTS}/{UNISSUED_CODE}/approve", headers=headers)
    assert response.status_code == 404
