"""Draft generation + validation (Phase 3).

Flow: visible ticket -> redact -> freeze retrieval -> blocked-topic and
evidence checks -> budget reservation (paid path) -> tool-free model ->
structured-output validation (unknown citations and unsupported claims
escalate) -> reviewable draft. Provider failure always becomes an
escalated, reviewable draft; nothing is ever sent.
"""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.llm import (
    STOPWORDS,
    FixtureLLM,
    GenerationRequest,
    OpenAILLM,
    ProviderError,
    StructuredDraft,
    estimate_cost,
    estimate_tokens,
)
from app.config import Settings, get_settings
from app.db import bind_context, get_db
from app.deps import ApiError, WorkspaceCtx, csrf_protect, require_workspace
from app.models import Draft, JobOutbox, Ticket, UsageRecord
from app.muse import audit
from app.muse.policy import classify_blocked
from app.muse.redact import redact
from app.muse.retrieval import run_retrieval, serialize_run
from app.muse.tickets import _get_visible_ticket

router = APIRouter(prefix="/api/v1", tags=["drafts"])
_TOKEN_RE = re.compile(r"[a-z0-9]+")


class DraftIn(BaseModel):
    mode: str | None = Field(default=None, pattern="^(lexical|hybrid|vector)$")
    top_k: int | None = Field(default=None, ge=1, le=20)


def _content_tokens(text: str) -> set[str]:
    from app.muse.retrieval import _stem

    return {_stem(t) for t in _TOKEN_RE.findall(text.lower()) if len(t) > 2 and t not in STOPWORDS}


def validate_output(
    output: StructuredDraft, evidence_by_anchor: dict[str, str]
) -> tuple[str, str] | None:
    """Return (reason_code, message) when the output must escalate, else None.

    Citation membership alone does not prove support: claim wording must
    overlap the cited passages (a human still audits semantic correctness).
    """
    if output.decision == "escalate":
        if output.reason is None or not output.reason.message.strip():
            return ("invalid_output", "Escalation without a reason.")
        if output.reply and output.reply.strip():
            return ("invalid_output", "Escalations must not carry a customer reply.")
        return None
    if output.decision != "draft":
        return ("invalid_output", "Unknown decision value.")
    if not output.reply or not output.reply.strip():
        return ("invalid_output", "Draft without reply text.")
    if not output.claims:
        return ("invalid_output", "Draft without claims.")
    for claim in output.claims:
        if not claim.chunk_ids:
            return ("invalid_citation", "Claim cites no passage.")
        unknown = [cid for cid in claim.chunk_ids if cid not in evidence_by_anchor]
        if unknown:
            return ("invalid_citation", f"Unknown citation: {unknown[0]}")
        cited_text = " ".join(evidence_by_anchor[cid] for cid in claim.chunk_ids)
        claim_tokens = _content_tokens(claim.text)
        if not claim_tokens:
            # A claim with no content tokens (e.g. "OK.") previously
            # skipped the overlap check entirely and passed unsupported.
            return ("unsupported_claim", "Claim has no verifiable content to support.")
        overlap = len(claim_tokens & _content_tokens(cited_text)) / len(claim_tokens)
        if overlap < 0.3:
            return ("unsupported_claim", "Claim wording is not supported by cited passages.")
    return None


def _daily_spend(db: Session, workspace_id: str) -> Decimal:
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    total = db.scalar(
        select(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).where(
            UsageRecord.workspace_id == workspace_id,
            UsageRecord.status.in_(["reserved", "settled"]),
            UsageRecord.created_at >= start,
        )
    )
    return Decimal(str(total or 0))


def _escalate(db: Session, draft: Draft, code: str, message: str, error_class: str = "") -> Draft:
    draft.status = "escalated"
    draft.decision = "escalate"
    draft.reply_text = None
    draft.claims = []
    draft.reason_code = code
    draft.reason_text = message
    draft.error_class = error_class
    ticket = db.get(Ticket, draft.ticket_id)
    if ticket is not None:
        ticket.review_status = "escalated"
    return draft


