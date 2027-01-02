"""Phase 0: health, session login, workspace selection, isolation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config import Settings
from app.db import SessionLocal
from app.models import JobOutbox, MagicLink
from app.security import new_token, token_hash
from tests.conftest import (
    csrf_headers,
    login_client,
    make_user,
    make_workspace,
    unique_email,
    workspace_id,
)


def _two_workspaces_with_users():
    make_workspace("ws-a", "Workspace A")
    make_workspace("ws-b", "Workspace B")
    user_a = make_user(unique_email("a"), "ws-a", "operator")
    make_user(unique_email("b"), "ws-b", "operator")
    return user_a


def test_health_live_and_ready(client):
    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"
    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"] == {"database": "ok", "schema": "ok"}


def test_health_live_reports_integration_mode(client):
    live = client.get("/health/live")
    assert live.json()["integration_mode"] == "fixture"


def test_worker_handlers_registered_with_app(client):
    # The standalone worker process imports app.main; building the app must
    # register every job kind, or the worker idles with handlers=[].
    from app.jobs.worker import HANDLERS

    assert {"article.index", "draft.generate", "zendesk.sync"} <= set(HANDLERS)


def test_postgres_url_normalized_to_psycopg():
    # Hosted providers (Neon) hand out bare postgresql:// DSNs; SQLAlchemy
    # would otherwise pick the psycopg2 dialect, which we do not install.
    runtime = Settings(
        _env_file=None, DATABASE_URL="postgresql://u:p@ep-host.example/db?sslmode=require"
    )
    assert runtime.sqlalchemy_url.startswith("postgresql+psycopg://")
    migration = Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///./x.db",
        MIGRATION_DATABASE_URL="postgres://u:p@ep-host.example/db",
    )
    assert migration.migration_url.startswith("postgresql+psycopg://")


def test_login_wrong_password_then_success(client):
    _two_workspaces_with_users()
    email = unique_email("login")
    make_user(email, "ws-a", "viewer", password="CorrectPass!9")
    bad = client.post("/api/v1/auth/login", json={"email": email, "password": "WrongPass!9"})
    assert bad.status_code == 401
    assert bad.json()["code"] == "invalid_credentials"
    assert bad.json()["request_id"]
    ok = client.post("/api/v1/auth/login", json={"email": email, "password": "CorrectPass!9"})
    assert ok.status_code == 200
    assert ok.json()["user"]["email"] == email
    assert "muse_session" in str(client.cookies) or client.cookies.get("muse_session")


def test_me_requires_auth(client):
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 401


def test_second_workspace_cannot_select_or_read_first(client):
    user_a = _two_workspaces_with_users()
    c = login_client(user_a.email)
    ws_b = workspace_id("ws-b")
    # Selecting another workspace without membership is indistinguishable from missing.
    resp = c.post(f"/api/v1/workspaces/{ws_b}/select", headers=csrf_headers(c), json={})
    assert resp.status_code == 409 or resp.status_code == 404 or resp.status_code == 422
    # A job that exists in workspace B must look missing from workspace A.
    with SessionLocal() as db:
        job = JobOutbox(workspace_id=ws_b, kind="fixture.ping", payload={})
        db.add(job)
        db.commit()
        job_id = job.id
    missing = c.get(f"/api/v1/jobs/{job_id}")
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"


def test_create_workspace_and_slug_conflict(client):
    make_workspace("ws-a")
    user = make_user(unique_email("maker"), "ws-a", "operator")
    c = login_client(user.email)
    created = c.post(
        "/api/v1/workspaces",
        json={"name": "My Team", "slug": "my-team"},
        headers=csrf_headers(c),
    )
    assert created.status_code == 201
    assert created.json()["slug"] == "my-team"
    conflict = c.post(
        "/api/v1/workspaces",
        json={"name": "Duplicate", "slug": "my-team"},
        headers=csrf_headers(c),
    )
    assert conflict.status_code == 409


def test_magic_link_single_use(client):
    make_workspace("ws-a")
    user = make_user(unique_email("magic"), "ws-a", "owner")
    raw = new_token()
    with SessionLocal() as db:
        db.add(
            MagicLink(
                user_id=user.id,
                workspace_id=workspace_id("ws-a"),
                token_hash=token_hash(raw),
                expires_at=datetime.now(UTC) + timedelta(minutes=15),
            )
        )
        db.commit()
    first = client.post("/api/v1/auth/magic", json={"token": raw})
    assert first.status_code == 200
    second = client.post("/api/v1/auth/magic", json={"token": raw})
    assert second.status_code == 401


def test_settings_production_rejects_fixture_mode():
    try:
        Settings(
            app_env="production",
            integration_mode="fixture",
            app_origin="https://example.test",
            session_secret="x" * 40,
        )
    except Exception as exc:
        assert "fixture" in str(exc).lower()
    else:
        raise AssertionError("production + fixture must be rejected")


def test_settings_sandbox_reports_missing_keys():
    s = Settings(
        app_env="local",
        integration_mode="sandbox",
        ai_drafts_enabled=True,
        connected_workspace_id="",
        zendesk_subdomain="",
        zendesk_oauth_token="",
        openai_api_key="",
    )
    missing = s.missing_connected_config()
    assert "CONNECTED_WORKSPACE_ID" in missing
    assert "ZENDESK_SUBDOMAIN" in missing
    assert "OPENAI_API_KEY" in missing
    fixture = Settings(app_env="local", integration_mode="fixture")
    assert fixture.missing_connected_config() == []
    assert fixture.paid_ai_enabled is False


def test_api_key_wiring_without_network():
    """Dummy keys satisfy sandbox config checks; zero budget still disables paid AI."""
    import uuid as _uuid

    wired = Settings(
        app_env="local",
        integration_mode="sandbox",
        connected_workspace_id=str(_uuid.uuid4()),
        zendesk_subdomain="example",
        zendesk_oauth_token="dummy-token",
        ai_drafts_enabled=True,
        openai_api_key="dummy-key",
        openai_model="dummy-model",
        daily_model_budget_usd="0",
    )
    assert wired.missing_connected_config() == []
    assert wired.paid_ai_enabled is False  # zero budget disables paid calls

    funded = Settings(
        app_env="local",
        integration_mode="sandbox",
        connected_workspace_id=str(_uuid.uuid4()),
        zendesk_subdomain="example",
        zendesk_oauth_token="dummy-token",
        ai_drafts_enabled=True,
        openai_api_key="dummy-key",
        openai_model="dummy-model",
        daily_model_budget_usd="5",
    )
    assert funded.paid_ai_enabled is True


def test_csrf_required_without_origin_header(client):
    # Origin-stripped requests must fail closed: a mutation carrying the
    # session cookie but no CSRF token is rejected even with no Origin.
    user_a = _two_workspaces_with_users()
    c = login_client(user_a.email)
    ws_a = workspace_id("ws-a")
    bare = c.post(f"/api/v1/workspaces/{ws_a}/select", json={})
    assert bare.status_code == 403
    assert bare.json()["code"] == "csrf_failed"
    # Non-browser clients can still mutate by presenting the token itself.
    token_only = c.post(
        f"/api/v1/workspaces/{ws_a}/select",
        json={},
        headers={"X-CSRF-Token": c.cookies.get("muse_csrf", "")},
    )
    assert token_only.status_code == 200
    # A foreign Origin is rejected before the token is even considered.
    foreign = c.post(
        f"/api/v1/workspaces/{ws_a}/select",
        json={},
        headers={**csrf_headers(c), "Origin": "https://evil.example"},
    )
    assert foreign.status_code == 403
    assert foreign.json()["code"] == "origin_rejected"


def test_magic_link_throttled_after_failures(client):
    make_workspace("ws-a")
    user = make_user(unique_email("magic-throttle"), "ws-a", "owner")
    raw = new_token()
    with SessionLocal() as db:
        db.add(
            MagicLink(
                user_id=user.id,
                workspace_id=workspace_id("ws-a"),
                token_hash=token_hash(raw),
                expires_at=datetime.now(UTC) + timedelta(minutes=15),
            )
        )
        db.commit()
    for _ in range(5):
        bad = client.post("/api/v1/auth/magic", json={"token": "wrong-token-value"})
        assert bad.status_code == 401
    throttled = client.post("/api/v1/auth/magic", json={"token": raw})
    assert throttled.status_code == 429
    assert throttled.json()["code"] == "rate_limited"


def test_request_id_header_is_sanitised(client):
    good = client.get("/health/live", headers={"x-request-id": "req-123_abc.test"})
    assert good.headers["x-request-id"] == "req-123_abc.test"
    bad = client.get("/health/live", headers={"x-request-id": "bad id with spaces!"})
    assert bad.headers["x-request-id"] != "bad id with spaces!"
    assert bad.headers["x-request-id"]


def test_login_unknown_email_same_error(client):
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.test", "password": "Whatever!123"},
    )
    assert resp.status_code == 401
    assert resp.json()["code"] == "invalid_credentials"


def test_logout_clears_cookies_and_revokes():
    make_workspace("ws-a")
    user = make_user(unique_email("out"), "ws-a", "operator")
    c = login_client(user.email)
    resp = c.post("/api/v1/auth/logout", headers=csrf_headers(c))
    assert resp.status_code == 200
    assert resp.json()["status"] == "signed_out"
    combined = "; ".join(resp.headers.get_list("set-cookie"))
    assert "muse_session=" in combined
    assert "Max-Age=0" in combined or "Expires=" in combined
    assert c.get("/api/v1/auth/me").status_code == 401


def test_select_dangling_membership_workspace_404():
    make_workspace("ws-a")
    user = make_user(unique_email("dangle"), "ws-a", "operator")
    from app.models import Membership

    with SessionLocal() as db:
        db.add(Membership(workspace_id="missing-ws-id", user_id=user.id, role="operator"))
        db.commit()
    c = login_client(user.email)
    resp = c.post("/api/v1/workspaces/missing-ws-id/select", headers=csrf_headers(c), json={})
    assert resp.status_code == 404, resp.text


def test_settings_reject_out_of_range_numbers():
    bad = [
        {"session_ttl_minutes": 0},
        {"session_ttl_minutes": -5},
        {"http_timeout_seconds": 0},
        {"max_job_attempts": 0},
        {"retrieval_top_k": 0},
        {"knowledge_max_mb": 0},
        {"daily_model_budget_usd": "-1"},
        {"max_output_tokens": 0},
        {"embedding_dimensions": 0},
    ]
    for kwargs in bad:
        try:
            Settings(_env_file=None, app_env="local", **kwargs)
        except Exception:
            continue
        raise AssertionError(f"Settings accepted out-of-range {kwargs}")
    ok = Settings(_env_file=None, app_env="local", session_ttl_minutes=480)
    assert ok.session_ttl_minutes == 480


def test_session_last_seen_write_is_throttled():
    from app.models import Session as DbSession

    make_workspace("ws-a")
    user = make_user(unique_email("seen"), "ws-a", "operator")
    c = login_client(user.email)
    token = c.cookies.get("muse_session")
    assert token

    def _last_seen():
        with SessionLocal() as db:
            row = db.scalar(select(DbSession).where(DbSession.token_hash == token_hash(token)))
            assert row is not None
            return row.last_seen_at

    with SessionLocal() as db:
        row = db.scalar(select(DbSession).where(DbSession.token_hash == token_hash(token)))
        assert row is not None
        recent = datetime.now(UTC) - timedelta(seconds=30)
        row.last_seen_at = recent
        db.commit()
    assert c.get("/api/v1/auth/me").status_code == 200
    stored = _last_seen()
    stored_aw = stored if stored.tzinfo else stored.replace(tzinfo=UTC)
    assert abs((stored_aw - recent).total_seconds()) < 2

    with SessionLocal() as db:
        row = db.scalar(select(DbSession).where(DbSession.token_hash == token_hash(token)))
        assert row is not None
        stale = datetime.now(UTC) - timedelta(seconds=120)
        row.last_seen_at = stale
        db.commit()
    assert c.get("/api/v1/auth/me").status_code == 200
    stored = _last_seen()
    stored_aw = stored if stored.tzinfo else stored.replace(tzinfo=UTC)
    assert stored_aw > stale + timedelta(seconds=60)


def test_fixture_mode_blocks_vendor_network():
    from app.adapters.base import FixtureNetworkBlocked, assert_network_allowed

    fixture = Settings(app_env="local", integration_mode="fixture")
    try:
        assert_network_allowed(fixture, "openai")
    except FixtureNetworkBlocked:
        pass
    else:
        raise AssertionError("fixture mode must block vendor network calls")
