"""Enforce unique job idempotency keys (partial index).

enqueue() deduplicated by select-then-insert, which races concurrent
writers into duplicate logical jobs. A partial unique index on non-empty
idempotency keys makes the database the arbiter; enqueue() catches the
loser's violation inside a savepoint and returns the winner's row.

Existing databases with duplicate non-empty keys must deduplicate first
(one row per idempotency_key, e.g. keep the earliest created_at), or this
migration will fail loudly rather than silently drop jobs.

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def _index_exists() -> bool:
    # Migrations here create tables from current model metadata
    # (0001 create_all), so fresh databases already carry this index
    # before 0009 runs; existing databases do not. Guard both ways.
    bind = op.get_bind()
    return "uq_job_idempotency_key" in {
        ix["name"] for ix in sa.inspect(bind).get_indexes("job_outbox")
    }


def upgrade() -> None:
    if _index_exists():
        return
    op.create_index(
        "uq_job_idempotency_key",
        "job_outbox",
        ["idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key != ''"),
        postgresql_where=sa.text("idempotency_key != ''"),
    )


def downgrade() -> None:
    if _index_exists():
        op.drop_index("uq_job_idempotency_key", table_name="job_outbox")
