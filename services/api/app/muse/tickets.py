"""Ticket snapshot import (idempotent) and the manual review inbox."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import ApiError, WorkspaceCtx, csrf_protect, require_workspace
from app.models import Ticket, TicketVersion
from app.muse import audit
from app.muse.pagination import paginate
from app.muse.redact import redact

router = APIRouter(prefix="/api/v1/tickets", tags=["tickets"])

PREVIEW_LEN = 160


def _checksum(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


class TicketIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=200)
    revision: int = Field(ge=1)
    subject: str = Field(default="", max_length=500)
    body_redacted: str = Field(min_length=1, max_length=200_000)
    locale: str = Field(default="en", max_length=20)
    group_ids: list[str] = Field(default_factory=list, max_length=20)
    topic: str = Field(default="", max_length=80)
    urgency: str = Field(default="normal", max_length=20)
    requester_ref: str = Field(default="", max_length=200)
    received_at: datetime | None = None


class ImportIn(BaseModel):
    tickets: list[TicketIn] = Field(min_length=1, max_length=500)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None

    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _payload_dict(item: TicketIn) -> dict:
    return {
        "external_id": item.external_id,
        "revision": item.revision,
        "subject": item.subject,
        "body_redacted": item.body_redacted,
        "locale": item.locale,
        "group_ids": list(item.group_ids),
        "topic": item.topic,
        "urgency": item.urgency,
        "requester_ref": item.requester_ref,
        "received_at": item.received_at.isoformat() if item.received_at else None,
    }


def import_tickets(db: Session, ctx: WorkspaceCtx, items: list[TicketIn]) -> dict:
    try:
        return _import_tickets_inner(db, ctx, items)
    except IntegrityError:
        # A concurrent import won the ticket/version insert. The batch is
        # idempotent by design, so roll back and ask the caller to retry
        # instead of surfacing a 500.
        db.rollback()
        raise ApiError(
            409, "conflict", "Ticket import raced a concurrent import; retry the batch."
        ) from None


def _import_tickets_inner(db: Session, ctx: WorkspaceCtx, items: list[TicketIn]) -> dict:
    """Deduplicate by (workspace, external ID, revision); revisions immutable."""
    imported = skipped = 0
    conflicts: list[str] = []
    for item in items:
        # Redact at rest, centrally: the body_redacted column must actually
        # be redacted no matter which caller imported it (API, Zendesk
        # sync, seeder, evals). Generation-time redaction remains as a
        # second layer. Checksums cover the redacted payload, so replays
        # of the same raw ticket still deduplicate.
        subject = redact(item.subject)
        body = redact(item.body_redacted)
        payload = _payload_dict(item)
        payload["subject"] = subject
        payload["body_redacted"] = body
        checksum = _checksum(payload)
        ticket = db.scalar(
            select(Ticket).where(
                Ticket.workspace_id == ctx.workspace_id,
                Ticket.external_id == item.external_id,
            )
        )
        if ticket is None:
            ticket = Ticket(
                workspace_id=ctx.workspace_id,
                external_id=item.external_id,
                topic=item.topic,
                urgency=item.urgency,
                locale=item.locale,
            )
            db.add(ticket)
            db.flush()
        existing = db.scalar(
            select(TicketVersion).where(
                TicketVersion.ticket_id == ticket.id,
                TicketVersion.revision == item.revision,
            )
        )
        if existing is not None:
            if existing.checksum == checksum:
                skipped += 1
            else:
                conflicts.append(item.external_id)
            continue
        version = TicketVersion(
            workspace_id=ctx.workspace_id,
            ticket_id=ticket.id,
            revision=item.revision,
            subject=subject,
            body_redacted=body,
            locale=item.locale,
            group_ids=list(item.group_ids),
            requester_ref=item.requester_ref,
            received_at=_aware(item.received_at),
            checksum=checksum,
        )
        db.add(version)
        db.flush()
        # Only a newer revision becomes current. Filling an older gap
        # (e.g. rev2 arriving after rev3) stores history without rolling
        # the ticket back or resurrecting its review status.
        if item.revision >= ticket.revision:
            ticket.current_version_id = version.id
            ticket.revision = item.revision
            ticket.topic = item.topic or ticket.topic
            ticket.urgency = item.urgency or ticket.urgency
            ticket.locale = item.locale or ticket.locale
            ticket.review_status = "new"
        imported += 1
    audit.record(
        db,
        "ticket.import",
        ctx.workspace_id,
        ctx.user.id,
        "ticket",
        "",
        {"imported": imported, "skipped": skipped, "conflicts": len(conflicts)},
    )
    db.commit()
    return {"imported": imported, "skipped": skipped, "conflicts": conflicts}


def _current_version(db: Session, ticket: Ticket) -> TicketVersion | None:
    if ticket.current_version_id:
        version = db.get(TicketVersion, ticket.current_version_id)
        if version is not None:
            return version
    return db.scalar(
        select(TicketVersion)
        .where(TicketVersion.ticket_id == ticket.id)
        .order_by(TicketVersion.revision.desc())
    )


def serialize_ticket(
    db: Session,
    ticket: Ticket,
    ctx: WorkspaceCtx,
    *,
    full_body: bool,
    version: TicketVersion | None = None,
) -> dict | None:
    if version is None:
        version = _current_version(db, ticket)
    if version is None:
        return None
    if not ctx.can_access_groups(list(version.group_ids or [])):
        return None
    body = version.body_redacted
    return {
        "id": ticket.id,
        "external_id": ticket.external_id,
        "topic": ticket.topic,
        "urgency": ticket.urgency,
        "locale": version.locale,
        "review_status": ticket.review_status,
        "revision": version.revision,
        "subject": version.subject,
        "body": body if full_body else None,
        "preview": body[:PREVIEW_LEN],
        "group_ids": list(version.group_ids or []),
        "received_at": version.received_at.isoformat() if version.received_at else None,
        "created_at": ticket.created_at.isoformat(),
        "updated_at": ticket.updated_at.isoformat(),
    }


def _get_visible_ticket(
    db: Session, ctx: WorkspaceCtx, ticket_id: str
) -> tuple[Ticket, TicketVersion]:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None or ticket.workspace_id != ctx.workspace_id:
        raise ApiError(404, "not_found", "Record not found.")
    version = _current_version(db, ticket)
    if version is None or not ctx.can_access_groups(list(version.group_ids or [])):
        raise ApiError(404, "not_found", "Record not found.")
    return ticket, version


@router.post("/import")
def import_route(
    payload: ImportIn,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
) -> dict:
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Your role cannot import tickets.")
    # Enforce ticket grants first: import only into groups the actor belongs
    # to (owners unrestricted). Others are rejected whole-request.
    if ctx.role != "owner":
        for item in payload.tickets:
            if item.group_ids and not ctx.can_access_groups(list(item.group_ids)):
                raise ApiError(403, "forbidden", "Import includes a group you cannot access.")
    return import_tickets(db, ctx, payload.tickets)


@router.get("")
def list_route(
    topic: str | None = None,
    urgency: str | None = None,
    status: str | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: int = 25,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    # Join current versions in SQL: one query for the page instead of a
    # version lookup (twice) per ticket.
    stmt = (
        select(Ticket, TicketVersion)
        .join(TicketVersion, TicketVersion.id == Ticket.current_version_id)
        .where(Ticket.workspace_id == ctx.workspace_id)
    )
    if topic:
        stmt = stmt.where(Ticket.topic == topic)
    if urgency:
        stmt = stmt.where(Ticket.urgency == urgency)
    if status:
        stmt = stmt.where(Ticket.review_status == status)
    rows = db.execute(stmt.order_by(Ticket.updated_at.desc())).all()
    items: list[dict] = []
    for ticket, version in rows:
        if (
            q
            and q.lower() not in version.subject.lower()
            and q.lower() not in version.body_redacted.lower()
        ):
            continue
        serialized = serialize_ticket(db, ticket, ctx, full_body=False, version=version)
        if serialized is None:
            continue
        items.append(serialized)
    last_sync = db.scalar(
        select(func.max(TicketVersion.imported_at)).where(
            TicketVersion.workspace_id == ctx.workspace_id
        )
    )
    page = paginate(items, limit, cursor)
    return {
        **page,
        "last_sync_at": last_sync.isoformat() if last_sync else None,
        "limit": min(max(limit, 1), 100),
    }


@router.get("/{ticket_id}")
def get_route(
    ticket_id: str,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    ticket, version = _get_visible_ticket(db, ctx, ticket_id)
    # Viewers read authorised summaries only: preview, never full text.
    payload = serialize_ticket(db, ticket, ctx, full_body=(ctx.role != "viewer"), version=version)
    assert payload is not None
    versions = db.scalars(
        select(TicketVersion)
        .where(TicketVersion.ticket_id == ticket.id)
        .order_by(TicketVersion.revision)
    ).all()
    payload["versions"] = [
        {
            "id": v.id,
            "revision": v.revision,
            "subject": v.subject,
            "checksum": v.checksum,
            "received_at": v.received_at.isoformat() if v.received_at else None,
            "imported_at": v.imported_at.isoformat(),
            "is_current": v.id == version.id,
        }
        for v in versions
    ]
    return payload
