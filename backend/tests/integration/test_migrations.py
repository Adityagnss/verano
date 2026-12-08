"""
Migration check: on a fresh, separate database, the migrations upgrade to head, match the
models exactly (`alembic check`), downgrade to an empty schema and upgrade again. This is
what makes "every migration is reversible and nothing is missing" a gate, not a hope.
"""

import asyncio
import json
import uuid
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.modules.datasets.domain import case_content_hash
from tests.helpers import ROOT

pytestmark = pytest.mark.integration

BEFORE_INTEGRITY = "a6d1f8c3e472"


async def _run(url: str, statement: str) -> list[object]:
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        result = await connection.execute(text(statement))
        rows: list[object] = list(result.scalars().all()) if result.returns_rows else []
    await engine.dispose()
    return rows


@pytest.fixture
def scratch_database(settings: Settings) -> Iterator[str]:
    name = f"verano_migrations_{uuid.uuid4().hex[:8]}"
    asyncio.run(_run(settings.database_url, f'CREATE DATABASE "{name}"'))
    yield make_url(settings.database_url).set(database=name).render_as_string(hide_password=False)
    asyncio.run(_run(settings.database_url, f'DROP DATABASE "{name}" WITH (FORCE)'))


def alembic(url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.attributes["database_url"] = url
    return config


def tables(url: str) -> list[object]:
    return asyncio.run(_run(url, "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"))


def test_migrations_match_the_models_and_downgrade_to_an_empty_schema(scratch_database: str) -> None:
    config = alembic(scratch_database)
    command.upgrade(config, "head")
    command.check(config)
    assert len(tables(scratch_database)) > 1
    command.downgrade(config, "base")
    assert tables(scratch_database) == ["alembic_version"]
    command.upgrade(config, "head")


def test_the_integrity_migration_backfills_content_hashes_and_marks_approved_versions_two_split(
    scratch_database: str,
) -> None:
    config = alembic(scratch_database)
    command.upgrade(config, BEFORE_INTEGRITY)
    ids = {name: uuid.uuid4() for name in ("user", "organization", "project", "dataset", "approved", "draft")}
    asked = {"question": "Why?", "n": 1}
    other = {"question": "Who?"}
    first, second, third = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    cases = [
        (first, "approved", asked, "'Because.'", "NULL", "[]", "'holdout'"),
        (second, "approved", other, "NULL", "'[\"be brief\"]'::jsonb", '["notes"]', "'optimize'"),
        (third, "draft", asked, "'Because.'", "NULL", "[]", "NULL"),
    ]
    setup = [
        f"INSERT INTO users (id, email, name, password_hash) VALUES ('{ids['user']}', 'a@example.test', 'A', 'x')",
        f"INSERT INTO organizations (id, name, is_personal) VALUES ('{ids['organization']}', 'Org', true)",
        "INSERT INTO projects (id, organization_id, name, created_by) "
        f"VALUES ('{ids['project']}', '{ids['organization']}', 'P', '{ids['user']}')",
        f"INSERT INTO datasets (id, project_id, name) VALUES ('{ids['dataset']}', '{ids['project']}', 'D')",
        "INSERT INTO dataset_versions (id, dataset_id, version, status, split_seed) "
        f"VALUES ('{ids['approved']}', '{ids['dataset']}', 1, 'approved', 5)",
        "INSERT INTO dataset_versions (id, dataset_id, version, status) "
        f"VALUES ('{ids['draft']}', '{ids['dataset']}', 2, 'draft')",
    ]
    for case_id, version, inputs, answer, rubric, context, split in cases:
        setup.append(
            "INSERT INTO dataset_items (id, dataset_version_id, inputs, expected_output, rubric, category, tags, "
            f"source, review_status, split, context, extra, position) VALUES ('{case_id}', '{ids[version]}', "
            f"'{json.dumps(inputs)}'::jsonb, {answer}, {rubric}, 'happy_path', '[]'::jsonb, "
            f"'generated', 'approved', {split}, '{context}'::jsonb, '{{}}'::jsonb, 0)"
        )
    for statement in setup:
        asyncio.run(_run(scratch_database, statement))

    command.upgrade(config, "head")

    rows = asyncio.run(
        _run(scratch_database, "SELECT id::text || ':' || coalesce(content_hash, '') FROM dataset_items")
    )
    hashes = dict(str(row).split(":") for row in rows)
    assert hashes[str(first)] == case_content_hash(asked, "Because.", None, [])
    assert hashes[str(second)] == case_content_hash(other, None, ["be brief"], ["notes"])
    assert hashes[str(third)] == ""
    modes = asyncio.run(
        _run(scratch_database, "SELECT coalesce(split_mode, 'none') FROM dataset_versions ORDER BY version")
    )
    assert modes == ["two", "none"]
