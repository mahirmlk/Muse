"""Read-only Zendesk incremental-ticket-export adapter (pilot scope).

Server token with minimum read access on an isolated account; hostname is
restricted to the configured subdomain. Only agreed ticket fields are
mapped — no comments, no attachments, no write routes exist in this client.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.adapters.base import ConnectionCheck, assert_network_allowed, fixture_check
from app.config import Settings
from app.muse.redact import redact

_SUBDOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")


class ZendeskAuthError(RuntimeError):
    pass


@dataclass
class ZendeskPage:
    tickets: list[dict]
    next_cursor: str | None
    done: bool


def _parse_dt(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _topic(subject: str, body: str) -> str:
    text = f"{subject} {body}".lower()
    if any(word in text for word in ("ship", "dispatch", "deliver", "parcel")):
        return "shipping"
    if any(word in text for word in ("return", "refund")):
        return "returns"
    if "warranty" in text:
        return "warranty"
    return "general"


def map_ticket(raw: dict) -> dict | None:
    """Map one provider ticket to the import contract, or None to skip it."""
    body = (raw.get("description") or "").strip()
    if not raw.get("id") or not body:
        return None
    subject = redact(str(raw.get("subject") or ""))
    # TicketIn caps body_redacted at 200k chars; an oversized provider
    # ticket previously failed validation and wedged the sync job forever.
    body = redact(body)[:200_000]
    received = _parse_dt(raw.get("updated_at")) or _parse_dt(raw.get("created_at"))
    revision = int(received.timestamp()) if received else 1
    priority = str(raw.get("priority") or "normal").lower()
    urgency = (
        "high" if priority in {"urgent", "high"} else priority if priority == "low" else "normal"
    )
    return {
        "external_id": str(raw["id"]),
        "revision": revision,
        "subject": subject[:500],
        "body_redacted": body,
        "locale": str(raw.get("locale") or "en")[:20],
        "group_ids": ["support"],
        "topic": _topic(subject, body),
        "urgency": urgency,
        "requester_ref": str(raw.get("requester_id") or "")[:200],
        "received_at": received.isoformat() if received else None,
    }


class FixtureZendeskSource:
    """Local JSONL pages for fixture mode (network stays blocked)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def fetch_page(self, cursor: str | None) -> ZendeskPage:
        _ = cursor  # fixture replays the whole file; import dedupe makes it safe
        tickets: list[dict] = []
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    tickets.append(json.loads(line))
        return ZendeskPage(tickets=tickets, next_cursor=None, done=True)


class LiveZendeskSource:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def fetch_page(self, cursor: str | None) -> ZendeskPage:
        assert_network_allowed(self.settings, "zendesk")
        subdomain = self.settings.zendesk_subdomain.strip().lower()
        if not _SUBDOMAIN_RE.match(subdomain):
            raise RuntimeError("ZENDESK_SUBDOMAIN is missing or invalid.")
        if not self.settings.zendesk_oauth_token:
            raise RuntimeError("ZENDESK_OAUTH_TOKEN is missing.")
        params = {"start_time": cursor} if cursor else {}
        try:
            response = httpx.get(
                f"https://{subdomain}.zendesk.com/api/v2/incremental/tickets.json",
                params=params,
                headers={"Authorization": f"Bearer {self.settings.zendesk_oauth_token}"},
                timeout=self.settings.http_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise RuntimeError("zendesk_timeout") from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"zendesk_unavailable: {exc}") from exc
        if response.status_code in {401, 403}:
            raise ZendeskAuthError("zendesk_auth_failed")
        if response.status_code == 429:
            raise RuntimeError("zendesk_rate_limited")
        response.raise_for_status()
        payload = response.json()
        raw_tickets = payload.get("tickets") or []
        stamps = [_parse_dt(t.get("updated_at")) for t in raw_tickets if isinstance(t, dict)]
        valid_stamps = [s for s in stamps if s is not None]
        next_cursor = str(int(max(valid_stamps).timestamp())) if valid_stamps else cursor
        # Incremental export pages at 1000 rows by default; a short page ends the run.
        return ZendeskPage(
            tickets=[t for t in raw_tickets if isinstance(t, dict)],
            next_cursor=next_cursor,
            done=len(raw_tickets) < 1000,
        )


def check_connection(settings: Settings, workspace_id: str) -> ConnectionCheck:
    if settings.integration_mode == "fixture":
        return fixture_check("zendesk", settings)
    missing = [m for m in settings.missing_connected_config() if m.startswith("ZENDESK")]
    if settings.connected_workspace_id and settings.connected_workspace_id != workspace_id:
        missing.append("CONNECTED_WORKSPACE_ID")
    subdomain = settings.zendesk_subdomain.strip().lower()
    if subdomain and not _SUBDOMAIN_RE.match(subdomain):
        missing.append("ZENDESK_SUBDOMAIN_FORMAT")
    detail = (
        "Missing required Zendesk configuration."
        if missing
        else "Zendesk read-only connection configured (not yet probed live)."
    )
    return ConnectionCheck(
        ok=not missing,
        provider="zendesk",
        mode=settings.integration_mode,
        missing=tuple(missing),
        detail=detail,
    )
