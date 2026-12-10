"""
Row-level security cost (ROAD_TO_TRUST 6.1): how much latency would Postgres row-level security add to representative
project-scoped queries, before anyone builds it.

Seeds a throw-away database with organizations, projects and a large `traffic_traces` table, then times four queries
(a page of 50 by keyset, a count and mean, the last 7 days by day, one row by id) under three variants: no policy, a
policy on the project id, and a policy on the workspace (a sub-select of the projects of one organization). Nothing is
added to the application: the policies exist only in the throw-away database and are dropped after each variant.

Every variant runs as the same non-superuser role (`SET LOCAL ROLE`), because superusers bypass row-level security and
would make the policies look free. Each timing covers the whole transaction on a fresh connection checkout, including
the statement that sets the tenant, because that is what the app would pay on every request. The projects take turns,
so one project's cache does not decide the result.

Run it with `cd backend && uv run python -m benchmarks.rls_cost`. It uses Testcontainers Postgres (no Valkey), or the
database named by VERANO_TEST_DATABASE_URL, and prints a markdown table with the overhead against no policy, the first
line of the plan of the count query for each variant, the Postgres version and the machine. The numbers feed the
row-level security ADR.
"""

import asyncio
import os
import platform
import statistics
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from app.modules.auth.models import Membership, Organization, User
from app.modules.auth.schemas import MembershipRole
from app.modules.projects.models import Project
from tests.helpers import ROOT, TEST_CONTAINER_LABELS, compose_image

ORGANIZATIONS = 2
PROJECTS_PER_ORGANIZATION = 2
ROWS_PER_PROJECT = 200_000
WARMUP = 20
CALLS = 200
APP_ROLE = "verano_rls_bench"
KEYSET_CURSOR = "ffffffff-ffff-ffff-ffff-ffffffffffff"
BASELINE = "no policy"
PLAN_QUERY = "count and mean"
P95_INDEX = 18

CREATE_ROLE = f"CREATE ROLE {APP_ROLE} NOLOGIN"
GRANT_SELECT = f"GRANT SELECT ON traffic_traces, projects TO {APP_ROLE}"
ANALYZE = ("ANALYZE traffic_traces", "ANALYZE projects")
SWITCH_ROLE = f"SET LOCAL ROLE {APP_ROLE}"
SERVER_VERSION = "SHOW server_version"

SEED_TRACES = """
INSERT INTO traffic_traces (id, created_at, project_id, source, external_id, started_at, input_text, output_text,
                            status, meta, topic_hash, latency_ms)
SELECT gen_random_uuid(), now(), :project, 'bench', 'bench-' || g, now() - make_interval(secs => g),
       'question ' || g, 'answer ' || g, 'ok', '{}'::jsonb, substr(md5(g::text), 1, 12), g % 5000
FROM generate_series(1, :rows) AS g
"""
FIRST_ROW = "SELECT id FROM traffic_traces WHERE project_id = :project ORDER BY id LIMIT 1"


@dataclass(frozen=True)
class Variant:
    name: str
    setup_sql: tuple[str, ...]
    teardown_sql: tuple[str, ...]
    tenant_sql: str | None


@dataclass(frozen=True)
class Query:
    name: str
    sql: str


@dataclass(frozen=True)
class Target:
    project: str
    organization: str
    row_id: str


@dataclass(frozen=True)
class Row:
    variant: str
    query: str
    median_ms: float
    p95_ms: float
    plan: str | None


def policy_variant(name: str, policy: str, using: str, setting: str, parameter: str) -> Variant:
    return Variant(
        name=name,
        setup_sql=(
            "ALTER TABLE traffic_traces ENABLE ROW LEVEL SECURITY",
            f"CREATE POLICY {policy} ON traffic_traces FOR SELECT TO {APP_ROLE} USING ({using})",
        ),
        teardown_sql=(
            f"DROP POLICY {policy} ON traffic_traces",
            "ALTER TABLE traffic_traces DISABLE ROW LEVEL SECURITY",
        ),
        tenant_sql=f"SELECT set_config('verano.{setting}', :{parameter}, true)",
    )


VARIANTS = (
    Variant(name=BASELINE, setup_sql=(), teardown_sql=(), tenant_sql=None),
    policy_variant(
        "policy: project id",
        "bench_project",
        "project_id = current_setting('verano.project_id', true)::uuid",
        "project_id",
        "project",
    ),
    policy_variant(
        "policy: workspace",
        "bench_workspace",
        "project_id IN (SELECT id FROM projects "
        "WHERE organization_id = current_setting('verano.organization_id', true)::uuid)",
        "organization_id",
        "organization",
    ),
)

QUERIES = (
    Query(
        "page of 50 (keyset)",
        "SELECT id, started_at, status FROM traffic_traces WHERE project_id = :project AND id < :cursor "
        "ORDER BY id DESC LIMIT 50",
    ),
    Query(PLAN_QUERY, "SELECT count(*), avg(latency_ms) FROM traffic_traces WHERE project_id = :project"),
    Query(
        "last 7 days by day",
        "SELECT date_trunc('day', started_at) AS day, count(*) FROM traffic_traces "
        "WHERE project_id = :project AND started_at > now() - interval '7 days' GROUP BY day",
    ),
    Query("one row by id", "SELECT * FROM traffic_traces WHERE project_id = :project AND id = :row_id"),
)


def parameters(sql: str, target: Target) -> dict[str, str]:
    every = {
        "project": target.project,
        "organization": target.organization,
        "row_id": target.row_id,
        "cursor": KEYSET_CURSOR,
    }
    return {key: value for key, value in every.items() if f":{key}" in sql}


def targets_in_turn(targets: list[Target]) -> Iterator[Target]:
    while True:
        yield from targets