def generate_for_draft(db: Session, draft: Draft, settings: Settings | None = None) -> Draft:
    settings = settings or get_settings()
    bind_context(db, workspace_id=draft.workspace_id, user_id=draft.created_by or "")
    ticket = db.get(Ticket, draft.ticket_id)
    version = None
    from app.models import TicketVersion

    if draft.ticket_version_id:
        version = db.get(TicketVersion, draft.ticket_version_id)
    if ticket is None or version is None or ticket.current_version_id != version.id:
        _escalate(db, draft, "stale_ticket_revision", "Ticket changed before generation finished.")
        db.commit()
        return draft

    subject = redact(version.subject)
    body = redact(version.body_redacted)
    blocked = classify_blocked(f"{subject} {body}")
    if blocked is not None:
        _escalate(db, draft, blocked.code, blocked.label)
        db.commit()
        return draft

    serialized = serialize_run(db, _load_run(db, draft)) if draft.retrieval_run_id else None
    evidence = (
        [
            {"anchor": e["anchor"], "text": e["text"], "source_id": e["source_id"]}
            for e in serialized["evidence"]
        ]
        if serialized
        else []
    )
    evidence_by_anchor = {e["anchor"]: e["text"] for e in evidence}
    draft.evidence_snapshot = evidence
    draft.policy_revision_set = sorted(
        {e["source_id"] for e in serialized["evidence"]} if serialized else []
    )
    if not evidence:
        _escalate(db, draft, "missing_policy", "No eligible policy evidence found.")
        db.commit()
        return draft
    if serialized and serialized["conflicting"]:
        _escalate(db, draft, "conflicting_policy", "Top policies appear to conflict.")
        db.commit()
        return draft
    # Relevance gate: a single coincidental word (a weekday, "take") must not
    # turn unrelated evidence into a draftable answer.
    ticket_tokens = _content_tokens(f"{subject} {body}")
    top_tokens = _content_tokens(evidence[0]["text"])
    if len(ticket_tokens & top_tokens) < 2:
        _escalate(db, draft, "missing_policy", "No sufficiently relevant policy evidence.")
        db.commit()
        return draft

    request = GenerationRequest(
        ticket_subject=subject,
        ticket_body=body,
        evidence=evidence,
        conflicting=False,
    )
    usage: UsageRecord | None = None
    adapter: FixtureLLM | OpenAILLM | None = None
    if settings.paid_ai_enabled:
        est_in = estimate_tokens(request.prompt_text())
        est_out = settings.max_output_tokens
        est_cost = estimate_cost(settings, settings.openai_model, est_in, est_out)
        usage = UsageRecord(
            workspace_id=draft.workspace_id,
            draft_id=draft.id,
            provider="openai",
            model_id=settings.openai_model,
            kind="draft",
            input_tokens=est_in,
            output_tokens=est_out,
            cost_usd=float(est_cost) if est_cost is not None else 0.0,
            status="reserved",
        )
        db.add(usage)
        if est_cost is None:
            usage.status = "blocked_budget"
            _escalate(db, draft, "budget_exhausted", "No approved price for the configured model.")
            db.commit()
            return draft
        if _daily_spend(db, draft.workspace_id) + est_cost > settings.daily_model_budget_usd:
            usage.status = "blocked_budget"
            _escalate(db, draft, "budget_exhausted", "Daily model budget would be exceeded.")
            db.commit()
            return draft
        db.flush()
        adapter = OpenAILLM(settings)
    elif settings.integration_mode == "fixture":
        adapter = FixtureLLM()
    else:
        _escalate(
            db,
            draft,
            "provider_unavailable",
            "Paid generation is not configured (model, budget or price table missing).",
        )
        db.commit()
        return draft

    started = time.perf_counter()
    try:
        result = adapter.generate(request)
    except ProviderError as exc:
        if usage is not None:
            usage.status = "failed"
        _escalate(db, draft, exc.error_class, str(exc), error_class=exc.error_class)
        db.commit()
        return draft
    except Exception as exc:  # noqa: BLE001 - any provider failure escalates reviewably
        if usage is not None:
            usage.status = "failed"
        is_timeout = "timeout" in type(exc).__name__.lower() or "timeout" in str(exc).lower()
        code = "provider_timeout" if is_timeout else "provider_unavailable"
        _escalate(db, draft, code, f"Generation failed ({type(exc).__name__}).", error_class=code)
        db.commit()
        return draft
    latency_ms = max(1, int((time.perf_counter() - started) * 1000))

    if usage is not None:
        usage.status = "settled"
        usage.input_tokens = result.input_tokens
        usage.output_tokens = result.output_tokens
        usage.cost_usd = result.cost_usd
        usage.latency_ms = latency_ms
    else:
        db.add(
            UsageRecord(
                workspace_id=draft.workspace_id,
                draft_id=draft.id,
                provider=result.provider,
                model_id=result.model_id,
                kind="draft",
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_usd=result.cost_usd,
                latency_ms=latency_ms,
                status="settled",
            )
        )

    output = result.output
    draft.provider = result.provider
    draft.model_id = result.model_id
    draft.fixture_label = result.fixture_label
    draft.input_tokens = result.input_tokens
    draft.output_tokens = result.output_tokens
    draft.cost_usd = result.cost_usd
    draft.latency_ms = latency_ms

    problem = validate_output(output, evidence_by_anchor)
    if problem is not None:
        code, message = problem
        _escalate(db, draft, code, message, error_class=code)
        db.commit()
        return draft
    if output.decision == "escalate":
        assert output.reason is not None
        _escalate(db, draft, output.reason.code, output.reason.message)
        db.commit()
        return draft

    draft.status = "awaiting_review"
    draft.decision = "draft"
    draft.topic = output.topic
    draft.reply_text = output.reply
    draft.claims = [c.model_dump() for c in output.claims]
    draft.reason_code = ""
    draft.reason_text = ""
    ticket.review_status = "awaiting_review"
    audit.record(
        db,
        "draft.generate",
        draft.workspace_id,
        draft.created_by,
        "draft",
        draft.id,
        {"decision": "draft"},
    )
    db.commit()
    bind_context(db, workspace_id=draft.workspace_id, user_id=draft.created_by)
    db.refresh(draft)
    return draft


