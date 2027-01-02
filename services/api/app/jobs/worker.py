"""Outbox worker: claim due rows with a bounded lease, at-least-once.

Handlers recheck workspace/revision and a unique effect key before work.
Architecture targets Celery + Redis; the durable semantics required here
(one-transaction outbox, leases, reclaim, attempt records) are implemented
directly so the pilot runs identically with or without a broker. A Celery
adapter can publish the same job IDs later without changing domain code.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import JobAttempt, JobOutbox

log = logging.getLogger("muse.worker")

Handler = Callable[[Session, JobOutbox], None]
HANDLERS: dict[str, Handler] = {}

LEASE = timedelta(seconds=120)


def register(kind: str, handler: Handler) -> None:
    HANDLERS[kind] = handler


def bind_system_context(db: Session) -> None:
    """Mark this transaction as system dispatch (worker/scheduler only).

    Migration 0008 lets ``app.system='1'`` transactions see ``job_outbox``
    and ``connections`` rows across workspaces so the worker can claim due
    jobs. Handlers still re-bind the job's workspace before tenant work.
    Request handlers never set this flag.
    """
    try:
        dialect = db.get_bind().dialect.name
    except Exception:  # noqa: BLE001 - no bind yet; nothing to mark
        return
    if dialect != "postgresql":
        return
    from sqlalchemy import text

    db.execute(text("SELECT set_config('app.system', '1', true)"))


def enqueue(
    db: Session,
    kind: str,
    payload: dict,
    workspace_id: str | None = None,
    idempotency_key: str = "",
) -> JobOutbox:
    if idempotency_key:
        existing = db.scalar(select(JobOutbox).where(JobOutbox.idempotency_key == idempotency_key))
        if existing is not None:
            return existing
    job = JobOutbox(
        workspace_id=workspace_id,
        kind=kind,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    db.add(job)
    try:
        # Savepoint: on a lost race roll back only this insert, never the
        # caller's domain transaction (outbox atomicity).
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        db.expunge(job)
        existing = db.scalar(select(JobOutbox).where(JobOutbox.idempotency_key == idempotency_key))
        if existing is not None:
            return existing
        raise
    return job


def _claim_one(db: Session) -> JobOutbox | None:
    # Select-then-update in Python raced two workers onto the same job.
    # Claim with one conditional UPDATE instead: exactly one transaction
    # moves a due row pending/expired-claimed -> claimed, and rowcount
    # tells the loser to pick the next due job.
    for _ in range(5):
        bind_system_context(db)
        now = datetime.now(UTC)
        due = or_(
            JobOutbox.status == "pending",
            (JobOutbox.status == "claimed") & (JobOutbox.lease_expires_at < now),
        )
        job_id = db.scalar(
            select(JobOutbox.id)
            .where(due, JobOutbox.available_at <= now)
            .order_by(JobOutbox.created_at)
            .limit(1)
        )
        if job_id is None:
            db.rollback()
            return None
        executed = db.execute(
            update(JobOutbox)
            .where(JobOutbox.id == job_id, due, JobOutbox.available_at <= now)
            .values(
                status="claimed",
                lease_expires_at=now + LEASE,
                attempts=JobOutbox.attempts + 1,
            )
        )
        result = cast(CursorResult[Any], executed)
        if result.rowcount == 1:
            db.add(JobAttempt(job_id=job_id, result="running"))
            db.commit()
            db.expire_all()
            return db.get(JobOutbox, job_id)
        db.rollback()
    return None


def run_once(db: Session) -> bool:
    """Process at most one due job. Returns True if work was claimed."""
    job = _claim_one(db)
    if job is None:
        return False
    settings = get_settings()
    attempt = db.scalar(
        select(JobAttempt).where(JobAttempt.job_id == job.id).order_by(JobAttempt.started_at.desc())
    )
    handler = HANDLERS.get(job.kind)
    try:
        if handler is None:
            raise RuntimeError(f"no handler registered for job kind {job.kind!r}")
        handler(db, job)
        db.commit()
        job.status = "done"
        job.last_error = ""
        if attempt is not None:
            attempt.result = "succeeded"
            attempt.finished_at = datetime.now(UTC)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - record and retry with backoff
        db.rollback()
        bind_system_context(db)
        fresh = db.get(JobOutbox, job.id)
        if fresh is not None:
            fresh.last_error = str(exc)[:500]
            if fresh.attempts >= settings.max_job_attempts:
                fresh.status = "failed"
            else:
                fresh.status = "pending"
                backoff = timedelta(seconds=min(60, 2**fresh.attempts * 5))
                fresh.available_at = datetime.now(UTC) + backoff
                fresh.lease_expires_at = None
            db.commit()
        attempt = db.scalar(
            select(JobAttempt)
            .where(JobAttempt.job_id == job.id)
            .order_by(JobAttempt.started_at.desc())
        )
        if attempt is not None:
            attempt.result = "failed"
            attempt.error = str(exc)[:500]
            attempt.finished_at = datetime.now(UTC)
            db.commit()
        log.warning("job %s (%s) failed: %s", job.id, job.kind, exc)
    return True


def main() -> None:
    logging.basicConfig(level=get_settings().log_level)
    import app.jobs.worker as canonical
    import app.main  # noqa: F401  (building the app registers job handlers)

    # ``python -m app.jobs.worker`` runs this file as ``__main__``, a
    # separate module instance from ``app.jobs.worker`` — handlers
    # registered themselves on the canonical module. Sync them across.
    HANDLERS.update(canonical.HANDLERS)

    from app.db import SessionLocal

    if not HANDLERS:
        raise SystemExit("worker has no registered handlers; refusing to idle")
    log.info("worker started; handlers=%s", sorted(HANDLERS))
    while True:
        with SessionLocal() as db:
            did = run_once(db)
        if not did:
            time.sleep(1.0)


if __name__ == "__main__":
    main()
