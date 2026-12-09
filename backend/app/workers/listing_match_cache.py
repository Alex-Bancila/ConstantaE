"""Redis cache for listing-match photo verdicts (issue #103).

Stores one PhotoVerdict per key (image hash + title hash, built by
app.ai.vision.listing_match.cache_key). Keeping it separate from the detector image
cache lets a photo's AI score and its listing-match verdict expire independently.
"""

from __future__ import annotations

import json

from redis import Redis

from app.ai.vision.listing_match import PhotoVerdict
from app.config import get_settings
from app.workers.queue import get_redis_connection as _get_default_connection


def get_redis_connection() -> Redis:
    return _get_default_connection()


def get(key: str, connection: Redis | None = None) -> PhotoVerdict | None:
    conn = connection or get_redis_connection()
    data = conn.get(key)
    if data is None:
        return None
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    payload = json.loads(data)
    return PhotoVerdict(
        matches_title=bool(payload["matchesTitle"]),
        is_stock_or_catalogue=bool(payload["isStockOrCatalogue"]),
    )


def set(key: str, verdict: PhotoVerdict, connection: Redis | None = None) -> None:
    conn = connection or get_redis_connection()
    ttl = get_settings().image_cache_ttl_seconds
    payload = json.dumps(
        {"matchesTitle": verdict.matches_title, "isStockOrCatalogue": verdict.is_stock_or_catalogue}
    )
    conn.set(key, payload, ex=ttl)