def _load_run(db: Session, draft: Draft):
    from app.models import RetrievalRun

    run = db.get(RetrievalRun, draft.retrieval_run_id or "")
    if run is None:
        raise RuntimeError("retrieval run missing for draft")
    return run


def handle_generate_job(db: Session, job: JobOutbox) -> None:
    if job.workspace_id:
        bind_context(db, workspace_id=job.workspace_id)
    draft_id = str(job.payload.get("draft_id", ""))
    draft = db.get(Draft, draft_id)
    if draft is None:
        raise RuntimeError(f"draft {draft_id!r} not found")
    if draft.status != "generating":
        return  # at-least-once redelivery after completion is a no-op
    generate_for_draft(db, draft)


def register_handlers() -> None:
    from app.jobs import worker

    worker.register("draft.generate", handle_generate_job)


def is_stale(db: Session, draft: Draft) -> bool:
    """Ticket moved on, or a cited policy version is no longer current."""
    ticket = db.get(Ticket, draft.ticket_id)
    if ticket is None or ticket.current_version_id != draft.ticket_version_id:
        return True
    from app.models import Article, ArticleVersion

    for item in draft.evidence_snapshot or []:
        anchor = item.get("anchor", "")
        version_id = None
        # Anchors embed source + version; resolve via evidence chunk lookup.
        from app.models import Chunk

        chunk = db.scalar(
            select(Chunk).where(Chunk.anchor == anchor, Chunk.workspace_id == draft.workspace_id)
        )
        if chunk is None:
            return True
        version_id = chunk.article_version_id
        version = db.get(ArticleVersion, version_id)
        article = db.get(Article, chunk.article_id)
        if version is None or version.status != "published":
            return True
        if article is None or article.current_version_id != version_id:
            return True
        now = datetime.now(UTC)
        valid_to = version.valid_to
        if valid_to is not None:
            valid_to = valid_to if valid_to.tzinfo else valid_to.replace(tzinfo=UTC)
            if now >= valid_to:
                return True
    return False


def effective_text(draft: Draft) -> str | None:
    return draft.current_text if draft.current_text is not None else draft.reply_text


def serialize_draft(db: Session, draft: Draft) -> dict:
    from app.models import Decision

    stale = is_stale(db, draft) if draft.status not in {"generating", "escalated"} else False
    decisions = db.scalars(
        select(Decision)
        .where(Decision.draft_id == draft.id)
        .order_by(Decision.created_at.desc())
        .limit(20)
    ).all()
    return {
        "id": draft.id,
        "ticket_id": draft.ticket_id,
        "ticket_version_id": draft.ticket_version_id,
        "retrieval_run_id": draft.retrieval_run_id,
        "status": draft.status,
        "decision": draft.decision,
        "topic": draft.topic,
        "reply": draft.reply_text,
        "text": effective_text(draft),
        "approved_revision": draft.approved_revision,
        "can_copy": (
            draft.status == "approved" and draft.approved_revision == draft.revision and not stale
        ),
        "claims": list(draft.claims or []),
        "reason_code": draft.reason_code,
        "reason": draft.reason_text,
        "stale": stale,
        "decisions": [
            {
                "id": d.id,
                "action": d.action,
                "actor_id": d.actor_id,
                "revision_before": d.revision_before,
                "revision_after": d.revision_after,
                "reason_code": d.reason_code,
                "note": d.note,
                "created_at": d.created_at.isoformat(),
            }
            for d in decisions
        ],
        "evidence": list(draft.evidence_snapshot or []),
        "prompt_version": draft.prompt_version,
        "model": draft.model_id,
        "provider": draft.provider,
        "fixture_label": draft.fixture_label,
        "input_tokens": draft.input_tokens,
        "output_tokens": draft.output_tokens,
        "cost_usd": draft.cost_usd,
        "latency_ms": draft.latency_ms,
        "error_class": draft.error_class,
        "revision": draft.revision,
        "created_at": draft.created_at.isoformat(),
        "updated_at": draft.updated_at.isoformat(),
    }


