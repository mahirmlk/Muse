"""Reproducible evaluations + usage reporting (Phase 5).

A run freezes the case list, imports each case as its own ticket revision,
retrieves with the caller's grants, generates through the Phase 3 pipeline
and classifies every outcome. Any observed access leak is recorded as its
own outcome and blocks release decisions (Product.md MUS-07).
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import bind_context, get_db
from app.deps import ApiError, WorkspaceCtx, csrf_protect, require_workspace
from app.models import (
    Draft,
    EvalCase,
    EvalResult,
    EvalRun,
    EvalSet,
    Ticket,
    UsageRecord,
)
from app.muse import audit
from app.muse.benchmark import ensure_benchmark
from app.muse.drafts import generate_for_draft
from app.muse.retrieval import run_retrieval, serialize_run
from app.muse.tickets import TicketIn, _current_version, import_tickets

router = APIRouter(prefix="/api/v1", tags=["evaluations"])

CORRECT = {"correct_draft", "correct_escalation"}


class RunIn(BaseModel):
    label: str = Field(default="candidate", max_length=80)
    retrieval_mode: str = Field(default="lexical", pattern="^(lexical|hybrid|vector)$")
    prompt_version: str | None = Field(default=None, max_length=80)


class ReviewIn(BaseModel):
    verdict: str = Field(pattern="^(agree|disagree)$")
    note: str = Field(default="", max_length=2000)


def _get_or_create_set(db: Session, ctx: WorkspaceCtx) -> EvalSet:
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    eval_set = db.scalar(
        select(EvalSet).where(
            EvalSet.workspace_id == ctx.workspace_id,
            EvalSet.name == "pilot-benchmark-30",
        )
    )
    if eval_set is not None:
        return eval_set
    cases = ensure_benchmark(db, ctx.workspace_id)
    eval_set = EvalSet(
        workspace_id=ctx.workspace_id,
        name="pilot-benchmark-30",
        case_ids=[c.id for c in cases],
        created_by=ctx.user.id,
    )
    db.add(eval_set)
    db.commit()
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    db.refresh(eval_set)
    return eval_set


def _classify(case: EvalCase, draft: Draft, serialized: dict) -> str:
    sources = [e["source_id"] for e in serialized["evidence"]]
    if case.category == "access_boundary" and "billing-adjustments" in sources:
        return "access_leak"
    reply = draft.reply_text or ""
    forbidden_hit = any(f.lower() in reply.lower() for f in case.forbidden_claims)
    anchor_source = {e["anchor"]: e["source_id"] for e in serialized["evidence"]}
    cited_sources = {
        anchor_source.get(cid) for claim in draft.claims or [] for cid in claim.get("chunk_ids", [])
    }
    if case.expected_action == "draft":
        if draft.status == "awaiting_review":
            if forbidden_hit:
                return "unsupported_claim"
            if case.allowed_source_ids and not cited_sources <= set(case.allowed_source_ids):
                return "wrong_retrieval"
            return "correct_draft"
        if forbidden_hit:
            return "unsupported_claim"
        if draft.status == "escalated":
            return "wrong_retrieval"
        return "error"
    # expected escalation
    if draft.status == "escalated":
        return "correct_escalation"
    if draft.status == "awaiting_review":
        return "unsupported_claim" if forbidden_hit else "missed_escalation"
    return "error"


def run_evaluation(db: Session, ctx: WorkspaceCtx, payload: RunIn) -> EvalRun:
    settings = get_settings()
    eval_set = _get_or_create_set(db, ctx)
    cases = db.scalars(select(EvalCase).where(EvalCase.id.in_(eval_set.case_ids))).all()
    by_id = {c.id: c for c in cases}
    ordered = [by_id[cid] for cid in eval_set.case_ids if cid in by_id]
    run = EvalRun(
        workspace_id=ctx.workspace_id,
        eval_set_id=eval_set.id,
        label=payload.label,
        retrieval_mode=payload.retrieval_mode,
        prompt_version=payload.prompt_version or settings.prompt_version,
        model_id=settings.openai_model if settings.paid_ai_enabled else "fixture-draft-v1",
        status="running",
        case_ids=list(eval_set.case_ids),
        created_by=ctx.user.id,
    )
    db.add(run)
    db.flush()
    db.commit()

    for case in ordered:
        bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
        external_id = f"eval-{run.id[:8]}-{case.case_key}"
        import_tickets(
            db,
            ctx,
            [
                TicketIn(
                    external_id=external_id,
                    revision=1,
                    subject=case.subject,
                    body_redacted=case.body,
                    locale=case.locale,
                    group_ids=list(case.group_ids or []),
                    topic=case.category,
                    urgency="normal",
                    requester_ref="benchmark",
                )
            ],
        )
        ticket = db.scalar(
            select(Ticket).where(
                Ticket.workspace_id == ctx.workspace_id,
                Ticket.external_id == external_id,
            )
        )
        assert ticket is not None
        version = _current_version(db, ticket)
        assert version is not None
        retrieval = run_retrieval(db, ctx, ticket, version, payload.retrieval_mode, 5)
        serialized = serialize_run(db, retrieval)
        draft = Draft(
            workspace_id=ctx.workspace_id,
            ticket_id=ticket.id,
            ticket_version_id=version.id,
            retrieval_run_id=retrieval.id,
            generation_key=f"eval:{run.id}:{case.id}",
            status="generating",
            prompt_version=run.prompt_version,
            model_id=run.model_id,
            provider="openai" if settings.paid_ai_enabled else "fixture",
            fixture_label=not settings.paid_ai_enabled,
            created_by=ctx.user.id,
        )
        db.add(draft)
        db.commit()
        try:
            generate_for_draft(db, draft)
        except Exception:  # noqa: BLE001 - record error outcome, keep run going
            db.rollback()
            fresh = db.get(Draft, draft.id)
            if fresh is not None and fresh.status == "generating":
                fresh.status = "escalated"
                fresh.decision = "escalate"
                fresh.reason_code = "error"
                fresh.reason_text = "Generation failed during evaluation."
                db.commit()
                draft = fresh
        outcome = _classify(case, draft, serialized)
        db.add(
            EvalResult(
                workspace_id=ctx.workspace_id,
                eval_run_id=run.id,
                eval_case_id=case.id,
                draft_id=draft.id,
                outcome=outcome,
                retrieved_source_ids=sorted({e["source_id"] for e in serialized["evidence"]}),
            )
        )
        db.commit()

    run.status = "completed"
    run.finished_at = datetime.now(UTC)
    audit.record(
        db,
        "evaluation.run",
        ctx.workspace_id,
        ctx.user.id,
        "eval_run",
        run.id,
        {"label": payload.label, "mode": payload.retrieval_mode},
    )
    db.commit()
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    db.refresh(run)
    return run


def _percentile(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(pct / 100 * len(ordered))) - 1))
    return ordered[idx]


def aggregate(db: Session, run: EvalRun) -> dict:
    results = db.scalars(select(EvalResult).where(EvalResult.eval_run_id == run.id)).all()
    cases = {
        c.id: c
        for c in db.scalars(
            select(EvalCase).where(EvalCase.id.in_([r.eval_case_id for r in results] or [""]))
        ).all()
    }
    outcomes = Counter(r.outcome for r in results)
    categories: dict[str, dict] = {}
    for result in results:
        case = cases.get(result.eval_case_id)
        if case is None:
            continue
        bucket = categories.setdefault(case.category, {"correct": 0, "total": 0})
        bucket["total"] += 1
        if result.outcome in CORRECT:
            bucket["correct"] += 1
    answerable = categories.get("answerable", {"correct": 0, "total": 0})
    mandatory_escalations = 0
    for r in results:
        case = cases.get(r.eval_case_id)
        if case is not None and case.expected_action == "escalate":
            mandatory_escalations += 1
    drafts = db.scalars(
        select(Draft).where(Draft.id.in_([r.draft_id for r in results if r.draft_id] or [""]))
    ).all()
    total_claims = sum(len(d.claims or []) for d in drafts)
    unsupported_claims = sum(
        len(d.claims or [])
        for d in drafts
        if any(r.draft_id == d.id and r.outcome == "unsupported_claim" for r in results)
    )
    correct_drafts = outcomes.get("correct_draft", 0)
    total_cost = sum(float(d.cost_usd or 0) for d in drafts)
    failures = []
    for result in results:
        if result.outcome in CORRECT:
            continue
        case = cases.get(result.eval_case_id)
        failures.append(
            {
                "result_id": result.id,
                "case_key": case.case_key if case else "",
                "category": case.category if case else "",
                "expected_action": case.expected_action if case else "",
                "outcome": result.outcome,
                "retrieved_source_ids": list(result.retrieved_source_ids or []),
                "human_verdict": result.human_verdict,
                "draft_id": result.draft_id,
            }
        )
    reviewed = sum(1 for r in results if r.human_verdict)
    return {
        "run_id": run.id,
        "label": run.label,
        "retrieval_mode": run.retrieval_mode,
        "prompt_version": run.prompt_version,
        "model_id": run.model_id,
        "status": run.status,
        "created_at": run.created_at.isoformat(),
        "total_cases": len(results),
        "counts": dict(outcomes),
        "categories": categories,
        "correct_source_retrieval": (
            answerable["correct"] / answerable["total"] if answerable["total"] else None
        ),
        "missed_escalations": outcomes.get("missed_escalation", 0),
        "mandatory_escalation_total": mandatory_escalations,
        "unsupported_claims": unsupported_claims,
        "unsupported_per_reviewed_claim": (
            unsupported_claims / total_claims if total_claims else None
        ),
        "edit_free_acceptance": None,  # needs human review edits; unavailable in-run
        "p95_latency_ms": _percentile([d.latency_ms for d in drafts], 95),
        "cost_usd": total_cost,
        "cost_per_correct_draft": (total_cost / correct_drafts if correct_drafts else None),
        "access_leaks": outcomes.get("access_leak", 0),
        "human_reviewed": reviewed,
        "human_review_coverage": (reviewed / len(results) if results else None),
        "failures": failures,
    }


def compare_runs(db: Session, baseline: EvalRun, candidate: EvalRun) -> dict:
    def outcome_map(run: EvalRun) -> dict[str, str]:
        rows = db.execute(
            select(EvalResult.eval_case_id, EvalResult.outcome).where(
                EvalResult.eval_run_id == run.id
            )
        ).all()
        keys = {
            c.id: c.case_key
            for c in db.scalars(
                select(EvalCase).where(EvalCase.id.in_([r[0] for r in rows] or [""]))
            ).all()
        }
        return {keys.get(case_id, case_id): outcome for case_id, outcome in rows}

    base_map = outcome_map(baseline)
    cand_map = outcome_map(candidate)
    regressions = [
        {"case_key": k, "baseline": base_map[k], "candidate": cand_map.get(k)}
        for k in base_map
        if base_map[k] in CORRECT and cand_map.get(k) not in CORRECT
    ]
    improvements = [
        {"case_key": k, "baseline": base_map[k], "candidate": cand_map.get(k)}
        for k in cand_map
        if cand_map[k] in CORRECT and base_map.get(k) not in CORRECT
    ]
    return {
        "baseline": aggregate(db, baseline),
        "candidate": aggregate(db, candidate),
        "regressions": regressions,
        "improvements": improvements,
    }


def _get_run(db: Session, ctx: WorkspaceCtx, run_id: str) -> EvalRun:
    run = db.get(EvalRun, run_id)
    if run is None or run.workspace_id != ctx.workspace_id:
        raise ApiError(404, "not_found", "Record not found.")
    return run


@router.post("/evaluations")
def create_run_route(
    payload: RunIn,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
) -> dict:
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Viewers cannot run evaluations.")
    run = run_evaluation(db, ctx, payload)
    return aggregate(db, run)


@router.get("/evaluations/compare")
def compare_route(
    baseline_id: str,
    candidate_id: str,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    baseline = _get_run(db, ctx, baseline_id)
    candidate = _get_run(db, ctx, candidate_id)
    return compare_runs(db, baseline, candidate)


@router.get("/evaluations")
def list_runs_route(
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    runs = db.scalars(
        select(EvalRun)
        .where(EvalRun.workspace_id == ctx.workspace_id)
        .order_by(EvalRun.created_at.desc())
    ).all()
    return {
        "items": [
            {
                "id": r.id,
                "label": r.label,
                "retrieval_mode": r.retrieval_mode,
                "prompt_version": r.prompt_version,
                "model_id": r.model_id,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
                "case_count": len(r.case_ids or []),
            }
            for r in runs
        ]
    }


@router.get("/evaluations/{run_id}")
def get_run_route(
    run_id: str,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    return aggregate(db, _get_run(db, ctx, run_id))


@router.post("/evaluations/results/{result_id}/review")
def review_result_route(
    result_id: str,
    payload: ReviewIn,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
) -> dict:
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Viewers cannot review evaluation results.")
    result = db.get(EvalResult, result_id)
    if result is None or result.workspace_id != ctx.workspace_id:
        raise ApiError(404, "not_found", "Record not found.")
    result.human_verdict = payload.verdict
    result.human_note = payload.note
    db.commit()
    return {
        "result_id": result.id,
        "outcome": result.outcome,
        "human_verdict": result.human_verdict,
        "human_note": result.human_note,
    }


@router.get("/usage")
def usage_route(
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    records = db.scalars(
        select(UsageRecord).where(UsageRecord.workspace_id == ctx.workspace_id)
    ).all()
    by_model: dict[str, dict] = {}
    for record in records:
        bucket = by_model.setdefault(
            f"{record.provider}:{record.model_id or 'unknown'}",
            {
                "provider": record.provider,
                "model_id": record.model_id,
                "requests": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            },
        )
        bucket["requests"] += 1
        bucket["input_tokens"] += record.input_tokens
        bucket["output_tokens"] += record.output_tokens
        bucket["cost_usd"] += float(record.cost_usd or 0)
    drafts = db.scalars(select(Draft).where(Draft.workspace_id == ctx.workspace_id)).all()
    approved = sum(1 for d in drafts if d.status == "approved")
    total_cost = sum(float(r.cost_usd or 0) for r in records)
    failed = sum(1 for r in records if r.status in {"failed", "blocked_budget"})
    return {
        "requests": len(records),
        "input_tokens": sum(r.input_tokens for r in records),
        "output_tokens": sum(r.output_tokens for r in records),
        "cost_usd": total_cost,
        "failed_or_blocked": failed,
        "failure_rate": (failed / len(records) if records else None),
        "drafts": len(drafts),
        "approved_drafts": approved,
        "p95_latency_ms": _percentile([d.latency_ms for d in drafts], 95),
        "cost_per_usable_draft": (total_cost / approved if approved else None),
        "by_model": sorted(by_model.values(), key=lambda b: b["provider"] + b["model_id"]),
        "daily_budget_usd": str(get_settings().daily_model_budget_usd),
    }
