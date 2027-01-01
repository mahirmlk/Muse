"""Domain router registry. Each phase registers exactly its slice."""

from __future__ import annotations

from fastapi import FastAPI


def register_routers(app: FastAPI) -> None:
    from app.muse import (
        articles,
        drafts,
        evaluations,
        retrieval,
        review,
        tickets,
        zendesk_sync,
    )

    app.include_router(tickets.router)
    app.include_router(articles.router)
    app.include_router(retrieval.router)
    app.include_router(drafts.router)
    app.include_router(review.router)
    app.include_router(zendesk_sync.router)
    app.include_router(evaluations.router)
    retrieval.register_handlers()
    drafts.register_handlers()
    zendesk_sync.register_handlers()
