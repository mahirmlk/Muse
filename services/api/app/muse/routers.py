"""Domain router registry. Each phase registers exactly its slice."""

from __future__ import annotations

from fastapi import FastAPI


def register_routers(app: FastAPI) -> None:
    # Phase 1+: inbox, retrieval, drafts, review, evaluations, usage.
    return None
