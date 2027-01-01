"""Foundation tables: identity, workspaces, sessions, connections, outbox.

Revision ID: 0001
Revises:
Create Date: 2026-01-01

Tenant tables created here get PostgreSQL row policies keyed on the
transaction-local ``app.workspace_id`` setting (non-owner runtime role).
SQLite/local runs skip policies (single-DB dev/test only).
"""

from __future__ import annotations

import sys
import pathlib

from alembic import op

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from app import models  # noqa: E402
from app.db import Base  # noqa: E402

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = [
    models.User.__table__,
    models.Workspace.__table__,
    models.Membership.__table__,
    models.Session.__table__,
    models.MagicLink.__table__,
    models.Connection.__table__,
    models.JobOutbox.__table__,
    models.JobAttempt.__table__,
    models.AuditEvent.__table__,
]

TENANT_TABLES = ["memberships", "connections", "job_outbox"]


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, tables=TABLES, checkfirst=True)
    if bind.dialect.name == "postgresql":
        for table in TENANT_TABLES:
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
            op.execute(
                f"""
                CREATE POLICY {table}_workspace_isolation ON {table}
                USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid::text
                       OR workspace_id IS NULL)
                WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid::text
                       OR workspace_id IS NULL);
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in TENANT_TABLES:
            op.execute(f"DROP POLICY IF EXISTS {table}_workspace_isolation ON {table};")
    Base.metadata.drop_all(bind=bind, tables=list(reversed(TABLES)), checkfirst=True)
