"""Keeps finished analyses so the API and worker share results (owner: Marius).

Results live in Redis, survive API restarts and expire after a set time (default:
24 hours). With ASYNC=false the API can also run without Redis: if REDIS_URL is empty
or Redis does not answer when the store is first used, results are kept in this
process's memory instead (same expiry, lost on restart) and the image cache is off.
ASYNC=true always uses Redis, because the worker reads and writes it too.
"""

import json
import logging
import threading
import time
from typing import Final

from redis import Redis, RedisError

from app.config import get_settings
from app.schemas import AnalysisResponse
from app.workers.queue import get_redis_connection as _get_default_connection

logger = logging.getLogger(__name__)

KEY_PREFIX: Final[str] = "analysis:"
PAGE_KEY_PREFIX: Final[str] = "analysis-page:"
DEFAULT_TTL_SECONDS: Final[int] = 24 * 60 * 60  # 24 hours
# Upper bound for the in-memory store; the oldest entries go first.
MEMORY_MAX_ENTRIES: Final[int] = 10_000


class _MemoryStore:
    """A small thread-safe key/value store with expiry, for running without Redis."""

    def __init__(self, max_entries: int = MEMORY_MAX_ENTRIES) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, tuple[str, float]] = {}
        self._max_entries = max_entries

    def set(self, key: str, value: str, ttl: int) -> None:
        now = time.monotonic()
        with self._lock:
            self._data.pop(key, None)
            if len(self._data) >= self._max_entries:
                self._drop_expired(now)
            while len(self._data) >= self._max_entries:
                self._data.pop(next(iter(self._data)))
            self._data[key] = (value, now + ttl)

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._live_entry(key, time.monotonic())
            return entry[0] if entry else None

    def expire(self, key: str, ttl: int) -> None:
        now = time.monotonic()
        with self._lock:
            entry = self._live_entry(key, now)
            if entry is not None:
                self._data[key] = (entry[0], now + ttl)

    def ttl(self, key: str) -> int:
        """Seconds left, or -2 if the key is missing (like Redis TTL)."""
        now = time.monotonic()
        with self._lock:
            entry = self._live_entry(key, now)
            return -2 if entry is None else int(entry[1] - now + 0.5)

    def delete(self, key: str) -> bool:
        with self._lock:
            return self._data.pop(key, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def _live_entry(self, key: str, now: float) -> tuple[str, float] | None:
        entry = self._data.get(key)
        if entry is not None and entry[1] <= now:
            del self._data[key]
            return None
        return entry

    def _drop_expired(self, now: float) -> None:
        for key in [key for key, (_, expires) in self._data.items() if expires <= now]:
            del self._data[key]


_memory = _MemoryStore()
_choice_lock = threading.Lock()
_use_memory: bool | None = None


def get_redis_connection() -> Redis:
    """Returns a Redis connection for the result store."""
    return _get_default_connection()


def in_memory() -> bool:
    """True if results are kept in memory instead of Redis (only with ASYNC=false).

    The choice is made once per process, at the first use, so results are never split
    between Redis and memory. Start Redis before the API to use it.
    """
    global _use_memory
    if get_settings().async_jobs:
        return False
    if _use_memory is None:
        with _choice_lock:
            if _use_memory is None:
                _use_memory = _redis_missing()
    return _use_memory


def _redis_missing() -> bool:
    if get_settings().redis_url == "":
        logger.info("REDIS_URL is empty: results are kept in memory, image cache is off")
        return True
    try:
        get_redis_connection().ping()
    except (RedisError, OSError) as error:
        logger.warning(
            "Redis is not reachable (%s): with ASYNC=false results are kept in memory "
            "until the API restarts, and the image cache is off",
            error,
        )
        return True
    return False


def reset() -> None:
    """Forgets the Redis-or-memory choice and the in-memory results (used by tests)."""
    global _use_memory
    with _choice_lock:
        _use_memory = None
    _memory.clear()


def _use_memory_for(connection: Redis | None) -> bool:
    return connection is None and in_memory()


def _make_key(analysis_id: str) -> str:
    return f"{KEY_PREFIX}{analysis_id}"


def _make_page_key(analysis_id: str) -> str:
    return f"{PAGE_KEY_PREFIX}{analysis_id}"


def _decode(data: bytes | str) -> str:
    return data.decode("utf-8") if isinstance(data, bytes) else data


def save(
    result: AnalysisResponse,
    ttl: int | None = None,
    connection: Redis | None = None,
) -> None:
    """Saves an analysis response with an expiration TTL."""
    if ttl is None:
        ttl = get_settings().result_ttl_seconds
    key = _make_key(result.analysis_id)
    page_key = _make_page_key(result.analysis_id)
    if _use_memory_for(connection):
        _memory.set(key, result.model_dump_json(), ttl)
        _memory.expire(page_key, ttl)
        return
    conn = connection or get_redis_connection()
    conn.set(key, result.model_dump_json(), ex=ttl)
    conn.expire(page_key, ttl)


def load(analysis_id: str, connection: Redis | None = None) -> AnalysisResponse | None:
    """Loads an analysis response by ID, or None if expired/not found."""
    key = _make_key(analysis_id)
    if _use_memory_for(connection):
        data = _memory.get(key)
    else:
        data = (connection or get_redis_connection()).get(key)
    if data is None:
        return None
    return AnalysisResponse.model_validate_json(_decode(data))


def save_page(
    analysis_id: str,
    meta: dict[str, str | None],
    ttl: int | None = None,
    connection: Redis | None = None,
) -> None:
    """Saves the URL, title and site for an analysis with the result's TTL."""
    if ttl is None:
        ttl = get_settings().result_ttl_seconds
    if _use_memory_for(connection):
        _memory.set(_make_page_key(analysis_id), json.dumps(meta), ttl)
        return
    conn = connection or get_redis_connection()
    conn.set(_make_page_key(analysis_id), json.dumps(meta), ex=ttl)


def load_page(analysis_id: str, connection: Redis | None = None) -> dict[str, str | None] | None:
    """Loads saved page metadata, or None if it is expired or missing."""
    if _use_memory_for(connection):
        data = _memory.get(_make_page_key(analysis_id))
    else:
        data = (connection or get_redis_connection()).get(_make_page_key(analysis_id))
    if data is None:
        return None
    value = json.loads(_decode(data))
    return value if isinstance(value, dict) else None


def get_ttl(analysis_id: str, connection: Redis | None = None) -> int:
    """Returns the remaining TTL in seconds for an analysis (-2 if it is missing)."""
    key = _make_key(analysis_id)
    if _use_memory_for(connection):
        return _memory.ttl(key)
    conn = connection or get_redis_connection()
    return conn.ttl(key)


def delete(analysis_id: str, connection: Redis | None = None) -> bool:
    """Deletes an analysis and its page metadata."""
    if _use_memory_for(connection):
        deleted = _memory.delete(_make_key(analysis_id))
        _memory.delete(_make_page_key(analysis_id))
        return deleted
    conn = connection or get_redis_connection()
    deleted = bool(conn.delete(_make_key(analysis_id)))
    conn.delete(_make_page_key(analysis_id))
    return deleted
