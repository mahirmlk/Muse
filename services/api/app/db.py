"""Database engine/session wiring.

One PostgreSQL database per deployment in hosted mode; local development and
tests may use SQLite. Workspace isolation is enforced in queries (composite
keys include workspace ID) and, on PostgreSQL, by row policies installed by
the Alembic migrations using transaction-local ``app.workspace_id`` context.
"""

from __future__ import annotations

import contextvars
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

workspace_context: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "workspace_id", default=None
)


class Base(DeclarativeBase):
    pass


def _engine_for(url: str):
    if url.startswith("sqlite"):
        return create_engine(
            url,
            connect_args={"check_same_thread": False},
            pool_pre_ping=True,
            future=True,
        )
    kwargs: dict = {"pool_pre_ping": True, "future": True}
    if "-pooler" in url:
        # PgBouncer pooled endpoint (e.g. Neon): server connections are
        # shared across clients, so client-side pooling and prepared
        # statements both break. Use NullPool and disable prepares.
        from sqlalchemy.pool import NullPool

        kwargs["poolclass"] = NullPool
        kwargs["connect_args"] = {"prepare_threshold": None}
    return create_engine(url, **kwargs)


_settings = get_settings()
engine = _engine_for(_settings.sqlalchemy_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def bind_context(db: Session, workspace_id: str | None = None, user_id: str | None = None) -> None:
    """Set transaction-local RLS context (PostgreSQL only; no-op on SQLite).

    Must be called inside the transaction that will run tenant queries —
    ``SET LOCAL`` ends at commit. Handlers bind workspace context after
    membership is verified; membership-list queries bind user context.
    """
    if workspace_id is not None:
        workspace_context.set(workspace_id)
    try:
        dialect = db.get_bind().dialect.name
    except Exception:  # noqa: BLE001 - no bind yet; contextvar still recorded
        return
    if dialect != "postgresql":
        return
    from sqlalchemy import text

    if workspace_id is not None:
        db.execute(text("SELECT set_config('app.workspace_id', :v, true)"), {"v": workspace_id})
    if user_id is not None:
        db.execute(text("SELECT set_config('app.user_id', :v, true)"), {"v": user_id})


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create tables if missing (local/tests). Migrations own hosted schema."""
    from app import models  # noqa: F401  (register mappers)

    Base.metadata.create_all(bind=engine)
