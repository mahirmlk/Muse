"""Domain router registry. Each phase registers exactly its slice."""

from __future__ import annotations

from fastapi import FastAPI


def register_routers(app: FastAPI) -> None:
    from app.muse import articles, tickets

    app.include_router(tickets.router)
    app.include_router(articles.router)
    # Phase 2+: retrieval, drafts, review, evaluations, usage.
