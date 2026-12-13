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
from typing import Any
from urllib.parse import urlparse

from app.config import get_settings
from app.schemas import AnalysisResponse, PageData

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
    analysis_id TEXT NOT NULL REFERENCES analyses (id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    phash TEXT NOT NULL,
    seller_key TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_image_phashes_seller_key ON image_phashes (seller_key);
CREATE INDEX IF NOT EXISTS ix_image_phashes_analysis_id ON image_phashes (analysis_id);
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


def seller_key(page: PageData | None) -> str:
    """A stable identity for the listing's seller, used to tell sellers apart (issue #104).

    Prefers the seller CUI (unique per company), then the seller name, then the page host.
    An empty page gives "unknown", which never matches another seller.
    """
    if page is None:
        return "unknown"
    if page.seller and page.seller.cui:
        return f"cui:{page.seller.cui.strip().lower()}"
    if page.seller and page.seller.name:
        return f"name:{page.seller.name.strip().lower()}"
    host = urlparse(page.url).hostname if page.url else None
    return f"host:{host.lower()}" if host else "unknown"


def save_image_phashes(
    connection: Any,
    analysis_id: str,
    entries: list[tuple[str, str]],
    seller: str,
) -> None:
    """Store the perceptual hash of each analysed image (issue #104).

    `entries` is (url, phash) per image. Re-inserting the same analysis first clears its
    old rows, so a re-run does not pile up duplicate hashes for one listing.
    """
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM image_phashes WHERE analysis_id = %s", (analysis_id,))
        for url, phash in entries:
            cursor.execute(
                """
                INSERT INTO image_phashes (analysis_id, url, phash, seller_key)
                VALUES (%s, %s, %s, %s)
                """,
                (analysis_id, url, phash, seller),
            )
    connection.commit()


def count_reuse_by_other_sellers(
    connection: Any,
    phash: str,
    seller: str,
    max_distance: int,
    exclude_analysis_id: str | None = None,
) -> int:
    """Count distinct earlier listings by *other* sellers whose photo matches `phash`.

    "Matches" means a Hamming distance within `max_distance` between the stored dHash and
    `phash`. Postgres can't index arbitrary Hamming distance, so candidate rows from other
    sellers are fetched and compared in Python; the seller_key filter keeps the scan small.
    A listing is counted once even if several of its photos match.
    """
    from app.ai.vision.reuse import hamming_distance

    params: list[Any] = [seller]
    query = "SELECT analysis_id, phash FROM image_phashes WHERE seller_key <> %s"
    if exclude_analysis_id is not None:
        query += " AND analysis_id <> %s"
        params.append(exclude_analysis_id)

    matched: set[str] = set()
    with connection.cursor() as cursor:
        cursor.execute(query, tuple(params))
        for other_analysis_id, stored in cursor.fetchall():
            if hamming_distance(phash, stored) <= max_distance:
                matched.add(other_analysis_id)
    return len(matched)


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
