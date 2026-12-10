"""A test case import can remove emails, phone numbers and card numbers before anything is stored."""

import httpx
import pytest

from app.core.jobs import InlineJobQueue
from app.core.pii import EMAIL
from tests.helpers import Session, map_file, upload

pytestmark = [pytest.mark.integration, pytest.mark.datasets]

GOLDEN = b"input_file,expected\ncase1.txt,Reply to ada@example.com\n"


async def test_a_scrubbed_import_stores_no_email_or_phone_in_any_test_case(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue
) -> None:
    base = f"/api/v1/projects/{session.project_id}"
    text = b"Mail ada@example.com or call +44 20 7946 0958"
    attached = await client.post(
        f"{base}/input-files",
        files={"file": ("case1.txt", text, "application/octet-stream")},
        data={"purpose": "input", "scrub_pii": "true"},
        headers=session.headers,
    )
    assert attached.status_code == 201, attached.text
    await jobs.drain()
    golden = (await upload(client, session, "golden.csv", GOLDEN)).json()["id"]
    await jobs.drain()
    mapping = {"input_file": "input_file", "expected_output": "expected"}
    assert (await map_file(client, session, golden, mapping)).status_code == 200
    await jobs.drain()
    imported = await client.post(
        f"{base}/input-files/{golden}/import", json={"scrub_pii": True}, headers=session.headers
    )
    assert imported.status_code == 200, imported.text
    await jobs.drain()

    version = (await client.get(f"{base}/dataset-versions/current", headers=session.headers)).json()
    listed = await client.get(f"{base}/dataset-versions/{version['id']}/items", headers=session.headers)
    shown = [f"{item['inputs']} {item['expected_output']}" for item in listed.json()["items"]]
    assert shown
    assert not any(EMAIL.search(line) or "7946" in line for line in shown)
    assert any("[email]" in line and "[phone]" in line for line in shown)
