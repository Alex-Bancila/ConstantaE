"""Redis-backed rate limiting with an in-memory fallback (owner: Marius).

Protects expensive endpoints (/analyze) with a per-IP limit for anonymous callers and a
higher per-account limit for signed-in users, and protects sign-in against brute-force
attempts per email and per IP.
"""

import hashlib
import logging
import math
import threading
import time
from typing import Final

from fastapi import Request
from redis import Redis, RedisError

from app import db
from app.config import get_settings
from app.workers import queue, store

logger = logging.getLogger(__name__)

KEY_PREFIX: Final[str] = "ratelimit:"

_memory_lock = threading.Lock()
_memory_counters: dict[str, tuple[int, float]] = {}


class RateLimitExceeded(Exception):
    """Raised when a caller exceeds a configured rate limit."""

    def __init__(
        self,
        retry_after: int,
        detail: str = "Too many requests. Please try again later.",
    ) -> None:
        self.retry_after = max(1, int(retry_after))
        self.detail = detail
        super().__init__(detail)


def clear_memory() -> None:
    """Clears the in-memory fallback counters."""
    with _memory_lock:
        _memory_counters.clear()


def _hash_identifier(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_client_ip(request: Request) -> str:
    """Extracts the caller's IP address, respecting proxy headers only when configured."""
    if get_settings().trust_proxy_headers:
        forwarded_for = request.headers.get("X-Forwarded-For", "")
        if forwarded_for:
            first_ip = forwarded_for.split(",", 1)[0].strip()
            if first_ip:
                return first_ip
        real_ip = request.headers.get("X-Real-IP", "").strip()
        if real_ip:
            return real_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def extract_bearer_token(request: Request) -> str | None:
    """Extracts a Bearer token from the Authorization header, if present."""
    header = request.headers.get("Authorization")
    if not header:
        return None
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    token = token.strip()
    return token or None


def resolve_account_id(token: str) -> str | None:
    """Resolves a valid session token to a user ID, or None if unavailable/invalid."""
    if not get_settings().database_url:
        return None
    token_hash = _hash_identifier(token)
    try:
        connection = db.connect()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT user_id::text FROM sessions"
                    " WHERE token_hash = %s AND expires_at > now()",
                    (token_hash,),
                )
                row = cursor.fetchone()
                return str(row[0]) if row else None
        finally:
            connection.close()
    except Exception as exc:
        logger.debug("Could not resolve session token for rate limiting: %s", exc)
        return None


def _get_redis(connection: Redis | None) -> Redis | None:
    if connection is not None:
        return connection
    # No REDIS_URL, or ASYNC=false and Redis was not reachable at the first use: count
    # in memory instead of trying (and failing) to reach Redis on every request.
    if get_settings().redis_url == "" or store.in_memory():
        return None
    return queue.get_redis_connection()


def _memory_consume(key: str, limit: int, window_seconds: int) -> int:
    now = time.monotonic()
    with _memory_lock:
        entry = _memory_counters.get(key)
        if entry is None or now >= entry[1]:
            count = 1
            expires_at = now + window_seconds
        else:
            count = entry[0] + 1
            expires_at = entry[1]
        _memory_counters[key] = (count, expires_at)

    if count > limit:
        retry_after = max(1, math.ceil(expires_at - now))
        raise RateLimitExceeded(retry_after=retry_after)
    return count


def _memory_check(key: str, limit: int, window_seconds: int) -> int | None:
    now = time.monotonic()
    with _memory_lock:
        entry = _memory_counters.get(key)
        if entry is None:
            return None
        count, expires_at = entry
        if now >= expires_at:
            _memory_counters.pop(key, None)
            return None
    if count >= limit:
        return max(1, math.ceil(expires_at - now))
    return None


def _memory_record(key: str, window_seconds: int) -> int:
    now = time.monotonic()
    with _memory_lock:
        entry = _memory_counters.get(key)
        if entry is None or now >= entry[1]:
            count = 1
            expires_at = now + window_seconds
        else:
            count = entry[0] + 1
            expires_at = entry[1]
        _memory_counters[key] = (count, expires_at)
    return count


def _memory_delete(key: str) -> None:
    with _memory_lock:
        _memory_counters.pop(key, None)


def _redis_consume(conn: Redis, key: str, limit: int, window_seconds: int) -> int:
    count = int(conn.incr(key))
    if count == 1:
        conn.expire(key, window_seconds)
    ttl = int(conn.ttl(key))
    if ttl < 0:
        conn.expire(key, window_seconds)
        ttl = window_seconds
    if count > limit:
        raise RateLimitExceeded(retry_after=max(1, ttl))
    return count


