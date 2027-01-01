"""Test harness: isolated SQLite DB, fixture mode, no vendor network.

Env vars are set before importing the app because settings/engine bind at
import time. Each test starts from truncated tables and fresh clients, so
two-workspace isolation tests exercise the real API + session cookies.
"""

from __future__ import annotations

import os
import pathlib
import uuid

_DB_DIR = pathlib.Path(__file__).resolve().parent / ".test-db"
_DB_DIR.mkdir(exist_ok=True)
_DB_PATH = _DB_DIR / "muse_test.db"
_SQLITE_URL = f"sqlite:///{_DB_PATH.as_posix()}"

os.environ["DATABASE_URL"] = _SQLITE_URL
os.environ["MIGRATION_DATABASE_URL"] = _SQLITE_URL
os.environ["APP_ENV"] = "test"
os.environ["INTEGRATION_MODE"] = "fixture"
os.environ["SESSION_SECRET"] = "test-only-session-secret-0123456789abcdef"
os.environ["APP_ORIGIN"] = "http://localhost:3000"
os.environ["AI_DRAFTS_ENABLED"] = "false"
os.environ["DAILY_MODEL_BUDGET_USD"] = "0"
os.environ["OPENAI_API_KEY"] = ""
os.environ["ZENDESK_OAUTH_TOKEN"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import security  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Article,
    ArticleVersion,
    AuditEvent,
    Chunk,
    Connection,
    Decision,
    Draft,
    EvalCase,
    EvalResult,
    EvalRun,
    EvalSet,
    Evidence,
    JobAttempt,
    JobOutbox,
    MagicLink,
    Membership,
    RetrievalRun,
    Ticket,
    TicketVersion,
    UsageRecord,
    User,
    Workspace,
)
from app.models import Session as DbSession
from app.security import hash_password  # noqa: E402

_TABLES = [
    JobAttempt,
    AuditEvent,
    MagicLink,
    DbSession,
    Decision,
    EvalResult,
    EvalRun,
    EvalSet,
    EvalCase,
    Draft,
    UsageRecord,
    Evidence,
    Chunk,
    RetrievalRun,
    TicketVersion,
    ArticleVersion,
    Ticket,
    Article,
    Membership,
    Connection,
    JobOutbox,
    User,
    Workspace,
]


@pytest.fixture(scope="session", autouse=True)
def _schema():
    if _DB_PATH.exists():
        _DB_PATH.unlink()
    init_db()
    yield


@pytest.fixture(autouse=True)
def _clean():
    with SessionLocal() as db:
        for table in _TABLES:
            db.query(table).delete()
        db.commit()
    security._failures.clear()  # noqa: SLF001 - test isolation
    yield


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app, raise_server_exceptions=True)


def make_workspace(slug: str, name: str = "") -> Workspace:
    with SessionLocal() as db:
        ws = Workspace(slug=slug, name=name or slug)
        db.add(ws)
        db.commit()
        db.refresh(ws)
        return ws


def make_user(
    email: str,
    workspace_slug: str,
    role: str,
    password: str = "TestPass!123",
    groups: list[str] | None = None,
) -> User:
    with SessionLocal() as db:
        ws = db.query(Workspace).filter_by(slug=workspace_slug).one()
        user = User(
            email=email, display_name=email.split("@")[0], password_hash=hash_password(password)
        )
        db.add(user)
        db.flush()
        db.add(
            Membership(workspace_id=ws.id, user_id=user.id, role=role, groups=list(groups or []))
        )
        db.commit()
        db.refresh(user)
        return user


def unique_email(tag: str) -> str:
    return f"{tag}-{uuid.uuid4().hex[:8]}@example.test"


def login_client(email: str, password: str = "TestPass!123") -> TestClient:
    c = TestClient(app, raise_server_exceptions=True)
    resp = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return c


def csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get("muse_csrf", "")
    return {"X-CSRF-Token": token, "Origin": "http://localhost:3000"}


def workspace_id(slug: str) -> str:
    with SessionLocal() as db:
        return db.query(Workspace).filter_by(slug=slug).one().id
