"""Review decisions + draft current-text/approval columns.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sys
import pathlib

from alembic import op
import sqlalchemy as sa

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from app import models  # noqa: E402
from app.db import Base  # noqa: E402

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')"


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, tables=[models.Decision.__table__], checkfirst=True)
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("drafts")}
    with op.batch_alter_table("drafts") as batch:
        if "current_text" not in cols:
            batch.add_column(sa.Column("current_text", sa.Text(), nullable=True))
        if "approved_revision" not in cols:
            batch.add_column(sa.Column("approved_revision", sa.Integer(), nullable=True))
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE decisions ENABLE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY decisions_workspace_isolation ON decisions
            USING (workspace_id = {WS})
            WITH CHECK (workspace_id = {WS});
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS decisions_workspace_isolation ON decisions;")
    Base.metadata.drop_all(bind=bind, tables=[models.Decision.__table__], checkfirst=True)
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("drafts")}
    with op.batch_alter_table("drafts") as batch:
        if "current_text" in cols:
            batch.drop_column("current_text")
        if "approved_revision" in cols:
            batch.drop_column("approved_revision")
