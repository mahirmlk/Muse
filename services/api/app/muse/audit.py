"""Append-only audit events. Metadata must be sanitised by callers."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record(
    db: Session,
    action: str,
    workspace_id: str | None = None,
    actor_user_id: str | None = None,
    resource_type: str = "",
    resource_id: str = "",
    metadata: dict | None = None,
) -> AuditEvent:
    event = AuditEvent(
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        metadata_json=metadata or {},
    )
    db.add(event)
    return event
