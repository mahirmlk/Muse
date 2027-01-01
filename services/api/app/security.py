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


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, stored: str) -> bool:
    try:
        return _hasher.verify(stored, password)
    except (VerifyMismatchError, Exception):  # noqa: BLE001 - malformed hash == mismatch
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# In-memory login throttle (scaffold-grade; move to Redis/shared store when
# more than one API replica runs).
_failures: dict[str, list[float]] = defaultdict(list)
_MAX_FAILS = 5
_WINDOW_SECONDS = 300


def record_login_failure(email: str) -> None:
    now = time.time()
    _failures[email] = [t for t in _failures[email] if now - t < _WINDOW_SECONDS]
    _failures[email].append(now)


def login_throttled(email: str) -> bool:
    now = time.time()
    _failures[email] = [t for t in _failures[email] if now - t < _WINDOW_SECONDS]
    return len(_failures[email]) >= _MAX_FAILS


def clear_login_failures(email: str) -> None:
    _failures.pop(email, None)