def _redis_check(conn: Redis, key: str, limit: int, window_seconds: int) -> int | None:
    raw = conn.get(key)
    if raw is None:
        return None
    count = int(raw)
    if count < limit:
        return None
    ttl = int(conn.ttl(key))
    return max(1, ttl if ttl > 0 else window_seconds)


def _redis_record(conn: Redis, key: str, window_seconds: int) -> int:
    count = int(conn.incr(key))
    if count == 1 or int(conn.ttl(key)) < 0:
        conn.expire(key, window_seconds)
    return count


def _consume(key: str, limit: int, window_seconds: int, connection: Redis | None = None) -> int:
    try:
        conn = _get_redis(connection)
        if conn is None:
            return _memory_consume(key, limit, window_seconds)
        return _redis_consume(conn, key, limit, window_seconds)
    except RateLimitExceeded:
        raise
    except RedisError as exc:
        logger.warning("Rate-limit Redis error, using in-memory fallback: %s", exc)
        return _memory_consume(key, limit, window_seconds)


def check_analyze_rate_limit(request: Request, connection: Redis | None = None) -> None:
    """Enforces per-IP (anonymous) or higher per-account rate limits on POST /analyze."""
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return

    token = extract_bearer_token(request)
    account_id = resolve_account_id(token) if token else None
    if account_id is not None:
        key = f"{KEY_PREFIX}analyze:account:{account_id}"
        limit = settings.analyze_rate_limit_auth
    else:
        key = f"{KEY_PREFIX}analyze:ip:{get_client_ip(request)}"
        limit = settings.analyze_rate_limit_anon

    _consume(key, limit, settings.analyze_rate_limit_window_seconds, connection=connection)


def enforce_analyze_rate_limit(request: Request) -> None:
    """FastAPI dependency enforcing the POST /analyze rate limit."""
    check_analyze_rate_limit(request)


def _login_keys(email: str, ip: str) -> tuple[str, str]:
    email_hash = _hash_identifier(normalize_email(email))
    return f"{KEY_PREFIX}login:email:{email_hash}", f"{KEY_PREFIX}login:ip:{ip}"


def check_login_rate_limit(email: str, ip: str, connection: Redis | None = None) -> None:
    """Raises RateLimitExceeded if failed log-in attempts exceed per-email or per-IP limits."""
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return

    email_key, ip_key = _login_keys(email, ip)
    window = settings.login_rate_limit_window_seconds

    try:
        conn = _get_redis(connection)
    except RedisError as exc:
        logger.warning("Login rate-limit Redis connect failed, using in-memory fallback: %s", exc)
        conn = None

    if conn is not None:
        try:
            email_retry = _redis_check(conn, email_key, settings.login_rate_limit_email, window)
            ip_retry = _redis_check(conn, ip_key, settings.login_rate_limit_ip, window)
        except RedisError as exc:
            logger.warning("Login rate-limit Redis read failed, using in-memory fallback: %s", exc)
            email_retry = _memory_check(email_key, settings.login_rate_limit_email, window)
            ip_retry = _memory_check(ip_key, settings.login_rate_limit_ip, window)
    else:
        email_retry = _memory_check(email_key, settings.login_rate_limit_email, window)
        ip_retry = _memory_check(ip_key, settings.login_rate_limit_ip, window)

    retries = [retry for retry in (email_retry, ip_retry) if retry is not None]
    if retries:
        raise RateLimitExceeded(retry_after=max(retries))


def record_failed_login(email: str, ip: str, connection: Redis | None = None) -> None:
    """Records a failed log-in attempt against both the email and IP counters."""
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return

    email_key, ip_key = _login_keys(email, ip)
    window = settings.login_rate_limit_window_seconds

    try:
        conn = _get_redis(connection)
        if conn is not None:
            _redis_record(conn, email_key, window)
            _redis_record(conn, ip_key, window)
            return
    except RedisError as exc:
        logger.warning("Login rate-limit Redis write failed, using in-memory fallback: %s", exc)

    _memory_record(email_key, window)
    _memory_record(ip_key, window)


def clear_failed_login(email: str, connection: Redis | None = None) -> None:
    """Clears the per-email failed log-in counter after a successful sign-in."""
    email_key = f"{KEY_PREFIX}login:email:{_hash_identifier(normalize_email(email))}"
    try:
        conn = _get_redis(connection)
        if conn is not None:
            conn.delete(email_key)
            return
    except RedisError as exc:
        logger.warning("Login rate-limit Redis clear failed: %s", exc)
    _memory_delete(email_key)
