"""Request dependencies: errors, session auth, workspace membership, CSRF.

Inaccessible records return 404 so a guessed ID in another workspace cannot
be distinguished from a missing one (docs/Architecture.md HTTP contract).
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import bind_context, get_db, workspace_context
from app.models import Membership, User
from app.models import Session as DbSession
from app.security import token_hash

SESSION_COOKIE = "muse_session"
CSRF_COOKIE = "muse_csrf"


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        fields: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def current_session(request: Request, db: Session = Depends(get_db)) -> DbSession:
    token = request.cookies.get(SESSION_COOKIE, "")
    if not token:
        raise ApiError(401, "unauthenticated", "Sign-in required.")
    row = db.scalar(select(DbSession).where(DbSession.token_hash == token_hash(token)))
    now = datetime.now(UTC)
    if row is None or row.revoked_at is not None or _aware(row.expires_at) < now:
        raise ApiError(401, "unauthenticated", "Sign-in required.")
    # Throttle the last_seen write: committing on every request turned
    # each authenticated GET into a database write (and a commit boundary
    # inside the caller's transaction). Once a minute is plenty for an
    # idle-expiry signal that nothing currently consumes.
    if now - _aware(row.last_seen_at) >= timedelta(seconds=60):
        row.last_seen_at = now
        db.commit()
    return row


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    sess = current_session(request, db)
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active:
        raise ApiError(401, "unauthenticated", "Sign-in required.")
    request.state.session = sess
    request.state.user = user
    return user


class WorkspaceCtx:
    def __init__(
        self,
        workspace_id: str,
        role: str,
        membership_id: str,
        user: User,
        groups: list[str] | None = None,
    ) -> None:
        self.workspace_id = workspace_id
        self.role = role
        self.membership_id = membership_id
        self.user = user
        self.groups: list[str] = groups or []

    def can_access_groups(self, record_groups: list[str] | None) -> bool:
        """Owners bypass; others need an intersection (fail closed)."""
        if self.role == "owner":
            return True
        if not record_groups:
            return True  # ungrouped record: visible to workspace members
        return bool(set(self.groups) & set(record_groups))


def require_workspace(request: Request, db: Session = Depends(get_db)) -> WorkspaceCtx:
    user = current_user(request, db)
    sess: DbSession = request.state.session
    target = request.headers.get("x-workspace-id") or sess.active_workspace_id
    if not target:
        raise ApiError(400, "workspace_required", "Select a workspace first.")
    # Bind RLS context before the membership query so tenant tables are
    # visible only inside the target workspace (missing context sees nothing).
    bind_context(db, workspace_id=target, user_id=user.id)
    membership = db.scalar(
        select(Membership).where(Membership.workspace_id == target, Membership.user_id == user.id)
    )
    if membership is None:
        raise ApiError(404, "not_found", "Record not found.")
    workspace_context.set(target)
    return WorkspaceCtx(target, membership.role, membership.id, user, membership.groups or [])


def require_role(*roles: str):
    def _check(ctx: WorkspaceCtx = Depends(require_workspace)) -> WorkspaceCtx:
        if ctx.role not in roles:
            raise ApiError(403, "forbidden", "Your role cannot perform this action.")
        return ctx

    return _check


def csrf_protect(request: Request, db: Session = Depends(get_db)) -> None:
    """Browser mutations: Origin allowlist + double-submit CSRF token."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin", "")
    settings = get_settings()
    if origin and origin.rstrip("/") != settings.app_origin.rstrip("/"):
        raise ApiError(403, "origin_rejected", "Request origin is not allowed.")
    # Fail closed: cookie-authenticated mutations always need the
    # double-submit token, even when Origin is absent (stripped by a
    # proxy or a non-browser client replaying a stolen cookie). Browsers
    # always send Origin on POST, so legitimate web calls are unaffected.
    sess = current_session(request, db)
    header_token = request.headers.get("x-csrf-token", "")
    cookie_token = request.cookies.get(CSRF_COOKIE, "")
    if (
        not header_token
        or not secrets.compare_digest(header_token, cookie_token)
        or not secrets.compare_digest(token_hash(header_token), sess.csrf_hash)
    ):
        raise ApiError(403, "csrf_failed", "Missing or invalid CSRF token.")
