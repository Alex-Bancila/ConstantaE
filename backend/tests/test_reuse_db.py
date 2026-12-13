"""Tests for the photo-reuse Postgres store (issue #104)."""

import os

import pytest

from app import db
from app.ai.vision import reuse
from app.schemas import PageData, Seller


class FetchCursor:
    """A fake cursor that records queries and replays canned fetchall rows in order."""

    def __init__(self, fetch_results: list[list[tuple]] | None = None) -> None:
        self.queries: list[tuple[str, tuple | None]] = []
        self._fetch_results = list(fetch_results or [])

    def __enter__(self) -> "FetchCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, query: str, params: tuple | None = None) -> None:
        self.queries.append((" ".join(query.split()), params))

    def fetchall(self) -> list[tuple]:
        return self._fetch_results.pop(0) if self._fetch_results else []


class FetchConnection:
    def __init__(self, fetch_results: list[list[tuple]] | None = None) -> None:
        self.cursor_instance = FetchCursor(fetch_results)
        self.commits = 0

    def cursor(self) -> FetchCursor:
        return self.cursor_instance

    def commit(self) -> None:
        self.commits += 1

    def close(self) -> None:
        pass


def test_seller_key_prefers_cui_then_name_then_host():
    assert db.seller_key(PageData(url="https://a.ro", seller=Seller(cui="RO123", name="X"))) == (
        "cui:ro123"
    )
    assert db.seller_key(PageData(url="https://a.ro", seller=Seller(name="  Acme SRL "))) == (
        "name:acme srl"
    )
    assert db.seller_key(PageData(url="https://Shop.example.RO/p")) == "host:shop.example.ro"


def test_seller_key_unknown_without_identity():
    assert db.seller_key(None) == "unknown"
    assert db.seller_key(PageData(url="")) == "unknown"


def test_save_image_phashes_clears_then_inserts():
    connection = FetchConnection()

    db.save_image_phashes(
        connection,
        "analysis1",
        [("https://x.ro/1.jpg", "aaaa"), ("https://x.ro/2.jpg", "bbbb")],
        "cui:ro1",
    )

    queries = connection.cursor_instance.queries
    assert queries[0][0].startswith("DELETE FROM image_phashes WHERE analysis_id")
    assert queries[0][1] == ("analysis1",)
    inserts = [q for q in queries if q[0].startswith("INSERT INTO image_phashes")]
    assert [q[1] for q in inserts] == [
        ("analysis1", "https://x.ro/1.jpg", "aaaa", "cui:ro1"),
        ("analysis1", "https://x.ro/2.jpg", "bbbb", "cui:ro1"),
    ]
    assert connection.commits == 1


def test_count_reuse_filters_other_sellers_and_dedups_by_listing():
    target = "0000000000000000"
    rows = [
        [
            ("listingA", target),  # exact match, other seller
            ("listingA", "0000000000000001"),  # same listing again -> counted once
            ("listingB", "000000000000000f"),  # 4 bits off, within threshold
            ("listingC", "ffffffffffffffff"),  # far off -> not a match
        ]
    ]
    connection = FetchConnection(fetch_results=rows)

    count = db.count_reuse_by_other_sellers(
        connection, target, "cui:me", reuse.MATCH_MAX_DISTANCE
    )

    assert count == 2  # listingA and listingB
    query, params = connection.cursor_instance.queries[0]
    assert "seller_key <> %s" in query
    assert params == ("cui:me",)


def test_count_reuse_excludes_the_current_analysis():
    connection = FetchConnection(fetch_results=[[]])

    db.count_reuse_by_other_sellers(
        connection, "0" * 16, "cui:me", reuse.MATCH_MAX_DISTANCE, exclude_analysis_id="self"
    )

    query, params = connection.cursor_instance.queries[0]
    assert "analysis_id <> %s" in query
    assert params == ("cui:me", "self")


# Runs against a real Postgres. Set TEST_DATABASE_URL to run it; it is skipped otherwise.
@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_reuse_round_trip_in_a_real_database():
    from app.schemas import AnalysisResponse, AnalysisStatus

    url = os.environ["TEST_DATABASE_URL"]
    db.migrate(url)
    connection = db.connect(url)
    try:
        # Two analyses rows are needed because image_phashes has an FK to analyses.
        for aid in ("seller_one", "seller_two"):
            db.save_analysis(
                connection,
                AnalysisResponse(analysis_id=aid, status=AnalysisStatus.DONE),
                PageData(url=f"https://{aid}.ro/p"),
            )
        shared = "a0c25020080a0200"
        db.save_image_phashes(connection, "seller_one", [("u1", shared)], "cui:one")

        # Same photo, different seller -> one other listing.
        assert (
            db.count_reuse_by_other_sellers(connection, shared, "cui:two", reuse.MATCH_MAX_DISTANCE)
            == 1
        )
        # Same photo, same seller -> not counted.
        assert (
            db.count_reuse_by_other_sellers(connection, shared, "cui:one", reuse.MATCH_MAX_DISTANCE)
            == 0
        )
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM analyses WHERE id IN ('seller_one','seller_two')")
            cursor.execute("SELECT count(*) FROM image_phashes WHERE analysis_id='seller_one'")
            assert cursor.fetchone() == (0,)  # FK cascade removed the hashes
        connection.commit()
    finally:
        connection.close()
