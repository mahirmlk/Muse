"""Domain router registry. Each phase registers exactly its slice."""

from __future__ import annotations

from fastapi import FastAPI


def register_routers(app: FastAPI) -> None:
    from app.muse import articles, retrieval, tickets

    app.include_router(tickets.router)
    app.include_router(articles.router)
    app.include_router(retrieval.router)
    retrieval.register_handlers()
    # Phase 3+: drafts, review, evaluations, usage.
