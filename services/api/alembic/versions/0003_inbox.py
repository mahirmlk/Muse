"""Inbox tables: articles, article versions, tickets, ticket versions.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sys
import pathlib

from alembic import op
import sqlalchemy as sa

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from app import models  # noqa: E402
from app.db import Base  # noqa: E402

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = [
    models.Article.__table__,
    models.ArticleVersion.__table__,
    models.Ticket.__table__,
    models.TicketVersion.__table__,
]

TENANT_TABLES = ["articles", "article_versions", "tickets", "ticket_versions"]
WS = "nullif(current_setting('app.workspace_id', true), '')"


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, tables=TABLES, checkfirst=True)
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("memberships")}
    if "groups" not in columns:
        op.add_column("memberships", sa.Column("groups", sa.JSON(), nullable=True))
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
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("memberships")}
    if "groups" in columns:
        op.drop_column("memberships", "groups")
    Base.metadata.drop_all(bind=bind, tables=list(reversed(TABLES)), checkfirst=True)
