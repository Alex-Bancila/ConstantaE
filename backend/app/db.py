"""Postgres storage for finished analyses and their image results (owner: David).

Who stores what:
- Redis (app/workers/store.py, Marius) holds the live result the API serves, including
  pending and failed ones. It expires after RESULT_TTL_SECONDS.
- Postgres (this module) keeps a permanent copy of every finished analysis. The API does
  not read it yet. It is written by analysis.run, once per finished analysis.

Without DATABASE_URL, nothing here does anything, so mock mode and the tests need no database.
A database error is logged and never breaks the analysis.

Create the tables once with `python -m app.db`.
"""

import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from app.config import get_settings
from app.schemas import AnalysisResponse, PageData

if TYPE_CHECKING:
    from app.ai.vision.reuse import Fingerprint

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    id TEXT PRIMARY KEY,
    page_url TEXT,
    page_title TEXT,
    status TEXT NOT NULL,
    trust_score INTEGER,
    trust JSONB,
    legal JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS image_results (
    id BIGSERIAL PRIMARY KEY,
    analysis_id TEXT NOT NULL REFERENCES analyses (id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    url TEXT NOT NULL,
    ai_probability DOUBLE PRECISION NOT NULL CHECK (ai_probability BETWEEN 0 AND 1),
    signals JSONB NOT NULL DEFAULT '[]',
    UNIQUE (analysis_id, position)
);

CREATE TABLE IF NOT EXISTS image_phashes (
    id BIGSERIAL PRIMARY KEY,
    analysis_id TEXT NOT NULL,
    listing_url TEXT NOT NULL,
    seller_hash TEXT NOT NULL,
    dhash TEXT NOT NULL,
    phash TEXT NOT NULL,
    seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_image_phashes_seen_at ON image_phashes (seen_at);
"""


def connect(database_url: str | None = None) -> Any:
    """Open a connection from DATABASE_URL. Raises RuntimeError if it is not set."""
    url = database_url or get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    import psycopg

    return psycopg.connect(url)


def ensure_schema(connection: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute(SCHEMA)
    connection.commit()


def save_analysis(connection: Any, result: AnalysisResponse, page: PageData | None = None) -> None:
    """Insert or replace an analysis and its image results."""
    from psycopg.types.json import Jsonb

    trust = result.trust.model_dump(mode="json", by_alias=True) if result.trust else None
    legal = result.legal.model_dump(mode="json", by_alias=True) if result.legal else None
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO analyses (id, page_url, page_title, status, trust_score, trust, legal)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    page_url = EXCLUDED.page_url,
                    page_title = EXCLUDED.page_title,
                    status = EXCLUDED.status,
                    trust_score = EXCLUDED.trust_score,
                    trust = EXCLUDED.trust,
                    legal = EXCLUDED.legal
                """,
                (
                    result.analysis_id,
                    page.url if page else None,
                    page.title if page else None,
                    result.status.value,
                    result.trust.score if result.trust else None,
                    Jsonb(trust) if trust is not None else None,
                    Jsonb(legal) if legal is not None else None,
                ),
            )
            cursor.execute(
                "DELETE FROM image_results WHERE analysis_id = %s", (result.analysis_id,)
            )
            for position, image in enumerate(result.images):
                cursor.execute(
                    """
                    INSERT INTO image_results (analysis_id, position, url, ai_probability, signals)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        result.analysis_id,
                        position,
                        image.url,
                        image.ai_probability,
                        Jsonb(image.signals),
                    ),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


# Marketplaces whose listing URL path identifies the listing (OLX "-ID....html", eMAG
# "/pd/<code>/", Vinted "/items/<id>-...", and so on: the sites in extension/lib/adapters.ts).
# Their query strings only carry search and tracking state, so they are dropped.
PATH_IDENTIFIED_HOSTS = (
    "olx.ro",
    "emag.ro",
    "vinted.ro",
    "lajumate.ro",
    "okazii.ro",
    "publi24.ro",
    "altex.ro",
    "flanco.ro",
)

# Query parameters that never identify a listing (dropped on every other site).
_TRACKING_PARAMS = frozenset(
    {"fbclid", "gclid", "gbraid", "wbraid", "msclkid", "yclid", "mc_cid", "mc_eid", "ref", "_ga"}
)


def listing_key(url: str | None) -> str | None:
    """The listing's canonical URL, so every analysis of one listing gets the same key.

    Scheme, host (lowercase, without "www.") and path (without a trailing slash). On the
    marketplaces in PATH_IDENTIFIED_HOSTS the path identifies the listing, so the query
    is dropped. Elsewhere a shop may identify the product in the query
    (?product_id=123), so the query is kept, sorted, minus utm_* and other tracking
    parameters. The fragment is always dropped. Returns None when the URL has no host.
    """
    from urllib.parse import parse_qsl, urlencode

    if not url:
        return None
    parts = urlparse(url.strip())
    host = (parts.hostname or "").lower().removeprefix("www.")
    if not host:
        return None
    scheme = (parts.scheme or "https").lower()
    key = f"{scheme}://{host}{parts.path.rstrip('/')}"
    if any(host == domain or host.endswith(f".{domain}") for domain in PATH_IDENTIFIED_HOSTS):
        return key
    params = sorted(
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if not name.lower().startswith("utm_") and name.lower() not in _TRACKING_PARAMS
    )
    return f"{key}?{urlencode(params)}" if params else key


def seller_identity(page: PageData | None) -> str:
    """A normalised identity for the listing's seller, used to tell sellers apart.

    The seller CUI (unique per company, without the "RO" prefix), else the seller name
    (lowercase, single spaces), else the page host. Never stored as is: see seller_hash.
    """
    from app.services.trust import normalize_cui

    if page is None:
        return "unknown"
    if page.seller and page.seller.cui and page.seller.cui.strip():
        raw = page.seller.cui
        return f"cui:{normalize_cui(raw) or ' '.join(raw.split()).upper()}"
    if page.seller and page.seller.name and page.seller.name.strip():
        return f"name:{' '.join(page.seller.name.split()).lower()}"
    host = urlparse(page.url).hostname if page.url else None
    return f"host:{host.lower()}" if host else "unknown"


_warned_unkeyed_seller_hash = False


def seller_hash(identity: str) -> str:
    """Keyed hash of a seller identity, so seller names are never stored in clear.

    HMAC-SHA256 with SELLER_HASH_SECRET. Equal identities still give equal hashes, which
    is all the reuse check needs. Without the secret it falls back to a plain SHA-256,
    which someone holding the database could reverse for common names by guessing, so
    a public server must set SELLER_HASH_SECRET.
    """
    import hashlib
    import hmac

    global _warned_unkeyed_seller_hash

    secret = get_settings().seller_hash_secret
    data = identity.encode("utf-8")
    if secret:
        return hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()
    if not _warned_unkeyed_seller_hash:
        logger.warning("SELLER_HASH_SECRET is not set: seller hashes are unkeyed SHA-256")
        _warned_unkeyed_seller_hash = True
    return hashlib.sha256(data).hexdigest()


def find_photo_reuse(
    connection: Any,
    fingerprints: list["Fingerprint"],
    listing: str,
    seller: str,
    retention_days: int,
) -> list[int]:
    """For each fingerprint, count the other listings, by other sellers, with that photo.

    One query per analysis: it loads the recent fingerprints stored by every analysis of
    another listing whose seller hash differs from `seller`, compares them in Python
    (Postgres cannot index Hamming distance), and counts distinct listing URLs. Rows are
    append-only, so a listing analysed many times still counts once.
    """
    from app.ai.vision.reuse import Fingerprint, is_match

    if not fingerprints:
        return []
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT DISTINCT listing_url, dhash, phash FROM image_phashes
            WHERE seller_hash <> %s
              AND listing_url <> %s
              AND seen_at >= now() - make_interval(days => %s)
            """,
            (seller, listing, retention_days),
        )
        rows = cursor.fetchall()
    stored = [(url, Fingerprint(dhash=d, phash=p)) for url, d, p in rows]
    return [
        len({url for url, other in stored if is_match(fingerprint, other)})
        for fingerprint in fingerprints
    ]


def save_photo_fingerprints(
    connection: Any,
    analysis_id: str,
    fingerprints: list["Fingerprint"],
    listing: str,
    seller: str,
    retention_days: int,
) -> None:
    """Append this analysis's fingerprints and drop rows past the retention limit.

    Rows are keyed by the server-side analysis_id and never deleted or replaced by a
    later submission: the listing URL and seller come from the client, so letting one
    submission remove another's rows would let anyone hide a reused photo by posting
    the listing's URL with other images. The only delete is by age.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM image_phashes WHERE seen_at < now() - make_interval(days => %s)",
                (retention_days,),
            )
            for fingerprint in fingerprints:
                cursor.execute(
                    """
                    INSERT INTO image_phashes (analysis_id, listing_url, seller_hash, dhash, phash)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (analysis_id, listing, seller, fingerprint.dhash, fingerprint.phash),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def record(result: AnalysisResponse, page: PageData | None = None) -> None:
    """Save a finished analysis if DATABASE_URL is set. Never raises."""
    if not get_settings().database_url:
        return
    try:
        connection = connect()
        try:
            save_analysis(connection, result, page)
        finally:
            connection.close()
    except Exception as error:
        logger.warning("Could not save analysis %s to Postgres: %s", result.analysis_id, error)


def migrate(database_url: str | None = None, revision: str = "head") -> None:
    """Apply Alembic database migrations up to ``revision``."""
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    url = database_url or get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL is not set")

    backend_dir = Path(__file__).resolve().parents[1]
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "migrations"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, revision)


def main() -> None:
    migrate()
    print("Database migrations applied.")


if __name__ == "__main__":
    main()
