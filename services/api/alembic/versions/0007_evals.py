"""Evaluation tables: cases, sets, runs, results.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

import sys
import pathlib

from alembic import op

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from app import models  # noqa: E402
from app.db import Base  # noqa: E402

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TABLES = [
    models.EvalCase.__table__,
    models.EvalSet.__table__,
    models.EvalRun.__table__,
    models.EvalResult.__table__,
]
TENANT_TABLES = ["eval_cases", "eval_sets", "eval_runs", "eval_results"]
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
