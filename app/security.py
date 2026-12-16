from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from collections import defaultdict, deque
from typing import Dict, Optional, Set, Tuple

# Ephemeral dev secret if SESSION_SECRET is not set in environment.
# In production, set SESSION_SECRET to a 32+ byte random string.
_DEV_FALLBACK_SECRET = secrets.token_hex(32)

SESSION_COOKIE_NAME = "ems_session"
SESSION_TTL_SECONDS = 8 * 60 * 60  # 8 hours

PERMISSIONS: Dict[str, Set[str]] = {
    "ADMIN": {
        "employees:read",
        "employees:read_compensation",
        "employees:write",
        "employees:delete",
        "leaves:read",
        "leaves:create",
        "leaves:review",
        "audit:read",
        "attendance:manage",
        "attendance:correct",
    },
    "HR_MANAGER": {
        "employees:read",
        "employees:read_compensation",
        "employees:write",
        "leaves:read",
        "leaves:create",
        "leaves:review",
        "audit:read",
        "attendance:manage",
        "attendance:correct",
    },
    "DEPARTMENT_LEAD": {
        "employees:read",
        "leaves:read",
        "leaves:create",
        "leaves:review",
        "attendance:manage",
    },
    "EMPLOYEE": {
        "employees:read",
        "leaves:read",
        "leaves:create",
    },
}

SECURITY_HEADERS: Dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self'; "
        "frame-ancestors 'none';"
    ),
}


def _get_secret() -> bytes:
    secret = os.environ.get("SESSION_SECRET")
    if secret:
        return secret.encode("utf-8")
    return _DEV_FALLBACK_SECRET.encode("utf-8")


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    if salt is None:
        salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_b64, dk_b64 = stored_hash.split("$", 1)
        salt = base64.b64decode(salt_b64)
        expected_dk = base64.b64decode(dk_b64)
        actual_dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual_dk, expected_dk)
    except Exception:
        return False


def create_session_token(user_id: str, employee_id: str, email: str, role: str) -> str:
    payload = {
        "uid": user_id,
        "eid": employee_id,
        "email": email,
        "role": role,
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(_get_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{payload_b64}.{sig_b64}"


def verify_session_token(token: str) -> Optional[Dict[str, object]]:
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(_get_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        expected_sig_b64 = base64.urlsafe_b64encode(expected_sig).decode("ascii").rstrip("=")
        if not hmac.compare_digest(sig_b64, expected_sig_b64):
            return None
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def has_permission(role: str, permission: str) -> bool:
    return permission in PERMISSIONS.get(role, set())


def create_qr_token(session_id: str, ttl_seconds: int = 120) -> str:
    payload = {
        "sid": session_id,
        "jti": secrets.token_hex(8),
        "exp": int(time.time()) + ttl_seconds,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(_get_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{payload_b64}.{sig_b64}"


def verify_qr_token(token: str) -> Optional[Dict[str, object]]:
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(_get_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        expected_sig_b64 = base64.urlsafe_b64encode(expected_sig).decode("ascii").rstrip("=")
        if not hmac.compare_digest(sig_b64, expected_sig_b64):
            return None
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


class RateLimiter:
    """Sliding-window in-memory rate limiter."""

    def __init__(self) -> None:
        self._buckets: Dict[Tuple[str, str], deque] = defaultdict(deque)

    def check(self, key: str, route: str, max_requests: int, window_seconds: int) -> Tuple[bool, int]:
        now = time.time()
        bucket = self._buckets[(key, route)]
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_requests:
            retry_after = max(1, int(bucket[0] + window_seconds - now))
            return False, retry_after
        bucket.append(now)
        return True, 0


class AccountLockout:
    """Tracks failed login attempts per email and locks account after threshold."""

    def __init__(self, max_attempts: int = 5, lockout_seconds: int = 900) -> None:
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self._failures: Dict[str, int] = defaultdict(int)
        self._locked_until: Dict[str, float] = {}

    def is_locked(self, email: str) -> Tuple[bool, int]:
        key = email.lower().strip()
        until = self._locked_until.get(key, 0.0)
        now = time.time()
        if until > now:
            return True, max(1, int(until - now))
        if until:
            self._locked_until.pop(key, None)
            self._failures.pop(key, None)
        return False, 0

    def record_failure(self, email: str) -> Tuple[bool, int]:
        key = email.lower().strip()
        self._failures[key] += 1
        if self._failures[key] >= self.max_attempts:
            self._locked_until[key] = time.time() + self.lockout_seconds
            return True, self.lockout_seconds
        return False, 0

    def reset(self, email: str) -> None:
        key = email.lower().strip()
        self._failures.pop(key, None)
        self._locked_until.pop(key, None)
