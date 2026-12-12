"""Keeps finished analyses in Redis (ASYNC=true) or in memory (ASYNC=false) (owner: Marius).

With ASYNC=true, results are stored in Redis so the API and worker share them and they
survive API restarts. With ASYNC=false, results are kept in memory with the same TTL
semantics so the API works without Redis running.
"""

import math
import threading
import time
from typing import Final

from redis import Redis

from app.config import get_settings
from app.schemas import AnalysisResponse
from app.workers.queue import get_redis_connection as _get_default_connection

KEY_PREFIX: Final[str] = "analysis:"
DEFAULT_TTL_SECONDS: Final[int] = 24 * 60 * 60  # 24 hours

_memory_lock = threading.Lock()
_memory_store: dict[str, tuple[str, float]] = {}


def get_redis_connection() -> Redis:
    """Returns a Redis connection for the result store."""
    return _get_default_connection()


def _make_key(analysis_id: str) -> str:
    return f"{KEY_PREFIX}{analysis_id}"


def _use_memory(connection: Redis | None) -> bool:
    return connection is None and not get_settings().async_jobs


def _prune_expired(now: float) -> None:
    expired = [key for key, (_, expires_at) in _memory_store.items() if now >= expires_at]
    for key in expired:
        _memory_store.pop(key, None)


def clear() -> None:
    """Clears the in-memory result store."""
    with _memory_lock:
        _memory_store.clear()


def save(
    result: AnalysisResponse,
    ttl: int | None = None,
    connection: Redis | None = None,
) -> None:
    """Saves an analysis response to the store with an expiration TTL."""
    if ttl is None:
        ttl = get_settings().result_ttl_seconds
    payload = result.model_dump_json()

    if _use_memory(connection):
        now = time.monotonic()
        with _memory_lock:
            _prune_expired(now)
            if ttl <= 0:
                _memory_store.pop(result.analysis_id, None)
            else:
                _memory_store[result.analysis_id] = (payload, now + ttl)
        return

    conn = connection or get_redis_connection()
    key = _make_key(result.analysis_id)
    conn.set(key, payload, ex=ttl)


def load(analysis_id: str, connection: Redis | None = None) -> AnalysisResponse | None:
    """Loads an analysis response by ID, or None if expired/not found."""
    if _use_memory(connection):
        now = time.monotonic()
        with _memory_lock:
            entry = _memory_store.get(analysis_id)
            if entry is None:
                return None
            data, expires_at = entry
            if now >= expires_at:
                _memory_store.pop(analysis_id, None)
                return None
        return AnalysisResponse.model_validate_json(data)

    conn = connection or get_redis_connection()
    key = _make_key(analysis_id)
    data = conn.get(key)
    if data is None:
        return None
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return AnalysisResponse.model_validate_json(data)


def get_ttl(analysis_id: str, connection: Redis | None = None) -> int:
    """Returns the remaining TTL in seconds for an analysis in the store."""
    if _use_memory(connection):
        now = time.monotonic()
        with _memory_lock:
            entry = _memory_store.get(analysis_id)
            if entry is None:
                return -2
            _, expires_at = entry
            remaining = expires_at - now
            if remaining <= 0:
                _memory_store.pop(analysis_id, None)
                return -2
            return math.ceil(remaining)

    conn = connection or get_redis_connection()
    key = _make_key(analysis_id)
    return conn.ttl(key)


def delete(analysis_id: str, connection: Redis | None = None) -> bool:
    """Deletes an analysis from the store."""
    if _use_memory(connection):
        now = time.monotonic()
        with _memory_lock:
            entry = _memory_store.pop(analysis_id, None)
            if entry is None:
                return False
            _, expires_at = entry
            return now < expires_at

    conn = connection or get_redis_connection()
    key = _make_key(analysis_id)
    return bool(conn.delete(key))
