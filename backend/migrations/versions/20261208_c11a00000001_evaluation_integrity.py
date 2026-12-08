"""evaluation integrity: validate split, split mode, content hashes, test-set looks, per-project minimum effect

Revision ID: c11a00000001
Revises: a6d1f8c3e472
Create Date: 2026-12-08 09:00:00.000000
"""

import hashlib
import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "c11a00000001"
down_revision: str | None = "a6d1f8c3e472"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SPLITS_BEFORE = ("optimize", "holdout")
SPLITS_AFTER = ("optimize", "validate", "holdout")
SCOPES_BEFORE = ("all", "optimize", "holdout")
SCOPES_AFTER = ("all", "optimize", "validate", "holdout")
BACKFILL_BATCH = 1000

TIMESTAMP = sa.DateTime(timezone=True)


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def _content_hash(inputs: Any, expected_output: Any, rubric: Any, context: Any) -> str:
    content = {"inputs": inputs, "expected_output": expected_output, "rubric": rubric, "context": context}
    text = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def _backfill_content_hashes() -> None:
    connection = op.get_bind()
    select = sa.text(
        "SELECT dataset_items.id, dataset_items.inputs, dataset_items.expected_output, dataset_items.rubric, "
        "dataset_items.context FROM dataset_items JOIN dataset_versions "
        "ON dataset_versions.id = dataset_items.dataset_version_id "
        "WHERE dataset_versions.status = 'approved' AND dataset_items.content_hash IS NULL "
        "ORDER BY dataset_items.id LIMIT :batch"
    ).columns(id=sa.Uuid(), inputs=JSONB(), expected_output=sa.Text(), rubric=JSONB(), context=JSONB())
    update = sa.text("UPDATE dataset_items SET content_hash = :h WHERE id = :id")
    while rows := connection.execute(select, {"batch": BACKFILL_BATCH}).all():
        connection.execute(
            update, [{"h": _content_hash(r.inputs, r.expected_output, r.rubric, r.context), "id": r.id} for r in rows]
        )


def upgrade() -> None:
    op.drop_constraint(op.f("ck_dataset_items_split"), "dataset_items", type_="check")
    op.create_check_constraint(op.f("ck_dataset_items_split"), "dataset_items", f"split IN ({_in(SPLITS_AFTER)})")
    op.drop_constraint(op.f("ck_experiments_split_scope"), "experiments", type_="check")
    op.create_check_constraint(
        op.f("ck_experiments_split_scope"), "experiments", f"split_scope IN ({_in(SCOPES_AFTER)})"
    )

    op.add_column("dataset_versions", sa.Column("validate_ratio", sa.Double(), nullable=True))
    op.add_column(
        "dataset_versions",
        sa.Column(
            "split_mode",
            sa.Enum("three", "two", name="split_mode", native_enum=False, create_constraint=True, length=32),
            nullable=True,
        ),
    )
    op.add_column("dataset_versions", sa.Column("near_duplicates_moved", sa.Integer(), nullable=True))
    op.execute("UPDATE dataset_versions SET split_mode = 'two' WHERE split_seed IS NOT NULL")

    op.add_column("dataset_items", sa.Column("content_hash", sa.CHAR(length=64), nullable=True))
    op.create_index(
        op.f("ix_dataset_items_dataset_version_id_content_hash"),
        "dataset_items",
        ["dataset_version_id", "content_hash"],
    )

    op.add_column("projects", sa.Column("min_effect", sa.Double(), nullable=True))

    op.create_table(
        "test_set_looks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=True),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("uses_before", sa.Integer(), nullable=False),
        sa.Column("reused", sa.Boolean(), nullable=False),
        sa.Column("created_at", TIMESTAMP, server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_test_set_looks_project_id_projects"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_test_set_looks_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["experiment_id"],
            ["experiments.id"],
            name=op.f("fk_test_set_looks_experiment_id_experiments"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["optimization_sessions.id"],
            name=op.f("fk_test_set_looks_session_id_optimization_sessions"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_test_set_looks")),
        sa.UniqueConstraint("experiment_id", name=op.f("uq_test_set_looks_experiment_id")),
    )
    op.create_index(op.f("ix_test_set_looks_project_id_id"), "test_set_looks", ["project_id", "id"])
    op.create_index(op.f("ix_test_set_looks_dataset_version_id"), "test_set_looks", ["dataset_version_id"])

    _backfill_content_hashes()


def downgrade() -> None:
    op.drop_table("test_set_looks")
    op.drop_column("projects", "min_effect")
    op.drop_index(op.f("ix_dataset_items_dataset_version_id_content_hash"), table_name="dataset_items")
    op.drop_column("dataset_items", "content_hash")
    op.drop_column("dataset_versions", "near_duplicates_moved")
    op.drop_column("dataset_versions", "split_mode")
    op.drop_column("dataset_versions", "validate_ratio")

    op.execute("UPDATE dataset_items SET split = 'holdout' WHERE split = 'validate'")
    op.execute("UPDATE experiments SET split_scope = 'holdout' WHERE split_scope = 'validate'")
    op.drop_constraint(op.f("ck_dataset_items_split"), "dataset_items", type_="check")
    op.create_check_constraint(op.f("ck_dataset_items_split"), "dataset_items", f"split IN ({_in(SPLITS_BEFORE)})")
    op.drop_constraint(op.f("ck_experiments_split_scope"), "experiments", type_="check")
    op.create_check_constraint(
        op.f("ck_experiments_split_scope"), "experiments", f"split_scope IN ({_in(SCOPES_BEFORE)})"
    )
