"""Versioned indexing + scoped retrieval (lexical, vector, hybrid/RRF).

Eligibility is enforced before ranking — workspace, current published
pointer, index readiness, locale, validity window and group grants — so an
expired or inaccessible source can never appear in results. Ticket text and
retrieved content are untrusted data downstream (tool-free model, Phase 3).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.embeddings import cosine, embedder_for
from app.config import get_settings
from app.db import bind_context, get_db
from app.deps import ApiError, WorkspaceCtx, csrf_protect, require_workspace
from app.models import (
    Article,
    ArticleVersion,
    Chunk,
    Evidence,
    JobOutbox,
    RetrievalRun,
    Ticket,
    TicketVersion,
)
from app.muse import audit
from app.muse.tickets import _get_visible_ticket

router = APIRouter(prefix="/api/v1", tags=["retrieval"])
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "do",
    "does",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "tha",
    "the",
    "to",
    "when",
    "will",
    "with",
    "doe",
}


def _stem(token: str) -> str:
    # Crude plural trim so take/takes, day/days match on both sides.
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _tokens(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN_RE.findall(text.lower())]


def chunk_paragraphs(body: str) -> list[str]:
    """Paragraph chunks; a lone heading line merges into the next paragraph
    (a heading by itself is not citable evidence)."""
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", body)]
    paragraphs = [p for p in paragraphs if p]
    chunks: list[str] = []
    pending_heading = ""
    for paragraph in paragraphs:
        if paragraph.startswith("#") and "\n" not in paragraph:
            pending_heading = f"{pending_heading} {paragraph}".strip()
            continue
        text = f"{pending_heading}\n{paragraph}" if pending_heading else paragraph
        chunks.append(text)
        pending_heading = ""
    if pending_heading:
        chunks.append(pending_heading)
    return chunks


def build_index(db: Session, version: ArticleVersion) -> int:
    """(Re)build chunks+embeddings for one version. Idempotent per version."""
    article = db.get(Article, version.article_id)
    if article is None:
        raise RuntimeError("article missing for version")
    db.query(Chunk).filter(Chunk.article_version_id == version.id).delete()
    paragraphs = chunk_paragraphs(version.body_text)
    embedder = embedder_for(get_settings())
    vectors = embedder.embed(paragraphs) if paragraphs else []
    for index, (text, vector) in enumerate(zip(paragraphs, vectors, strict=True)):
        db.add(
            Chunk(
                workspace_id=version.workspace_id,
                article_id=article.id,
                article_version_id=version.id,
                chunk_index=index,
                anchor=f"{article.source_id}-v{version.version_no}-p{index + 1}",
                text=text,
                embedding=[float(v) for v in vector],
                embedding_model=embedder.model_id,
                embedding_dim=len(vector),
            )
        )
    version.index_status = "ready"
    version.indexed_at = datetime.now(UTC)
    db.flush()
    return len(paragraphs)


def handle_index_job(db: Session, job: JobOutbox) -> None:
    if job.workspace_id:
        bind_context(db, workspace_id=job.workspace_id)
    version_id = str(job.payload.get("article_version_id", ""))
    version = db.get(ArticleVersion, version_id)
    if version is None:
        raise RuntimeError(f"article version {version_id!r} not found")
    build_index(db, version)


def register_handlers() -> None:
    from app.jobs import worker

    worker.register("article.index", handle_index_job)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def eligible_chunks(
    db: Session, ctx: WorkspaceCtx, locale: str, now: datetime
) -> list[tuple[Chunk, Article, ArticleVersion]]:
    """Published, current, indexed, in-window, locale+group eligible chunks."""
    stmt = (
        select(Chunk, Article, ArticleVersion)
        .join(Article, Article.id == Chunk.article_id)
        .join(ArticleVersion, ArticleVersion.id == Chunk.article_version_id)
        .where(
            Chunk.workspace_id == ctx.workspace_id,
            Article.current_version_id == Chunk.article_version_id,
            ArticleVersion.status == "published",
            ArticleVersion.index_status == "ready",
            Article.locale == locale,
        )
    )
    rows = db.execute(stmt).all()
    eligible: list[tuple[Chunk, Article, ArticleVersion]] = []
    for chunk, article, version in rows:
        valid_from, valid_to = _aware(version.valid_from), _aware(version.valid_to)
        if valid_from is not None and now < valid_from:
            continue
        if valid_to is not None and now >= valid_to:
            continue
        if not ctx.can_access_groups(list(version.group_ids or [])):
            continue
        eligible.append((chunk, article, version))
    return eligible


def _lexical_rank(query: str, candidates: list[tuple[Chunk, Article, ArticleVersion]]):
    # Stopwords carry no topic signal and must not outscore content terms.
    terms = Counter(t for t in _tokens(query) if t not in _STOPWORDS and len(t) > 1)
    if not terms or not candidates:
        return []
    doc_freq: Counter[str] = Counter()
    tokenized: list[list[str]] = []
    for chunk, _, _ in candidates:
        tokens = _tokens(chunk.text)
        tokenized.append(tokens)
        doc_freq.update(set(tokens))
    total = len(candidates)
    scored = []
    for (chunk, article, version), tokens in zip(candidates, tokenized, strict=True):
        counts = Counter(tokens)
        title_tokens = set(_tokens(article.title)) | set(_tokens(article.source_id))
        score = 0.0
        for term in terms:
            idf = math.log(1 + total / (1 + doc_freq[term]))
            if term in counts:
                score += counts[term] * idf
            if term in title_tokens:
                score += 2.0 * idf  # title/source matches are strong topic signals
        if score > 0:
            scored.append((chunk, article, version, score))
    scored.sort(key=lambda row: (-row[3], row[0].anchor))
    return scored


def _vector_rank(db: Session, query: str, candidates):
    embedder = embedder_for(get_settings())
    query_vector = embedder.embed([query])[0]
    scored = []
    for chunk, article, version in candidates:
        if chunk.embedding_model != embedder.model_id or not chunk.embedding:
            continue
        score = cosine(query_vector, [float(v) for v in chunk.embedding])
        if score > 0:
            scored.append((chunk, article, version, score))
    scored.sort(key=lambda row: (-row[3], row[0].anchor))
    return scored, embedder


def _merge_rrf(lexical, vector, top_k: int):
    scores: dict[str, float] = {}
    rows: dict[str, tuple] = {}
    for ranked in (lexical, vector):
        for position, row in enumerate(ranked, start=1):
            chunk = row[0]
            scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (60 + position)
            rows[chunk.id] = row
    merged = sorted(rows.values(), key=lambda r: (-scores[r[0].id], r[0].anchor))
    return [(c, a, v, scores[c.id]) for c, a, v, _ in merged[:top_k]]


def detect_conflict(evidence: list[tuple[Chunk, Article, ArticleVersion, float]]) -> bool:
    """Same-topic sources at comparable top score (e.g. shipping-window vs
    shipping-express). Unrelated articles scoring similarly is weak lexical
    ranking, not a policy conflict, so topics are grouped by source stem."""
    if len(evidence) < 2:
        return False
    top = evidence[0][3]
    if top <= 0:
        return False
    by_stem: dict[str, set[str]] = {}
    for _, article, _, score in evidence:
        if score < 0.75 * top:
            continue
        stem = article.source_id.split("-", 1)[0]
        by_stem.setdefault(stem, set()).add(article.source_id)  # threshold: score >= 0.75*top
    return any(len(sources) >= 2 for sources in by_stem.values())


class RetrievalIn(BaseModel):
    mode: str | None = Field(default=None, pattern="^(lexical|hybrid|vector)$")
    top_k: int | None = Field(default=None, ge=1, le=20)


def serialize_run(db: Session, run: RetrievalRun) -> dict:
    rows = db.execute(
        select(Evidence, Chunk, Article, ArticleVersion)
        .join(Chunk, Chunk.id == Evidence.chunk_id)
        .join(Article, Article.id == Chunk.article_id)
        .join(ArticleVersion, ArticleVersion.id == Chunk.article_version_id)
        .where(Evidence.retrieval_run_id == run.id)
        .order_by(Evidence.rank)
    ).all()
    evidence_payload = []
    scored = []
    for evidence, chunk, article, version in rows:
        scored.append((chunk, article, version, evidence.score))
        evidence_payload.append(
            {
                "chunk_id": chunk.id,
                "anchor": chunk.anchor,
                "rank": evidence.rank,
                "score": evidence.score,
                "channel": evidence.channel,
                "source_id": article.source_id,
                "title": article.title,
                "version_no": version.version_no,
                "valid_from": version.valid_from.isoformat() if version.valid_from else None,
                "valid_to": version.valid_to.isoformat() if version.valid_to else None,
                "text": chunk.text,
            }
        )
    return {
        "id": run.id,
        "ticket_id": run.ticket_id,
        "ticket_version_id": run.ticket_version_id,
        "mode": run.mode,
        "locale": run.locale,
        "created_at": run.created_at.isoformat(),
        "conflicting": detect_conflict(scored),
        "evidence": evidence_payload,
    }


def run_retrieval(
    db: Session, ctx: WorkspaceCtx, ticket: Ticket, version: TicketVersion, mode: str, top_k: int
) -> RetrievalRun:
    # Clamp here as well as at the route: internal callers (drafts, evals)
    # must not be able to widen the evidence set without bound.
    top_k = max(1, min(top_k, 20))
    settings = get_settings()
    now = datetime.now(UTC)
    candidates = eligible_chunks(db, ctx, version.locale, now)
    # Subject terms carry the topic; repeat them so they outweigh body noise.
    # Identifiers are redacted before the query leaves ticket scope.
    from app.muse.redact import redact

    query = f"{redact(version.subject)} {redact(version.subject)}\n{redact(version.body_redacted)}"
    lexical = _lexical_rank(query, candidates)
    ranked: list
    if mode == "vector":
        ranked, _ = _vector_rank(db, query, candidates)
        ranked = ranked[:top_k]
        channel = "vector"
    elif mode == "hybrid":
        vector, _ = _vector_rank(db, query, candidates)
        ranked = _merge_rrf(lexical, vector, top_k)
        channel = "hybrid"
    else:
        ranked = lexical[:top_k]
        channel = "lexical"
    run = RetrievalRun(
        workspace_id=ctx.workspace_id,
        ticket_id=ticket.id,
        ticket_version_id=version.id,
        mode=mode,
        locale=version.locale,
        created_by=ctx.user.id,
    )
    db.add(run)
    db.flush()
    for position, (chunk, _, _, score) in enumerate(ranked, start=1):
        db.add(
            Evidence(
                workspace_id=ctx.workspace_id,
                retrieval_run_id=run.id,
                chunk_id=chunk.id,
                rank=position,
                score=float(score),
                channel=channel,
            )
        )
    audit.record(
        db,
        "retrieval.run",
        ctx.workspace_id,
        ctx.user.id,
        "retrieval_run",
        run.id,
        {"mode": mode, "evidence": len(ranked)},
    )
    db.commit()
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    db.refresh(run)
    _ = settings
    return run


@router.post("/tickets/{ticket_id}/retrieval")
def retrieval_route(
    ticket_id: str,
    payload: RetrievalIn | None = None,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
) -> dict:
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Viewers cannot run retrieval.")
    ticket, version = _get_visible_ticket(db, ctx, ticket_id)
    settings = get_settings()
    mode = (payload.mode if payload and payload.mode else settings.retrieval_mode) or "lexical"
    top_k = (payload.top_k if payload and payload.top_k else settings.retrieval_top_k) or 5
    run = run_retrieval(db, ctx, ticket, version, mode, max(1, min(top_k, 20)))
    return serialize_run(db, run)


@router.get("/retrieval-runs/{run_id}")
def get_run_route(
    run_id: str,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    run = db.get(RetrievalRun, run_id)
    if run is None or run.workspace_id != ctx.workspace_id:
        raise ApiError(404, "not_found", "Record not found.")
    # Frozen evidence still names the ticket's group boundary: a member
    # outside that group gets 404, not another group's policy excerpts.
    _get_visible_ticket(db, ctx, run.ticket_id)
    return serialize_run(db, run)
