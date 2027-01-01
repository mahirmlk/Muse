"""Separate scheduler process: enqueues due Zendesk syncs by ID only."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

from app.config import get_settings

log = logging.getLogger("muse.scheduler")


def _enqueue_due_syncs() -> int:
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.jobs.worker import bind_system_context, enqueue
    from app.models import Connection

    settings = get_settings()
    now = datetime.now(UTC)
    enqueued = 0
    with SessionLocal() as db:
        bind_system_context(db)
        conns = db.scalars(select(Connection).where(Connection.provider == "zendesk")).all()
        for conn in conns:
            config = dict(conn.config or {})
            next_raw = config.get("next_sync_at")
            due = True
            if next_raw:
                try:
                    nxt = datetime.fromisoformat(str(next_raw).replace("Z", "+00:00"))
                    due = now >= (nxt if nxt.tzinfo else nxt.replace(tzinfo=UTC))
                except ValueError:
                    due = True
            if not due or conn.status == "paused_auth":
                continue
            job = enqueue(
                db,
                "zendesk.sync",
                {"connection_id": conn.id, "actor_id": None},
                workspace_id=conn.workspace_id,
                idempotency_key=f"zendesk-sync:{conn.id}:{int(now.timestamp() // 60)}",
            )
            config["next_sync_at"] = (
                now + timedelta(minutes=settings.zendesk_sync_minutes)
            ).isoformat()
            conn.config = config
            config["next_sync_at"] = conn.config["next_sync_at"]
            enqueued += 1
            _ = job
        db.commit()
    return enqueued


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)
    log.info(
        "scheduler started (mode=%s, zendesk sync every %s min)",
        settings.integration_mode,
        settings.zendesk_sync_minutes,
    )
    while True:
        try:
            count = _enqueue_due_syncs()
            if count:
                log.info("enqueued %s due sync job(s)", count)
        except Exception:  # noqa: BLE001 - scheduler must stay alive
            log.exception("scheduler tick failed")
        time.sleep(30)


if __name__ == "__main__":
    main()
