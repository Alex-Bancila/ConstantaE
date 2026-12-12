"""Cache for AI image detection results (owner: Marius).

Stores ImageResult objects in Redis when ASYNC=true, keyed by AI_MODE, the detector
version, and the SHA-256 hash of the image URL. Prevents re-running slow vision models
for images that have already been analysed, and keeps mock and real results separate.
With ASYNC=false (and no explicit connection), caching is switched off so the API runs
without Redis.
"""

import hashlib
from collections.abc import Callable
from typing import Final

from redis import Redis

from app.config import get_settings
from app.schemas import ImageResult
from app.workers.queue import get_redis_connection as _get_default_connection

KEY_PREFIX: Final[str] = "image:"
DEFAULT_CACHE_TTL_SECONDS: Final[int] = 7 * 24 * 60 * 60  # 7 days
DETECTOR_VERSION: Final[str] = "1"


def get_redis_connection() -> Redis:
    """Returns a Redis connection for the image cache."""
    return _get_default_connection()


def _is_enabled(connection: Redis | None) -> bool:
    return connection is not None or get_settings().async_jobs


def get_detector_version() -> str:
    """Returns the detector version identifier included in image cache keys."""
    from app.ai.vision import detector

    version = getattr(detector, "DETECTOR_VERSION", None)
    if version is not None:
        return str(version)
    return f"{detector.MODEL_ID}:{DETECTOR_VERSION}"


def hash_url(image_url: str) -> str:
    """Computes a SHA-256 hash of the image URL."""
    return hashlib.sha256(image_url.strip().encode("utf-8")).hexdigest()


def make_cache_key(
    image_url: str,
    ai_mode: str | None = None,
    detector_version: str | None = None,
) -> str:
    """Constructs the Redis key for an image URL, AI_MODE, and detector version."""
    mode = ai_mode if ai_mode is not None else get_settings().ai_mode
    version = detector_version if detector_version is not None else get_detector_version()
    return f"{KEY_PREFIX}{mode}:{version}:{hash_url(image_url)}"


def get(image_url: str, connection: Redis | None = None) -> ImageResult | None:
    """Retrieves a cached ImageResult for the URL, or None if disabled, missing, or expired."""
    if not _is_enabled(connection):
        return None
    conn = connection or get_redis_connection()
    key = make_cache_key(image_url)
    data = conn.get(key)
    if data is None:
        return None
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return ImageResult.model_validate_json(data)


def set(
    image_url: str,
    result: ImageResult,
    ttl: int | None = None,
    connection: Redis | None = None,
) -> None:
    """Stores an ImageResult in Redis with a configurable TTL when caching is enabled."""
    if not _is_enabled(connection):
        return
    conn = connection or get_redis_connection()
    if ttl is None:
        ttl = get_settings().image_cache_ttl_seconds
    key = make_cache_key(image_url)
    conn.set(key, result.model_dump_json(), ex=ttl)


def get_ttl(image_url: str, connection: Redis | None = None) -> int:
    """Returns the remaining TTL in seconds for an image cache entry."""
    if not _is_enabled(connection):
        return -2
    conn = connection or get_redis_connection()
    key = make_cache_key(image_url)
    return conn.ttl(key)


def delete(image_url: str, connection: Redis | None = None) -> bool:
    """Deletes an image cache entry."""
    if not _is_enabled(connection):
        return False
    conn = connection or get_redis_connection()
    key = make_cache_key(image_url)
    return bool(conn.delete(key))


def detect_with_cache(
    image_url: str,
    detector: Callable[[str], ImageResult] | None = None,
    ttl: int | None = None,
    connection: Redis | None = None,
    should_cache: Callable[[ImageResult], bool] | None = None,
) -> ImageResult:
    """Returns the cached ImageResult or runs the detector and caches the result.

    With ASYNC=false and no explicit connection, caching is skipped so Redis is not
    needed. `should_cache` can veto caching a result, e.g. a failed download that should
    be retried on the next analysis instead of being served for days.
    """
    enabled = _is_enabled(connection)
    if enabled:
        cached = get(image_url, connection=connection)
        if cached is not None:
            return cached

    if detector is None:
        from app.ai.vision import detect as default_detect

        detector = default_detect

    result = detector(image_url)
    if enabled and (should_cache is None or should_cache(result)):
        set(image_url, result, ttl=ttl, connection=connection)
    return result
