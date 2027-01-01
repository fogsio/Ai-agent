"""Password hashing, opaque tokens, signed OAuth state and request guards."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from backend.core.config import get_settings

# Argon2id is the default for PasswordHasher in argon2-cffi.
_hasher = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        return _hasher.verify(encoded, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def needs_rehash(encoded: str) -> bool:
    try:
        return _hasher.check_needs_rehash(encoded)
    except InvalidHashError:
        return True


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def pseudo_id(user_id: str) -> str:
    key = get_settings().secret_key.encode("utf-8")
    return "u_" + hmac.new(key, user_id.encode("utf-8"), hashlib.sha256).hexdigest()[:20]


def sign_state(payload: dict, max_age: int = 900) -> str:
    body = dict(payload)
    body["exp"] = int(time.time()) + max_age
    raw = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(get_settings().secret_key.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_state(token: str) -> dict | None:
    try:
        raw, sig = token.split(".", 1)
    except ValueError:
        return None
    expected = hmac.new(get_settings().secret_key.encode(), raw.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < time.time():
        return None
    return payload


class AttemptLimiter:
    """In-process sliding-window limiter for authentication abuse prevention."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, int]:
        limit = get_settings().auth_rate_limit
        window = get_settings().auth_rate_window_minutes * 60
        now = time.time()
        q = self._events[key]
        while q and q[0] < now - window:
            q.popleft()
        if len(q) >= limit:
            return False, int(window - (now - q[0])) + 1
        return True, 0

    def fail(self, key: str) -> None:
        self._events[key].append(time.time())

    def clear(self, key: str) -> None:
        self._events.pop(key, None)


auth_limiter = AttemptLimiter()
