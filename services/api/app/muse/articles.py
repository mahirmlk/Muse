"""Approved-article drafts and publication (Phase 1; indexing in Phase 2)."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import bind_context, get_db
from app.deps import ApiError, WorkspaceCtx, csrf_protect, require_workspace
from app.models import Article, ArticleVersion, Chunk
from app.muse import audit
from app.muse.pagination import paginate

router = APIRouter(prefix="/api/v1/articles", tags=["articles"])

_SCRIPT_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)


def checksum_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def sanitize_body(text: str) -> str:
    """Strip active content; embedded instructions stay inert data later."""
    cleaned = _SCRIPT_RE.sub("", text)
    cleaned = re.sub(
        r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", cleaned, flags=re.IGNORECASE
    )
    cleaned = re.sub(r"javascript\s*:", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class ArticleIn(BaseModel):
    source_id: str = Field(min_length=1, max_length=200)
    title: str = Field(default="", max_length=300)
    locale: str = Field(default="en", max_length=20)
    body: str = Field(min_length=1, max_length=2_000_000)
    group_ids: list[str] = Field(default_factory=list, max_length=20)
    valid_from: datetime | None = None
    valid_to: datetime | None = None

    @model_validator(mode="after")
    def _valid_window(self) -> ArticleIn:
        if (
            self.valid_from is not None
            and self.valid_to is not None
            and _aware(self.valid_to) <= _aware(self.valid_from)  # type: ignore[operator]
        ):
            raise ValueError("valid_to must be after valid_from")
        return self


class PublishIn(BaseModel):
    version_id: str


class RetireIn(BaseModel):
    version_id: str | None = None


def serialize_article(
    db: Session,
    article: Article,
    ctx: WorkspaceCtx,
    versions: list[ArticleVersion] | None = None,
) -> dict:
    if versions is None:
        fetched = db.scalars(
            select(ArticleVersion)
            .where(ArticleVersion.article_id == article.id)
            .order_by(ArticleVersion.version_no)
        ).all()
        versions = list(fetched)
    # Only versions whose grants the caller holds are visible. Previously
    # every version (including other groups' published bodies) was
    # serialised whenever the *current* version was accessible.
    visible = [v for v in versions if ctx.can_access_groups(list(v.group_ids or []))]
    current_all = next((v for v in versions if v.id == article.current_version_id), None)
    current = current_all if current_all in visible else None
    if current_all is not None and current is None:
        # The published version belongs to another group: report its grants
        # (so list/get hide the article) but no version details or bodies.
        return {
            "id": article.id,
            "source_id": article.source_id,
            "title": article.title,
            "locale": article.locale,
            "status": "published",
            "current_version_id": article.current_version_id,
            "revision": article.revision,
            "group_ids": list(current_all.group_ids or []),
            "valid_from": None,
            "valid_to": None,
            "checksum": None,
            "updated_at": article.updated_at.isoformat(),
            "versions": [],
        }
    if versions and not visible:
        # Every version belongs to another group: same hiding as above,
        # keyed on the latest version's grants.
        latest = versions[-1]
        return {
            "id": article.id,
            "source_id": article.source_id,
            "title": article.title,
            "locale": article.locale,
            "status": "published" if current_all else "draft",
            "current_version_id": article.current_version_id,
            "revision": article.revision,
            "group_ids": list(latest.group_ids or []),
            "valid_from": None,
            "valid_to": None,
            "checksum": None,
            "updated_at": article.updated_at.isoformat(),
            "versions": [],
        }
    draft = next((v for v in reversed(visible) if v.status == "draft"), None)
    focus = current or draft
    # One grouped count query for all visible versions instead of a
    # COUNT per version.
    chunk_counts: dict[str, int] = {}
    if visible:
        chunk_counts = dict(
            db.execute(
                select(Chunk.article_version_id, func.count(Chunk.id))
                .where(Chunk.article_version_id.in_([v.id for v in visible]))
                .group_by(Chunk.article_version_id)
            ).all()
        )
    return {
        "id": article.id,
        "source_id": article.source_id,
        "title": article.title,
        "locale": article.locale,
        "status": "published" if current else "draft",
        "current_version_id": article.current_version_id,
        "revision": article.revision,
        "group_ids": list(focus.group_ids or []) if focus else [],
        "valid_from": focus.valid_from.isoformat() if focus and focus.valid_from else None,
        "valid_to": focus.valid_to.isoformat() if focus and focus.valid_to else None,
        "checksum": focus.checksum if focus else None,
        "updated_at": article.updated_at.isoformat(),
        "versions": [
            {
                "id": v.id,
                "version_no": v.version_no,
                "status": v.status,
                "checksum": v.checksum,
                "group_ids": list(v.group_ids or []),
                "valid_from": v.valid_from.isoformat() if v.valid_from else None,
                "valid_to": v.valid_to.isoformat() if v.valid_to else None,
                "body": v.body_text
                if (v.status == "published" or ctx.role in {"owner", "operator"})
                else None,
                "index_status": v.index_status,
                "indexed_at": v.indexed_at.isoformat() if v.indexed_at else None,
                "chunk_count": chunk_counts.get(v.id, 0),
                "created_at": v.created_at.isoformat(),
            }
            for v in visible
        ],
    }


def _get_article(db: Session, ctx: WorkspaceCtx, article_id: str) -> Article:
    article = db.get(Article, article_id)
    if article is None or article.workspace_id != ctx.workspace_id:
        raise ApiError(404, "not_found", "Record not found.")
    return article


def _require_group_grant(ctx: WorkspaceCtx, group_ids: list[str]) -> None:
    """Non-owners may only work on articles for their own groups.

    Mirrors the ticket-import rule: without this, an operator in group A
    could create, publish or retire group B's policies by ID.
    """
    if ctx.role != "owner" and group_ids and not ctx.can_access_groups(list(group_ids)):
        raise ApiError(403, "forbidden", "Article includes a group you cannot access.")


def create_article(db: Session, ctx: WorkspaceCtx, payload: ArticleIn) -> Article:
    try:
        return _create_article_inner(db, ctx, payload)
    except IntegrityError:
        # Concurrent create of the same source (or version_no race):
        # roll back and let the caller retry idempotently, not 500.
        db.rollback()
        bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
        raise ApiError(409, "conflict", "Article changed concurrently; retry.") from None


def _create_article_inner(db: Session, ctx: WorkspaceCtx, payload: ArticleIn) -> Article:
    from app.config import get_settings

    _require_group_grant(ctx, list(payload.group_ids))
    max_bytes = get_settings().knowledge_max_mb * 1024 * 1024
    body = sanitize_body(payload.body)
    if len(body.encode()) > max_bytes:
        raise ApiError(422, "too_large", "Article exceeds the size limit.")
    article = db.scalar(
        select(Article).where(
            Article.workspace_id == ctx.workspace_id,
            Article.source_id == payload.source_id,
        )
    )
    if article is None:
        article = Article(
            workspace_id=ctx.workspace_id,
            source_id=payload.source_id,
            title=payload.title,
            locale=payload.locale,
            created_by=ctx.user.id,
        )
        db.add(article)
        db.flush()
    else:
        article.title = payload.title or article.title
        article.locale = payload.locale
    latest = db.scalar(
        select(func.max(ArticleVersion.version_no)).where(ArticleVersion.article_id == article.id)
    )
    version = ArticleVersion(
        workspace_id=ctx.workspace_id,
        article_id=article.id,
        version_no=(latest or 0) + 1,
        body_text=body,
        checksum=checksum_text(body),
        group_ids=list(payload.group_ids),
        valid_from=_aware(payload.valid_from),
        valid_to=_aware(payload.valid_to),
        status="draft",
    )
    db.add(version)
    audit.record(
        db,
        "article.create_draft",
        ctx.workspace_id,
        ctx.user.id,
        "article",
        article.id,
        {"version_no": version.version_no},
    )
    db.commit()
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    db.refresh(article)
    return article


def publish_article(
    db: Session, ctx: WorkspaceCtx, article_id: str, version_id: str, if_match: str | None
) -> Article:
    article = _get_article(db, ctx, article_id)
    if if_match is None:
        raise ApiError(428, "if_match_required", "If-Match header is required.")
    if if_match.strip('"') != str(article.revision):
        raise ApiError(412, "stale_revision", "Article changed since you loaded it.")
    version = db.get(ArticleVersion, version_id)
    if (
        version is None
        or version.article_id != article.id
        or version.workspace_id != ctx.workspace_id
    ):
        raise ApiError(404, "not_found", "Record not found.")
    _require_group_grant(ctx, list(version.group_ids or []))
    if version.status == "retired":
        raise ApiError(422, "invalid_state", "A retired version cannot be published.")
    if article.current_version_id == version.id:
        return article
    version.status = "published"
    version.publication_actor = ctx.user.id
    version.index_status = "pending"
    article.current_version_id = version.id
    article.revision += 1
    # Indexing runs in the worker; retrieval only serves index-ready chunks.
    # Domain row + outbox row commit together (one transaction).
    from app.jobs.worker import enqueue

    enqueue(
        db,
        "article.index",
        {"article_version_id": version.id},
        workspace_id=ctx.workspace_id,
        idempotency_key=f"index:{version.id}",
    )
    audit.record(db, "article.publish", ctx.workspace_id, ctx.user.id, "article", article.id)
    db.commit()
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    db.refresh(article)
    return article


def retire_article(
    db: Session, ctx: WorkspaceCtx, article_id: str, version_id: str | None, if_match: str | None
) -> Article:
    article = _get_article(db, ctx, article_id)
    # Retiring is an edit: Architecture requires If-Match on edits, and
    # publish already enforces it. Retire previously accepted no header.
    if if_match is None:
        raise ApiError(428, "if_match_required", "If-Match header is required.")
    if if_match.strip('"') != str(article.revision):
        raise ApiError(412, "stale_revision", "Article changed since you loaded it.")
    target_id = version_id or article.current_version_id
    if not target_id:
        raise ApiError(422, "invalid_state", "No published version to retire.")
    version = db.get(ArticleVersion, target_id)
    if version is None or version.article_id != article.id:
        raise ApiError(404, "not_found", "Record not found.")
    _require_group_grant(ctx, list(version.group_ids or []))
    version.status = "retired"
    if article.current_version_id == version.id:
        article.current_version_id = None
    article.revision += 1
    audit.record(db, "article.retire", ctx.workspace_id, ctx.user.id, "article", article.id)
    db.commit()
    bind_context(db, workspace_id=ctx.workspace_id, user_id=ctx.user.id)
    db.refresh(article)
    return article


@router.post("", status_code=201)
def create_route(
    payload: ArticleIn,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
) -> dict:
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Your role cannot create articles.")
    article = create_article(db, ctx, payload)
    return serialize_article(db, article, ctx)


@router.get("")
def list_route(
    locale: str | None = None,
    status: str | None = None,
    cursor: str | None = None,
    limit: int = 25,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    stmt = select(Article).where(Article.workspace_id == ctx.workspace_id)
    if locale:
        stmt = stmt.where(Article.locale == locale)
    articles = db.scalars(stmt.order_by(Article.updated_at.desc())).all()
    # Prefetch every version for the listed articles in one query.
    versions_by_article: dict[str, list[ArticleVersion]] = {}
    if articles:
        all_versions = db.scalars(
            select(ArticleVersion)
            .where(ArticleVersion.article_id.in_([a.id for a in articles]))
            .order_by(ArticleVersion.article_id, ArticleVersion.version_no)
        ).all()
        for version in all_versions:
            versions_by_article.setdefault(version.article_id, []).append(version)
    items = []
    for article in articles:
        payload = serialize_article(
            db, article, ctx, versions=versions_by_article.get(article.id, [])
        )
        if status and payload["status"] != status:
            continue
        if not ctx.can_access_groups(payload["group_ids"]):
            continue
        items.append(payload)
    page = paginate(items, limit, cursor)
    return {**page, "limit": min(max(limit, 1), 100)}


@router.get("/{article_id}")
def get_route(
    article_id: str,
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
) -> dict:
    article = _get_article(db, ctx, article_id)
    payload = serialize_article(db, article, ctx)
    if not ctx.can_access_groups(payload["group_ids"]):
        raise ApiError(404, "not_found", "Record not found.")
    return payload


@router.post("/{article_id}/publish")
def publish_route(
    article_id: str,
    payload: PublishIn,
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
) -> dict:
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Your role cannot publish articles.")
    return serialize_article(
        db, publish_article(db, ctx, article_id, payload.version_id, if_match), ctx
    )


@router.post("/{article_id}/retire")
def retire_route(
    article_id: str,
    payload: RetireIn | None = None,
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
    ctx: WorkspaceCtx = Depends(require_workspace),
    _: None = Depends(csrf_protect),
) -> dict:
    if ctx.role == "viewer":
        raise ApiError(403, "forbidden", "Your role cannot retire articles.")
    version_id = payload.version_id if payload else None
    return serialize_article(db, retire_article(db, ctx, article_id, version_id, if_match), ctx)