def create_draft_request(
    db: Session,
    ctx: WorkspaceCtx,
    ticket_id: str,
    idempotency_key: str,
    mode: str | None,
    top_k: int | None,
) -> tuple[Draft, JobOutbox | None, bool]:
    settings = get_settings()
    ticket, version = _get_visible_ticket(db, ctx, ticket_id)
    generation_key = f"{ctx.workspace_id}:{idempotency_key}"
    existing = db.scalar(select(Draft).where(Draft.generation_key == generation_key))
    if existing is not None:
        if existing.ticket_version_id != version.id:
            raise ApiError(
                409, "conflict", "Idempotency-Key was already used for a different ticket revision."
            )
        return existing, None, False
    resolved_mode = mode or settings.retrieval_mode or "lexical"
    resolved_top_k = max(1, min(top_k or settings.retrieval_top_k or 5, 20))
    run = run_retrieval(db, ctx, ticket, version, resolved_mode, resolved_top_k)
    draft = Draft(
        workspace_id=ctx.workspace_id,
        ticket_id=ticket.id,
        ticket_version_id=version.id,
        retrieval_run_id=run.id,
        generation_key=generation_key,
        status="generating",
        prompt_version=settings.prompt_version,
        model_id=settings.openai_model if settings.paid_ai_enabled else "fixture-draft-v1",
        provider="openai" if settings.paid_ai_enabled else "fixture",
        fixture_label=not settings.paid_ai_enabled,
        created_by=ctx.user.id,
    )
    db.add(draft)
    try:
        db.flush()
    except IntegrityError:
        # Lost a same-key race: the winning request's draft is the replay.
        db.rollback()
        bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
        existing = db.scalar(select(Draft).where(Draft.generation_key == generation_key))
        if existing is not None and existing.ticket_version_id == version.id:
            return existing, None, False
        raise ApiError(
            409, "conflict", "Idempotency-Key was already used for a different ticket revision."
        ) from None
    ticket.review_status = "generating"
    from app.jobs.worker import enqueue

    job = enqueue(
        db,
        "draft.generate",
        {"draft_id": draft.id},
        workspace_id=ctx.workspace_id,
        idempotency_key=f"draft:{draft.id}",
    )
    audit.record(db, "draft.request", ctx.workspace_id, ctx.user.id, "draft", draft.id)
    db.commit()
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    db.refresh(draft)
    return draft, job, True


@router.post("/tickets/{ticket_id}/drafts", status_code=202)
def create_route(
    ticket_id: str,
    payload: DraftIn | None = None,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
):
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Viewers cannot generate drafts.")
    if not idempotency_key:
        raise ApiError(400, "idempotency_key_required", "Idempotency-Key header is required.")
    mode = payload.mode if payload else None
    top_k = payload.top_k if payload else None
    draft, job, created = create_draft_request(db, ctx, ticket_id, idempotency_key, mode, top_k)
    if not created:
        from fastapi.responses import JSONResponse

        return JSONResponse(
            status_code=200, content={**serialize_draft(db, draft), "replayed": True}
        )
    return {
        "draft_id": draft.id,
        "job_id": job.id if job else None,
        "ticket_id": draft.ticket_id,
        "status": draft.status,
        "retrieval_run_id": draft.retrieval_run_id,
    }


@router.get("/drafts/{draft_id}")
def get_route(
    draft_id: str,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    draft = db.get(Draft, draft_id)
    if draft is None or draft.workspace_id != ctx.workspace_id:
        raise ApiError(404, "not_found", "Record not found.")
    # Same group boundary as ticket reads: workspace membership alone does
    # not expose another support group's drafts or evidence.
    _get_visible_ticket(db, ctx, draft.ticket_id)
    return serialize_draft(db, draft)
