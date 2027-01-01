"""Domain router registry. Each phase registers exactly its slice."""

from __future__ import annotations

from fastapi import FastAPI


def register_routers(app: FastAPI) -> None:
    from app.muse import articles, drafts, retrieval, tickets

    app.include_router(tickets.router)
    app.include_router(articles.router)
    app.include_router(retrieval.router)
    app.include_router(drafts.router)
    retrieval.register_handlers()
    drafts.register_handlers()
    # Phase 4+: review, evaluations, usage.