async def migrate(database_url: str) -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.attributes["database_url"] = database_url
    await asyncio.to_thread(command.upgrade, config, "head")


async def seed(engine: AsyncEngine) -> list[Target]:
    projects: list[tuple[uuid.UUID, uuid.UUID]] = []
    async with AsyncSession(engine) as session:
        for number in range(ORGANIZATIONS):
            user = User(
                email=f"rls-{number}-{uuid.uuid4().hex[:8]}@example.com", name=f"Bench {number}", password_hash="x"
            )
            organization = Organization(name=f"Bench organization {number}", is_personal=False)
            session.add_all([user, organization])
            await session.flush()
            session.add(Membership(organization_id=organization.id, user_id=user.id, role=MembershipRole.OWNER))
            for index in range(PROJECTS_PER_ORGANIZATION):
                project = Project(organization_id=organization.id, name=f"Bench {number}-{index}", created_by=user.id)
                session.add(project)
                await session.flush()
                projects.append((project.id, organization.id))
        await session.commit()
    targets: list[Target] = []
    async with engine.begin() as connection:
        for project_id, _ in projects:
            await connection.execute(text(SEED_TRACES), {"project": str(project_id), "rows": ROWS_PER_PROJECT})
        for statement in ANALYZE:
            await connection.execute(text(statement))
        await connection.execute(text(CREATE_ROLE))
        await connection.execute(text(GRANT_SELECT))
        for project_id, organization_id in projects:
            first = await connection.execute(text(FIRST_ROW), {"project": str(project_id)})
            targets.append(Target(str(project_id), str(organization_id), str(first.scalar_one())))
    return targets


async def run_once(engine: AsyncEngine, variant: Variant, sql: str, target: Target) -> float:
    began = time.perf_counter()
    async with engine.begin() as connection:
        await connection.execute(text(SWITCH_ROLE))
        if variant.tenant_sql:
            await connection.execute(text(variant.tenant_sql), parameters(variant.tenant_sql, target))
        result = await connection.execute(text(sql), parameters(sql, target))
        result.fetchall()
    return (time.perf_counter() - began) * 1000


async def first_plan_line(engine: AsyncEngine, variant: Variant, sql: str, target: Target) -> str:
    async with engine.begin() as connection:
        await connection.execute(text(SWITCH_ROLE))
        if variant.tenant_sql:
            await connection.execute(text(variant.tenant_sql), parameters(variant.tenant_sql, target))
        plan = await connection.execute(text(f"EXPLAIN (ANALYZE, BUFFERS) {sql}"), parameters(sql, target))
        return str(plan.scalars().first())


async def time_query(engine: AsyncEngine, variant: Variant, query: Query, targets: list[Target]) -> Row:
    turn = targets_in_turn(targets)
    for _ in range(WARMUP):
        await run_once(engine, variant, query.sql, next(turn))
    times = [await run_once(engine, variant, query.sql, next(turn)) for _ in range(CALLS)]
    plan = await first_plan_line(engine, variant, query.sql, targets[0]) if query.name == PLAN_QUERY else None
    return Row(variant.name, query.name, statistics.median(times), statistics.quantiles(times, n=20)[P95_INDEX], plan)


async def run_statements(engine: AsyncEngine, statements: tuple[str, ...]) -> None:
    async with engine.begin() as connection:
        for statement in statements:
            await connection.execute(text(statement))


async def measure(database_url: str) -> list[Row]:
    await migrate(database_url)
    engine = create_async_engine(database_url)
    rows: list[Row] = []
    try:
        targets = await seed(engine)
        for variant in VARIANTS:
            await run_statements(engine, variant.setup_sql)
            for query in QUERIES:
                rows.append(await time_query(engine, variant, query, targets))
            await run_statements(engine, variant.teardown_sql)
    finally:
        await engine.dispose()
    return rows


async def server_version(database_url: str) -> str:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            return str((await connection.execute(text(SERVER_VERSION))).scalar_one())
    finally:
        await engine.dispose()


def report(rows: list[Row], version: str) -> None:
    baseline = {row.query: row.median_ms for row in rows if row.variant == BASELINE}
    print(
        f"Row-level security cost ({ROWS_PER_PROJECT:,} rows per project, {ORGANIZATIONS * PROJECTS_PER_ORGANIZATION}"
    )
    print(f"projects, median and 95th percentile of {CALLS} transactions after {WARMUP} warm-up runs)\n")
    print("| variant | query | median ms | p95 ms | median vs no policy (%) |")
    print("| --- | --- | ---: | ---: | ---: |")
    for row in rows:
        change = (row.median_ms / baseline[row.query] - 1) * 100
        print(f"| {row.variant} | {row.query} | {row.median_ms:.3f} | {row.p95_ms:.3f} | {change:+.1f} |")
    print(f"\nFirst plan line of '{PLAN_QUERY}' (EXPLAIN ANALYZE, BUFFERS):")
    for row in rows:
        if row.plan:
            print(f"- {row.variant}: {row.plan}")
    print(f"\nPostgres {version}; {platform.platform()}; {os.cpu_count()} CPUs")


def main() -> None:
    provided = os.environ.get("VERANO_TEST_DATABASE_URL")
    if provided:
        rows = asyncio.run(measure(provided))
        version = asyncio.run(server_version(provided))
    else:
        postgres = PostgresContainer(compose_image("postgres"), driver="asyncpg").with_kwargs(
            labels=TEST_CONTAINER_LABELS
        )
        with postgres:
            url = postgres.get_connection_url()
            rows = asyncio.run(measure(url))
            version = asyncio.run(server_version(url))
    report(rows, version)


if __name__ == "__main__":
    main()
