"""Drafts + usage ledger.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sys
import pathlib

from alembic import op

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from app import models  # noqa: E402
from app.db import Base  # noqa: E402

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLES = [models.Draft.__table__, models.UsageRecord.__table__]
TENANT_TABLES = ["drafts", "usage_records"]
WS = "nullif(current_setting('app.workspace_id', true), '')"


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, tables=TABLES, checkfirst=True)
    if bind.dialect.name == "postgresql":
        for table in TENANT_TABLES:
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
            op.execute(
                f"""
                CREATE POLICY {table}_workspace_isolation ON {table}
                USING (workspace_id = {WS})
                WITH CHECK (workspace_id = {WS});
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in TENANT_TABLES:
            op.execute(f"DROP POLICY IF EXISTS {table}_workspace_isolation ON {table};")
    Base.metadata.drop_all(bind=bind, tables=list(reversed(TABLES)), checkfirst=True)
