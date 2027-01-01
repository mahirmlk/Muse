"""Separate scheduler process: enqueues due periodic work by ID only."""

from __future__ import annotations

import logging
import time

from app.config import get_settings

log = logging.getLogger("muse.scheduler")


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)
    log.info(
        "scheduler started (mode=%s, zendesk sync every %s min)",
        settings.integration_mode,
        settings.zendesk_sync_minutes,
    )
    # Phase 4 registers connector sync jobs here; until then the scheduler
    # only proves liveness so Compose can supervise it independently.
    while True:
        time.sleep(30)


if __name__ == "__main__":
    main()
