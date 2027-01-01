"""Adapter contracts (docs/Integrations.md).

``INTEGRATION_MODE=fixture`` uses deterministic local adapters with network
calls blocked. A missing required setting in sandbox/live mode fails the
connection check; adapters never fall back to demo results after an error.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings


class FixtureNetworkBlocked(RuntimeError):
    """Raised when fixture code attempts a real vendor network call."""


@dataclass(frozen=True)
class ConnectionCheck:
    ok: bool
    provider: str
    mode: str
    missing: tuple[str, ...]
    detail: str


def assert_network_allowed(settings: Settings, provider: str) -> None:
    if settings.integration_mode == "fixture":
        raise FixtureNetworkBlocked(
            f"{provider} network calls are blocked in fixture mode; "
            "use the labelled fixture adapter."
        )


def fixture_check(provider: str, settings: Settings) -> ConnectionCheck:
    return ConnectionCheck(
        ok=True,
        provider=provider,
        mode=settings.integration_mode,
        missing=(),
        detail="Fixture adapter active; no network calls. Results are for workflow testing only.",
    )
