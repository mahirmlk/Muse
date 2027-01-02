"""FastAPI entrypoint. Prefix: /api/v1 (docs/Architecture.md).

Phase 0 surface: health, session login/logout/me/magic, workspaces.
Later phases register domain routers on this same app factory.
Routers are attached lazily so each phase's branch adds exactly its slice.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import bind_context, engine, get_db
from app.deps import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    ApiError,
    WorkspaceCtx,
    csrf_protect,
    current_session,
    current_user,
    require_workspace,
)
from app.models import (
    JobOutbox,
    MagicLink,
    Membership,
    User,
    Workspace,
)
from app.models import Session as DbSession
from app.muse import audit
from app.security import (
    burn_timing,
    clear_login_failures,
    login_throttled,
    new_token,
    record_login_failure,
    token_hash,
    verify_password,
)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

log = logging.getLogger("muse.api")


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=200)


class MagicIn(BaseModel):
    token: str = Field(min_length=10)


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9][a-z0-9-]*$")


def _error_body(code: str, message: str, request_id: str, fields: dict | None = None) -> dict:
    body: dict = {"code": code, "message": message, "request_id": request_id}
    if fields:
        body["fields"] = fields
    return body


def _session_payload(db: Session, user: User, sess: DbSession) -> dict:
    # Memberships span the user's workspaces; RLS scopes them by app.user_id.
    bind_context(db, user_id=user.id)
    memberships = db.scalars(
        select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at)
    ).all()
    workspaces = []
    for m in memberships:
        ws = db.get(Workspace, m.workspace_id)
        if ws is not None:
            workspaces.append({"id": ws.id, "slug": ws.slug, "name": ws.name, "role": m.role})
    return {
        "user": {"id": user.id, "email": user.email, "display_name": user.display_name},
        "active_workspace_id": sess.active_workspace_id,
        "workspaces": workspaces,
    }


def _issue_session(
    db: Session, user: User, settings: Settings, active_workspace_id: str | None = None
) -> tuple[DbSession, str, str]:
    bind_context(db, user_id=user.id)
    raw_token = new_token()
    raw_csrf = new_token()
    if active_workspace_id is None:
        first = db.scalar(
            select(Membership.workspace_id)
            .where(Membership.user_id == user.id)
            .order_by(Membership.created_at)
        )
        active_workspace_id = first
    sess = DbSession(
        user_id=user.id,
        token_hash=token_hash(raw_token),
        csrf_hash=token_hash(raw_csrf),
        active_workspace_id=active_workspace_id,
        expires_at=datetime.now(UTC) + timedelta(minutes=settings.session_ttl_minutes),
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return sess, raw_token, raw_csrf


def _set_cookies(response: JSONResponse, settings: Settings, raw_token: str, raw_csrf: str) -> None:
    secure = settings.app_origin.startswith("https://")
    response.set_cookie(
        SESSION_COOKIE, raw_token, httponly=True, secure=secure, samesite="lax", path="/"
    )
    response.set_cookie(
        CSRF_COOKIE, raw_csrf, httponly=False, secure=secure, samesite="lax", path="/"
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Muse API", version="0.1.0")

    @app.middleware("http")
    async def request_id_mw(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        # Only reflect well-formed ids; anything else is replaced so a
        # hostile header cannot inject into logs or response headers.
        request.state.request_id = incoming if _REQUEST_ID_RE.match(incoming) else str(uuid.uuid4())
        response = await call_next(request)
        response.headers["x-request-id"] = request.state.request_id
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content=_error_body(
                exc.code, exc.message, getattr(request.state, "request_id", ""), exc.fields
            ),
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error")
        return JSONResponse(
            status_code=500,
            content=_error_body(
                "internal_error",
                "Unexpected server error.",
                getattr(request.state, "request_id", ""),
            ),
        )

    # -- health -----------------------------------------------------------
    @app.get("/health/live")
    def live() -> dict:
        return {
            "status": "ok",
            "service": settings.app_slug,
            "integration_mode": settings.integration_mode,
        }

    @app.get("/health/ready")
    def ready() -> JSONResponse:
        checks: dict = {}
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            checks["database"] = "ok"
            inspector = inspect(engine)
            checks["schema"] = "ok" if inspector.has_table("users") else "missing"
        except Exception as exc:  # noqa: BLE001
            log.warning("readiness DB check failed: %s", exc)
            checks["database"] = "error"
        ok = checks.get("database") == "ok" and checks.get("schema") == "ok"
        return JSONResponse(
            status_code=200 if ok else 503,
            content={"status": "ready" if ok else "not_ready", "checks": checks},
        )

    # -- auth -------------------------------------------------------------
    @app.post("/api/v1/auth/login")
    def login(body: LoginIn, db: Session = Depends(get_db)) -> JSONResponse:
        email = body.email.strip().lower()
        if login_throttled(email):
            raise ApiError(429, "rate_limited", "Too many failed sign-ins. Try again later.")
        user = db.scalar(select(User).where(User.email == email))
        if user is not None and user.is_active:
            password_ok = verify_password(body.password, user.password_hash)
        else:
            burn_timing(body.password)  # equalise timing for unknown accounts
            password_ok = False
        if not password_ok:
            record_login_failure(email)
            raise ApiError(401, "invalid_credentials", "Email or password is incorrect.")
        assert user is not None  # password_ok implies an active user was verified
        clear_login_failures(email)
        sess, raw_token, raw_csrf = _issue_session(db, user, settings)
        audit.record(db, "auth.login", sess.active_workspace_id, user.id)
        db.commit()
        payload = _session_payload(db, user, sess)
        payload["csrf_token"] = raw_csrf
        response = JSONResponse(content=payload)
        _set_cookies(response, settings, raw_token, raw_csrf)
        return response

    @app.post("/api/v1/auth/magic")
    def magic(body: MagicIn, request: Request, db: Session = Depends(get_db)) -> JSONResponse:
        # Magic links are bearer secrets; throttle guessing per client IP
        # the same way password login is throttled per email.
        throttle_key = f"magic:{request.client.host if request.client else 'unknown'}"
        if login_throttled(throttle_key):
            raise ApiError(429, "rate_limited", "Too many failed sign-ins. Try again later.")
        link = db.scalar(select(MagicLink).where(MagicLink.token_hash == token_hash(body.token)))
        now = datetime.now(UTC)

        def _aw(dt: datetime) -> datetime:
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)

        if link is None or link.used_at is not None or _aw(link.expires_at) < now:
            record_login_failure(throttle_key)
            raise ApiError(401, "invalid_link", "This sign-in link is invalid or expired.")
        user = db.get(User, link.user_id)
        if user is None or not user.is_active:
            record_login_failure(throttle_key)
            raise ApiError(401, "invalid_link", "This sign-in link is invalid or expired.")
        clear_login_failures(throttle_key)
        link.used_at = now
        db.commit()
        sess, raw_token, raw_csrf = _issue_session(db, user, settings, link.workspace_id)
        payload = _session_payload(db, user, sess)
        payload["csrf_token"] = raw_csrf
        response = JSONResponse(content=payload)
        _set_cookies(response, settings, raw_token, raw_csrf)
        return response

    @app.post("/api/v1/auth/logout")
    def logout(
        request: Request, db: Session = Depends(get_db), _: None = Depends(csrf_protect)
    ) -> JSONResponse:
        sess = current_session(request, db)
        sess.revoked_at = datetime.now(UTC)
        audit.record(db, "auth.logout", sess.active_workspace_id, sess.user_id)
        db.commit()
        response = JSONResponse(content={"status": "signed_out"})
        # Revocation alone leaves dead cookies in the browser; clear both
        # so the next visit starts signed-out instead of replaying them.
        secure = settings.app_origin.startswith("https://")
        response.delete_cookie(SESSION_COOKIE, path="/", secure=secure, samesite="lax")
        response.delete_cookie(CSRF_COOKIE, path="/", secure=secure, samesite="lax")
        return response

    @app.get("/api/v1/auth/me")
    def me(request: Request, db: Session = Depends(get_db)) -> dict:
        user = current_user(request, db)
        return _session_payload(db, user, request.state.session)

    # -- workspaces ---------------------------------------------------------
    @app.get("/api/v1/workspaces")
    def list_workspaces(request: Request, db: Session = Depends(get_db)) -> dict:
        user = current_user(request, db)
        items = _session_payload(db, user, request.state.session)["workspaces"]
        return {"items": items, "active_workspace_id": request.state.session.active_workspace_id}

    @app.post("/api/v1/workspaces", status_code=201)
    def create_workspace(
        body: WorkspaceIn,
        request: Request,
        db: Session = Depends(get_db),
        _: None = Depends(csrf_protect),
    ) -> dict:
        user = current_user(request, db)
        if db.scalar(select(Workspace).where(Workspace.slug == body.slug)) is not None:
            raise ApiError(409, "conflict", "A workspace with this slug already exists.")
        ws = Workspace(slug=body.slug, name=body.name)
        db.add(ws)
        try:
            db.flush()
        except IntegrityError:
            # Slug taken between the pre-check and the insert (race).
            db.rollback()
            raise ApiError(409, "conflict", "A workspace with this slug already exists.") from None
        bind_context(db, workspace_id=ws.id, user_id=user.id)
        db.add(Membership(workspace_id=ws.id, user_id=user.id, role="owner"))
        request.state.session.active_workspace_id = ws.id
        audit.record(db, "workspace.create", ws.id, user.id, "workspace", ws.id)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise ApiError(409, "conflict", "A workspace with this slug already exists.") from None
        return {"id": ws.id, "slug": ws.slug, "name": ws.name, "role": "owner"}

    @app.post("/api/v1/workspaces/{workspace_id}/select")
    def select_workspace(
        workspace_id: str,
        request: Request,
        db: Session = Depends(get_db),
        _: None = Depends(csrf_protect),
    ) -> dict:
        user = current_user(request, db)
        bind_context(db, workspace_id=workspace_id, user_id=user.id)
        membership = db.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id, Membership.user_id == user.id
            )
        )
        if membership is None:
            raise ApiError(404, "not_found", "Record not found.")
        ws = db.get(Workspace, workspace_id)
        if ws is None:
            raise ApiError(404, "not_found", "Record not found.")
        request.state.session.active_workspace_id = workspace_id
        db.commit()
        return {"id": ws.id, "slug": ws.slug, "name": ws.name, "role": membership.role}

    # -- jobs (workspace-checked poll) --------------------------------------
    @app.get("/api/v1/jobs/{job_id}")
    def get_job(
        job_id: str,
        db: Session = Depends(get_db),
        ctx: WorkspaceCtx = Depends(require_workspace),
    ) -> dict:
        job = db.get(JobOutbox, job_id)
        if job is None or job.workspace_id != ctx.workspace_id:
            raise ApiError(404, "not_found", "Record not found.")
        return {
            "id": job.id,
            "kind": job.kind,
            "status": job.status,
            "attempts": job.attempts,
            "last_error": job.last_error if job.status == "failed" else "",
            "created_at": job.created_at.isoformat(),
            "updated_at": job.updated_at.isoformat(),
        }

    # -- system status (no secrets leave the server) ------------------------
    @app.get("/api/v1/system/status")
    def system_status(
        ctx: WorkspaceCtx = Depends(require_workspace),
    ) -> dict:
        missing = settings.missing_connected_config()
        return {
            "app_env": settings.app_env,
            "integration_mode": settings.integration_mode,
            "retrieval_mode": settings.retrieval_mode,
            "prompt_version": settings.prompt_version,
            "ai_drafts_enabled": settings.ai_drafts_enabled,
            "paid_ai_enabled": settings.paid_ai_enabled,
            "daily_model_budget_usd": str(settings.daily_model_budget_usd),
            "missing_connected_config": missing,
            "connected": not missing,
            "allow_external_writes": settings.allow_external_writes,
            "fixture_label_required": settings.integration_mode == "fixture",
        }

    # Domain routers land per phase (inbox/retrieval/drafts/review/evals).
    from app.muse.routers import register_routers

    register_routers(app)

    return app


app = create_app()
