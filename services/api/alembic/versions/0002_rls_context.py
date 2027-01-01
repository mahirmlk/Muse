"""Fix tenant row policies to use transaction-local context set by the app.

Memberships are visible to their owner (``app.user_id``) or inside the bound
workspace (``app.workspace_id``); other tenant tables require the workspace
binding (null rows stay reserved for the narrow cross-workspace dispatcher,
whose handlers recheck membership before acting).

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')"
USR = "nullif(current_setting('app.user_id', true), '')"


def _replace_policies() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table in ("memberships", "connections", "job_outbox"):
        op.execute(f"DROP POLICY IF EXISTS {table}_workspace_isolation ON {table};")
    op.execute(
        f"""
        CREATE POLICY memberships_workspace_isolation ON memberships
        USING (workspace_id = {WS} OR user_id = {USR})
        WITH CHECK (workspace_id = {WS} OR user_id = {USR});
        """
    )
    for table in ("connections", "job_outbox"):
        op.execute(
            f"""
            CREATE POLICY {table}_workspace_isolation ON {table}
            USING (workspace_id = {WS} OR workspace_id IS NULL)
            WITH CHECK (workspace_id = {WS} OR workspace_id IS NULL);
            """
        )


def upgrade() -> None:
    _replace_policies()


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table in ("memberships", "connections", "job_outbox"):
        op.execute(f"DROP POLICY IF EXISTS {table}_workspace_isolation ON {table};")
    for table in ("memberships", "connections", "job_outbox"):
        op.execute(
            f"""
            CREATE POLICY {table}_workspace_isolation ON {table}
            USING (workspace_id = {WS} OR workspace_id IS NULL)
            WITH CHECK (workspace_id = {WS} OR workspace_id IS NULL);
            """
        )
