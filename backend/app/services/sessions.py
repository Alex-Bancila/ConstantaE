"""Opaque session tokens (owner: David). See docs/accounts.md.

The plain token is returned once to the client; the database keeps only its SHA-256 hash.
A fast hash is fine because the token is 256 random bits, unlike a password.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from app.config import get_settings


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Lowercase hex SHA-256.

    Must stay the same as rate_limit._hash_identifier: the /analyze limiter looks sessions
    up by this hash to give signed-in users their higher limit.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def now() -> datetime:
    return datetime.now(UTC)


def new_expiry(start: datetime | None = None) -> datetime:
    return (start or now()) + timedelta(days=get_settings().session_ttl_days)


def needs_renewal(last_used_at: datetime, at: datetime | None = None) -> bool:
    age = (at or now()) - last_used_at
    return age.total_seconds() > get_settings().session_renew_after_seconds
