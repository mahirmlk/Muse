"""Redact obvious identifiers before text reaches retrieval queries/models.

Ticket text is untrusted and may contain instruction-like payloads; the
processing order is: redact -> retrieve from approved policies -> tool-free model.
Redaction is defence-in-depth, not a boundary: grants are checked in code.
"""

from __future__ import annotations

import re

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"sk-[A-Za-z0-9_\-]{8,}"), "[REDACTED_SECRET]"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[REDACTED_CARD]"),
    (re.compile(r"\+?\d[\d\s().-]{7,}\d\b"), "[REDACTED_PHONE]"),
    (re.compile(r"\b[0-9a-fA-F]{32,}\b"), "[REDACTED_TOKEN]"),
]


def redact(text: str) -> str:
    result = text
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    return result
