"""Zendesk sync orchestration: page -> durable import -> checkpoint cursor.

Replaying the last page is safe because ticket import deduplicates by
(connection workspace, external ID, revision). The cursor advances only
after the page commits. External writes remain disabled in every mode.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.zendesk import (
    FixtureZendeskSource,
    LiveZendeskSource,
    ZendeskAuthError,
    check_connection,
    map_ticket,
)
from app.config import get_settings
from app.db import bind_context, get_db
from app.deps import ApiError, WorkspaceCtx, csrf_protect, require_workspace
from app.models import Connection, JobOutbox, User
from app.muse.tickets import TicketIn, import_tickets

router = APIRouter(prefix="/api/v1/connections/zendesk", tags=["zendesk"])

# Package-relative so the same path resolves in the repo and in the image
# (module-level parents[4] crashed in Docker where /app/app/muse is shallow).
FIXTURE_PATH = (
    Path(__file__).resolve().parents[1] / "adapters" / "fixtures" / "zendesk_tickets.jsonl"
)
_MAX_PAGES = 20


def get_or_create_connection(db: Session, workspace_id: str) -> Connection:
    conn = db.scalar(
        select(Connection).where(
            Connection.workspace_id == workspace_id,
            Connection.provider == "zendesk",
        )
    )
    if conn is None:
        conn = Connection(
            workspace_id=workspace_id,
            provider="zendesk",
            status="unconfigured",
            config={"cursor": None, "last_sync_at": None},
        )
        db.add(conn)
        db.flush()
    return conn


def _source_for(settings, conn: Connection):
    if settings.integration_mode == "fixture":
        return FixtureZendeskSource(FIXTURE_PATH)
    return LiveZendeskSource(settings)


def sync_workspace(db: Session, workspace_id: str, actor_id: str | None) -> dict:
    settings = get_settings()
    bind_context(db, workspace_id=workspace_id, user_id=actor_id or "")
    conn = get_or_create_connection(db, workspace_id)
    actor = db.get(User, actor_id) if actor_id else None
    ctx = WorkspaceCtx(
        workspace_id=workspace_id,
        role="owner",
        membership_id="",
        user=actor or User(id=actor_id or "sync", email="sync@local", password_hash=""),
        groups=["support"],
    )
    source = _source_for(settings, conn)
    cursor = conn.config.get("cursor") if isinstance(conn.config, dict) else None
    totals = {"pages": 0, "imported": 0, "skipped": 0, "conflicts": 0, "paused_auth": False}
    try:
        for _ in range(_MAX_PAGES):
            page = source.fetch_page(cursor)
            mapped = [m for m in (map_ticket(t) for t in page.tickets) if m is not None]
            result: dict = (
                import_tickets(db, ctx, [TicketIn(**m) for m in mapped])
                if mapped
                else {"imported": 0, "skipped": 0, "conflicts": []}
            )
            totals["pages"] += 1
            totals["imported"] += result["imported"]
            totals["skipped"] += result["skipped"]
            totals["conflicts"] += len(result["conflicts"])
            # Checkpoint only after the page durably committed above.
            conn = get_or_create_connection(db, workspace_id)
            config = dict(conn.config or {})
            config["cursor"] = page.next_cursor
            config["last_sync_at"] = datetime.now(UTC).isoformat()
            conn.config = config
            conn.status = "active"
            conn.revision += 1
            db.commit()
            cursor = page.next_cursor
            if page.done:
                break
    except ZendeskAuthError:
        conn = get_or_create_connection(db, workspace_id)
        conn.status = "paused_auth"
        db.commit()
        totals["paused_auth"] = True
    return totals


def handle_sync_job(db: Session, job: JobOutbox) -> None:
    workspace_id = job.workspace_id or ""
    if not workspace_id:
        raise RuntimeError("zendesk.sync job without workspace")
    actor_id = job.payload.get("actor_id")
    sync_workspace(db, workspace_id, str(actor_id) if actor_id else None)


def register_handlers() -> None:
    from app.jobs import worker

    worker.register("zendesk.sync", handle_sync_job)


@router.get("/status")
def status_route(
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    check = check_connection(get_settings(), ctx.workspace_id)
    conn = db.scalar(
        select(Connection).where(
            Connection.workspace_id == ctx.workspace_id,
            Connection.provider == "zendesk",
        )
    )
    config = (conn.config or {}) if conn else {}
    return {
        "provider": "zendesk",
        "mode": check.mode,
        "connected": check.ok,
        "missing": list(check.missing),
        "detail": check.detail,
        "status": conn.status if conn else "unconfigured",
        "last_sync_at": config.get("last_sync_at"),
        "cursor_set": bool(config.get("cursor")),
        "writes_enabled": False,
    }


@router.post("/sync", status_code=202)
def sync_route(
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
) -> dict:
    if ctx.role != "owner":
        raise ApiError(403, "forbidden", "Only workspace owners manage connections.")
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    conn = get_or_create_connection(db, ctx.workspace_id)
    db.commit()
    from app.jobs.worker import enqueue

    bucket = datetime.now(UTC).strftime("%Y%m%d%H%M")
    job = enqueue(
        db,
        "zendesk.sync",
        {"connection_id": conn.id, "actor_id": ctx.user.id},
        workspace_id=ctx.workspace_id,
        idempotency_key=f"zendesk-sync:{conn.id}:{bucket}",
    )
    db.commit()
    return {"job_id": job.id, "status": job.status, "connection_id": conn.id}
