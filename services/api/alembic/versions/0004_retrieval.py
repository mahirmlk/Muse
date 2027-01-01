"""Retrieval tables: chunks, retrieval runs, evidence (+ pgvector/FTS on PG).

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

import os
import sys
import pathlib

from alembic import op
import sqlalchemy as sa

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from app import models  # noqa: E402
from app.db import Base  # noqa: E402

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TABLES = [
    models.Chunk.__table__,
    models.RetrievalRun.__table__,
    models.Evidence.__table__,
]
TENANT_TABLES = ["chunks", "retrieval_runs", "evidence"]
WS = "nullif(current_setting('app.workspace_id', true), '')"


def _embedding_dim() -> int:
    raw = os.environ.get("EMBEDDING_DIMENSIONS", "").strip()
    try:
        return int(raw) if raw else 64
    except ValueError:
        return 64


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, tables=TABLES, checkfirst=True)
    inspector = sa.inspect(bind)
    version_cols = {c["name"] for c in inspector.get_columns("article_versions")}
    with op.batch_alter_table("article_versions") as batch:
        if "index_status" not in version_cols:
            batch.add_column(sa.Column("index_status", sa.String(20), nullable=True, server_default="none"))
        if "indexed_at" not in version_cols:
            batch.add_column(sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True))
    if bind.dialect.name == "postgresql":
        # Full-text search vector + GIN index (lexical path).
        op.execute(
            "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS search_vector tsvector "
            "GENERATED ALWAYS AS (to_tsvector('english', text)) STORED;"
        )
        op.execute("CREATE INDEX IF NOT EXISTS ix_chunks_search_vector ON chunks USING GIN (search_vector);")
        # pgvector exact-search column (dimension pinned by EMBEDDING_DIMENSIONS).
        dim = _embedding_dim()
        op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        op.execute(f"ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding_vec vector({dim});")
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
        op.execute("DROP INDEX IF EXISTS ix_chunks_search_vector;")
        op.execute("ALTER TABLE chunks DROP COLUMN IF EXISTS search_vector;")
        op.execute("ALTER TABLE chunks DROP COLUMN IF EXISTS embedding_vec;")
    Base.metadata.drop_all(bind=bind, tables=list(reversed(TABLES)), checkfirst=True)
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("article_versions")}
    with op.batch_alter_table("article_versions") as batch:
        if "index_status" in columns:
            batch.drop_column("index_status")
        if "indexed_at" in columns:
            batch.drop_column("indexed_at")
