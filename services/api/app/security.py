"""Password hashing, session tokens and login throttling.

Server-side sessions with opaque identifiers; only SHA-256 hashes are
stored. Passwords use Argon2id. Session, job and provider identities stay
separate (docs/Architecture.md).
"""

from __future__ import annotations

import hashlib
import secrets
import time
from collections import defaultdict

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

_hasher = PasswordHasher(time_cost=2, memory_cost=64 * 1024, parallelism=2)

# Verified against when the account does not exist (or is inactive) so the
# login path always pays one Argon2 verification; otherwise response timing
# reveals whether an email is registered.
_DUMMY_HASH = _hasher.hash("dummy-password-for-timing-equalisation")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, stored: str) -> bool:
    try:
        return _hasher.verify(stored, password)
    except (VerifyMismatchError, Exception):  # noqa: BLE001 - malformed hash == mismatch
        return False


def burn_timing(password: str) -> None:
    """Run one verification against the dummy hash (timing equalisation)."""
    verify_password(password, _DUMMY_HASH)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# In-memory login throttle (scaffold-grade; move to Redis/shared store when
# more than one API replica runs).
_failures: dict[str, list[float]] = defaultdict(list)
_MAX_FAILS = 5
_WINDOW_SECONDS = 300


def _prune(now: float) -> None:
    # Bound memory: an attacker spraying unique emails/IPs must not grow
    # this map forever. Only runs once the map is large.
    if len(_failures) <= 10_000:
        return
    for key in [k for k, ts in _failures.items() if not any(now - t < _WINDOW_SECONDS for t in ts)]:
        del _failures[key]


def record_login_failure(email: str) -> None:
    now = time.time()
    _prune(now)
    recent = [t for t in _failures.get(email, []) if now - t < _WINDOW_SECONDS]
    recent.append(now)
    _failures[email] = recent


def login_throttled(email: str) -> bool:
    now = time.time()
    recent = [t for t in _failures.get(email, []) if now - t < _WINDOW_SECONDS]
    if recent:
        _failures[email] = recent
    else:
        _failures.pop(email, None)
    return len(recent) >= _MAX_FAILS


def clear_login_failures(email: str) -> None:
    _failures.pop(email, None)
