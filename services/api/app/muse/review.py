"""Human decisions, stale blocking and manual copy (Phase 4).

Approval is distinct from sending: Muse has no send path at all. Copy
revalidates membership, ticket groups, ticket revision and every cited
policy version at copy time, so a browser that cached an approved draft
cannot copy it after the policy retires.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import bind_context, get_db
from app.deps import ApiError, WorkspaceCtx, csrf_protect, require_workspace
from app.models import Decision, Draft, Ticket
from app.muse import audit
from app.muse.drafts import effective_text, is_stale, serialize_draft
from app.muse.pagination import paginate
from app.muse.tickets import _current_version, _get_visible_ticket

router = APIRouter(prefix="/api/v1", tags=["review"])


class DecisionIn(BaseModel):
    action: str = Field(pattern="^(edit|approve|reject|escalate)$")
    text: str | None = Field(default=None, max_length=20_000)
    reason_code: str | None = Field(default=None, max_length=60)
    note: str = Field(default="", max_length=2000)


def _get_draft(db: Session, ctx: WorkspaceCtx, draft_id: str) -> Draft:
    draft = db.get(Draft, draft_id)
    if draft is None or draft.workspace_id != ctx.workspace_id:
        raise ApiError(404, "not_found", "Record not found.")
    # Group grants apply here too, not only at copy time: an operator
    # outside the ticket's support group must not read or decide the draft.
    _get_visible_ticket(db, ctx, draft.ticket_id)
    return draft


def _check_if_match(if_match: str | None, revision: int) -> None:
    if if_match is None:
        raise ApiError(428, "if_match_required", "If-Match header is required.")
    if if_match.strip('"') != str(revision):
        raise ApiError(412, "stale_revision", "Draft changed since you loaded it.")


def record_decision(
    db: Session,
    ctx: WorkspaceCtx,
    draft_id: str,
    payload: DecisionIn,
    if_match: str | None,
) -> Draft:
    draft = _get_draft(db, ctx, draft_id)
    _check_if_match(if_match, draft.revision)
    if draft.status == "generating":
        raise ApiError(409, "invalid_state", "Draft is still generating.")
    if draft.status in {"rejected", "escalated"}:
        raise ApiError(409, "invalid_state", f"Draft is already {draft.status}.")
    stale = is_stale(db, draft)
    if stale and payload.action in {"edit", "approve"}:
        raise ApiError(412, "stale_draft", "Ticket or policy changed; regenerate before acting.")
    if payload.action == "escalate" and not (payload.reason_code or "").strip():
        raise ApiError(422, "reason_required", "Escalation requires a reason_code.")

    before_text = effective_text(draft)
    before_revision = draft.revision
    ticket = db.get(Ticket, draft.ticket_id)

    if payload.action == "edit":
        if not (payload.text or "").strip():
            raise ApiError(422, "text_required", "Edit requires text.")
        draft.current_text = (payload.text or "").strip()
        draft.revision += 1
        draft.status = "awaiting_review"
        draft.approved_revision = None
        if ticket is not None:
            ticket.review_status = "awaiting_review"
    elif payload.action == "approve":
        if not before_text:
            raise ApiError(422, "invalid_state", "No text to approve.")
        draft.status = "approved"
        draft.approved_revision = draft.revision
        if ticket is not None:
            ticket.review_status = "approved"
    elif payload.action == "reject":
        draft.status = "rejected"
        draft.approved_revision = None
        if ticket is not None:
            ticket.review_status = "rejected"
    else:  # escalate
        draft.status = "escalated"
        draft.decision = "escalate"
        draft.reason_code = (payload.reason_code or "").strip()
        draft.reason_text = payload.note or "Escalated by reviewer."
        draft.approved_revision = None
        if ticket is not None:
            ticket.review_status = "escalated"

    db.add(
        Decision(
            workspace_id=ctx.workspace_id,
            draft_id=draft.id,
            ticket_id=draft.ticket_id,
            actor_id=ctx.user.id,
            action=payload.action,
            revision_before=before_revision,
            revision_after=draft.revision,
            text_before=before_text,
            text_after=effective_text(draft),
            reason_code=(payload.reason_code or "").strip(),
            note=payload.note,
        )
    )
    audit.record(
        db,
        "draft.decision",
        ctx.workspace_id,
        ctx.user.id,
        "draft",
        draft.id,
        {"action": payload.action},
    )
    db.commit()
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    db.refresh(draft)
    return draft


@router.post("/drafts/{draft_id}/decisions")
def decision_route(
    draft_id: str,
    payload: DecisionIn,
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
) -> dict:
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Viewers cannot decide drafts.")
    draft = record_decision(db, ctx, draft_id, payload, if_match)
    return serialize_draft(db, draft)


@router.get("/drafts/{draft_id}/copy")
def copy_route(
    draft_id: str,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> JSONResponse:
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Viewers cannot copy drafts for use.")
    draft = _get_draft(db, ctx, draft_id)
    # Fresh access check: ticket must still be visible to this actor.
    _get_visible_ticket(db, ctx, draft.ticket_id)
    if draft.status != "approved" or draft.approved_revision != draft.revision:
        raise ApiError(409, "not_approved", "Only the currently approved revision can be copied.")
    if is_stale(db, draft):
        raise ApiError(412, "stale_draft", "Ticket or policy changed since approval; regenerate.")
    text = effective_text(draft) or ""
    audit.record(
        db,
        "draft.copy",
        ctx.workspace_id,
        ctx.user.id,
        "draft",
        draft.id,
        {"revision": draft.revision},
    )
    db.commit()
    return JSONResponse(
        content={
            "draft_id": draft.id,
            "revision": draft.revision,
            "text": text,
            "copied_at": datetime.now(UTC).isoformat(),
            "instruction": "Paste manually into your helpdesk. Muse never sends customer replies.",
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get("/review")
def review_queue_route(
    status: str | None = None,
    cursor: str | None = None,
    limit: int = 25,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    drafts = db.scalars(
        select(Draft)
        .where(Draft.workspace_id == ctx.workspace_id)
        .order_by(Draft.updated_at.desc())
    ).all()
    items = []
    for draft in drafts:
        ticket = db.get(Ticket, draft.ticket_id)
        if ticket is None:
            continue
        version = _current_version(db, ticket)
        if version is None or not ctx.can_access_groups(list(version.group_ids or [])):
            continue
        stale = is_stale(db, draft) if draft.status not in {"generating", "escalated"} else False
        effective_status = "stale" if stale else draft.status
        if status and effective_status != status:
            continue
        payload = serialize_draft(db, draft)
        payload["effective_status"] = effective_status
        payload["ticket_subject"] = version.subject
        payload["ticket_external_id"] = ticket.external_id
        items.append(payload)
    page = paginate(items, limit, cursor)
    return {**page, "limit": min(max(limit, 1), 100)}
