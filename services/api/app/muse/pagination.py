"""Opaque cursor pagination (offset encoded opaquely; workspace-scoped)."""

from __future__ import annotations

import base64
import json

from app.deps import ApiError

DEFAULT_LIMIT = 25
MAX_LIMIT = 100


def clamp_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    return max(1, min(limit, MAX_LIMIT))


def encode_cursor(offset: int) -> str:
    raw = json.dumps({"o": offset}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        offset = int(data["o"])
    except Exception:  # noqa: BLE001 - malformed cursor is a client error
        raise ApiError(422, "invalid_cursor", "Cursor is invalid.") from None
    return max(0, offset)


def paginate(items: list, limit: int | None, cursor: str | None) -> dict:
    size = clamp_limit(limit)
    offset = decode_cursor(cursor)
    page = items[offset : offset + size]
    next_offset = offset + size
    return {
        "items": page,
        "next_cursor": encode_cursor(next_offset) if next_offset < len(items) else None,
    }
