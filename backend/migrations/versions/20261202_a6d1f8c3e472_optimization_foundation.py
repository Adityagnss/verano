"""evaluation optimization: cache and batch facts on profiles, cost ledger fields, reservations, answer cache

Revision ID: a6d1f8c3e472
Revises: f3a9c1d27b84
Create Date: 2026-12-02 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a6d1f8c3e472"
down_revision: str | None = "f3a9c1d27b84"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRICE = sa.Numeric(18, 8)
TIMESTAMP = sa.DateTime(timezone=True)


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32)


def upgrade() -> None:
    # model profiles: prompt caching and batch facts; a NULL price is unknown, never 0
    op.add_column(
        "model_profiles",
        sa.Column(
            "caching_style",
            _enum("caching_style", "none", "automatic", "marked"),
            server_default="none",
            nullable=False,
        ),
    )
    op.add_column("model_profiles", sa.Column("min_cache_prefix_tokens", sa.Integer(), nullable=True))
    op.add_column("model_profiles", sa.Column("cache_ttl_seconds", sa.Integer(), nullable=True))
    for column in (
        "cache_read_price_per_mtok",
        "cache_write_price_per_mtok",
        "batch_input_price_per_mtok",
        "batch_output_price_per_mtok",
    ):
        op.add_column("model_profiles", sa.Column(column, PRICE, nullable=True))
    op.add_column("model_profiles", sa.Column("price_version", sa.String(length=64), nullable=True))

    # llm_calls: `cost` stays the usage-based cost
    op.add_column("llm_calls", sa.Column("cache_write_tokens", sa.Integer(), nullable=True))
    op.add_column("llm_calls", sa.Column("cost_estimated", PRICE, nullable=True))
    op.add_column("llm_calls", sa.Column("cost_reported", PRICE, nullable=True))
    op.add_column("llm_calls", sa.Column("price_version", sa.String(length=64), nullable=True))

    # experiments: the savings the run opted into (not part of the configuration fingerprint)
    op.add_column(
        "experiments",
        sa.Column(
            "optimization",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )

    op.create_table(
        "budget_reservations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("test_case_run_id", sa.Uuid(), nullable=True),
        sa.Column("amount", PRICE, nullable=False),
        sa.Column("status", _enum("reservation_status", "held", "settled", "released", "ambiguous"), nullable=False),
        sa.Column("created_at", TIMESTAMP, server_default=sa.func.now(), nullable=False),
        sa.Column("settled_at", TIMESTAMP, nullable=True),
        sa.Column("actual_amount", PRICE, nullable=True),
        sa.ForeignKeyConstraint(
            ["experiment_id"],
            ["experiments.id"],
            name=op.f("fk_budget_reservations_experiment_id_experiments"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_reservations")),
    )
    op.create_index(
        op.f("ix_budget_reservations_experiment_id_status"), "budget_reservations", ["experiment_id", "status"]
    )

    op.create_table(
        "answer_cache",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.CHAR(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("model_profile_id", sa.Uuid(), nullable=False),
        sa.Column("output", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cached_input_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=True),
        sa.Column("created_at", TIMESTAMP, server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_answer_cache_project_id_projects"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_answer_cache")),
        sa.UniqueConstraint("key", name=op.f("uq_answer_cache_key")),
    )
    op.create_index(op.f("ix_answer_cache_project_id"), "answer_cache", ["project_id"])

    op.create_table(
        "stop_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("kind", _enum("stop_kind", "stop_runs", "drop_candidate"), nullable=False),
        sa.Column("subject", sa.String(length=400), nullable=False),
        sa.Column("would_stop_at", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", TIMESTAMP, server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["experiment_id"],
            ["experiments.id"],
            name=op.f("fk_stop_decisions_experiment_id_experiments"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stop_decisions")),
    )
    op.create_index(
        op.f("ix_stop_decisions_experiment_id_kind_subject"),
        "stop_decisions",
        ["experiment_id", "kind", "subject"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("stop_decisions")
    op.drop_table("answer_cache")
    op.drop_table("budget_reservations")
    op.drop_column("experiments", "optimization")
    for column in ("price_version", "cost_reported", "cost_estimated", "cache_write_tokens"):
        op.drop_column("llm_calls", column)
    for column in (
        "price_version",
        "batch_output_price_per_mtok",
        "batch_input_price_per_mtok",
        "cache_write_price_per_mtok",
        "cache_read_price_per_mtok",
        "cache_ttl_seconds",
        "min_cache_prefix_tokens",
        "caching_style",
    ):
        op.drop_column("model_profiles", column)
