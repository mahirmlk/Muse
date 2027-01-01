"""Let the worker/scheduler dispatch across workspaces under RLS.

The durable outbox worker must claim jobs belonging to any workspace, and
the scheduler must scan due connections. Both are system processes: they
set the transaction-local ``app.system='1'`` flag (only code in
``app/jobs`` does this) and handlers re-bind the job's workspace before
doing tenant work. Request handlers never set the flag, so tenant
isolation for API traffic is unchanged.

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')"
SYS = "nullif(current_setting('app.system', true), '') = '1'"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table in ("connections", "job_outbox"):
        op.execute(f"DROP POLICY IF EXISTS {table}_workspace_isolation ON {table};")
        op.execute(
            f"""
            CREATE POLICY {table}_workspace_isolation ON {table}
            USING (workspace_id = {WS} OR workspace_id IS NULL OR {SYS})
            WITH CHECK (workspace_id = {WS} OR workspace_id IS NULL OR {SYS});
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table in ("connections", "job_outbox"):
        op.execute(f"DROP POLICY IF EXISTS {table}_workspace_isolation ON {table};")
        op.execute(
            f"""
            CREATE POLICY {table}_workspace_isolation ON {table}
            USING (workspace_id = {WS} OR workspace_id IS NULL)
            WITH CHECK (workspace_id = {WS} OR workspace_id IS NULL);
            """
        )
