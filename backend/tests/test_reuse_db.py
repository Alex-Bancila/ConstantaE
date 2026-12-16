"""Tests for the photo-reuse Postgres store (issue #104)."""

import hashlib
import os
import uuid

import pytest

from app import db
from app.ai.vision.reuse import Fingerprint
from app.config import get_settings
from app.schemas import PageData, Seller

PHOTO = Fingerprint(dhash="a0c25020080a0200", phash="d1b3c5e7f9010305")
# 2 bits off on each hash: a recompressed copy of PHOTO.
PHOTO_COPY = Fingerprint(dhash="a0c25020080a0203", phash="d1b3c5e7f9010306")
OTHER_PHOTO = Fingerprint(dhash="5f3dafdff7f5fdff", phash="2e4c3a1806fefcfa")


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

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


@pytest.mark.parametrize(
    "url",
    [
        "https://www.olx.ro/d/oferta/iphone-13-IDabc.html",
        "https://www.olx.ro/d/oferta/iphone-13-IDabc.html?reason=search&page=2",
        "https://www.olx.ro/d/oferta/iphone-13-IDabc.html#photos",
        "HTTPS://WWW.OLX.RO/d/oferta/iphone-13-IDabc.html/",
        "https://olx.ro/d/oferta/iphone-13-IDabc.html",
    ],
)
def test_listing_key_drops_query_fragment_and_case(url):
    assert db.listing_key(url) == "https://olx.ro/d/oferta/iphone-13-IDabc.html"


def test_listing_key_keeps_different_listings_apart():
    assert db.listing_key("https://olx.ro/a") != db.listing_key("https://olx.ro/b")
    assert db.listing_key("https://olx.ro/a") != db.listing_key("https://okazii.ro/a")


def test_listing_key_needs_a_host():
    assert db.listing_key("") is None
    assert db.listing_key(None) is None
    assert db.listing_key("not a url") is None


def test_seller_identity_prefers_cui_then_name_then_host():
    page = PageData(url="https://a.ro", seller=Seller(cui="RO 2864518", name="X"))
    assert db.seller_identity(page) == "cui:2864518"
    page = PageData(url="https://a.ro", seller=Seller(name="  Ion   POPESCU "))
    assert db.seller_identity(page) == "name:ion popescu"
    assert db.seller_identity(PageData(url="https://Shop.example.RO/p")) == "host:shop.example.ro"


def test_seller_identity_normalises_the_cui():
    forms = ["RO2864518", "2864518", "RO 2864518", "ro2864518"]
    identities = {
        db.seller_identity(PageData(url="https://a.ro", seller=Seller(cui=c))) for c in forms
    }
    assert identities == {"cui:2864518"}


def test_seller_identity_unknown_without_identity():
    assert db.seller_identity(None) == "unknown"
    assert db.seller_identity(PageData(url="")) == "unknown"


def test_seller_hash_is_a_keyed_hmac(monkeypatch):
    monkeypatch.setenv("SELLER_HASH_SECRET", "test-secret-one")
    get_settings.cache_clear()
    first = db.seller_hash("name:ion popescu")
    assert first == db.seller_hash("name:ion popescu")
    assert first != db.seller_hash("name:maria ionescu")
    assert "popescu" not in first
    assert first != hashlib.sha256(b"name:ion popescu").hexdigest()

    monkeypatch.setenv("SELLER_HASH_SECRET", "test-secret-two")
    get_settings.cache_clear()
    assert db.seller_hash("name:ion popescu") != first


def test_seller_hash_without_a_secret_is_plain_sha256(monkeypatch):
    monkeypatch.delenv("SELLER_HASH_SECRET", raising=False)
    get_settings.cache_clear()
    assert db.seller_hash("cui:2864518") == hashlib.sha256(b"cui:2864518").hexdigest()


def test_save_photo_fingerprints_expires_old_rows_then_replaces_the_listing():
    connection = FetchConnection()

    db.save_photo_fingerprints(connection, [PHOTO, OTHER_PHOTO], "https://x.ro/p", "seller1", 90)

    queries = connection.cursor_instance.queries
    assert queries[0] == (
        "DELETE FROM image_phashes WHERE seen_at < now() - make_interval(days => %s)",
        (90,),
    )
    assert queries[1] == ("DELETE FROM image_phashes WHERE listing_url = %s", ("https://x.ro/p",))
    inserts = [q[1] for q in queries if q[0].startswith("INSERT INTO image_phashes")]
    assert inserts == [
        ("https://x.ro/p", "seller1", PHOTO.dhash, PHOTO.phash),
        ("https://x.ro/p", "seller1", OTHER_PHOTO.dhash, OTHER_PHOTO.phash),
    ]
    assert connection.commits == 1


def test_find_photo_reuse_counts_distinct_listings_per_photo():
    rows = [
        [
            ("https://a.ro/1", PHOTO.dhash, PHOTO.phash),
            ("https://a.ro/1", PHOTO_COPY.dhash, PHOTO_COPY.phash),  # same listing: once
            ("https://b.ro/2", PHOTO_COPY.dhash, PHOTO_COPY.phash),  # a copy elsewhere
            ("https://c.ro/3", OTHER_PHOTO.dhash, OTHER_PHOTO.phash),
        ]
    ]
    connection = FetchConnection(fetch_results=rows)

    counts = db.find_photo_reuse(
        connection, [PHOTO, OTHER_PHOTO], "https://me.ro/p", "my-seller", 90
    )

    assert counts == [2, 1]
    ((query, params),) = connection.cursor_instance.queries  # one query per analysis
    assert "seller_hash <> %s" in query
    assert "listing_url <> %s" in query
    assert "seen_at >= now() - make_interval(days => %s)" in query
    assert params == ("my-seller", "https://me.ro/p", 90)


def test_find_photo_reuse_without_photos_makes_no_query():
    connection = FetchConnection()
    assert db.find_photo_reuse(connection, [], "https://me.ro/p", "me", 90) == []
    assert connection.cursor_instance.queries == []


# Runs against a real Postgres. Set TEST_DATABASE_URL to run it; it is skipped otherwise.
@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_reuse_counts_listings_in_a_real_database():
    url = os.environ["TEST_DATABASE_URL"]
    db.migrate(url)
    run = uuid.uuid4().hex[:8]
    listing_a = f"https://seller-a-{run}.ro/listing"
    listing_b = f"https://seller-b-{run}.ro/listing"
    listing_b2 = f"https://seller-b-{run}.ro/other-listing"
    connection = db.connect(url)
    try:
        # Seller B's one listing analysed four times: still one listing.
        for _ in range(4):
            db.save_photo_fingerprints(connection, [PHOTO], listing_b, "seller-b", 90)
        assert db.find_photo_reuse(connection, [PHOTO_COPY], listing_a, "seller-a", 90) == [1]

        # The same seller's own photos are not reuse; neither is the same listing.
        assert db.find_photo_reuse(connection, [PHOTO], listing_b2, "seller-b", 90) == [0]
        assert db.find_photo_reuse(connection, [PHOTO], listing_b, "seller-x", 90) == [0]

        # A second listing by seller B with the same photo: two other listings.
        db.save_photo_fingerprints(connection, [PHOTO], listing_b2, "seller-b", 90)
        assert db.find_photo_reuse(connection, [PHOTO], listing_a, "seller-a", 90) == [2]

        # Re-analysing a listing replaces its rows: B's first listing no longer has it.
        db.save_photo_fingerprints(connection, [OTHER_PHOTO], listing_b, "seller-b", 90)
        assert db.find_photo_reuse(connection, [PHOTO], listing_a, "seller-a", 90) == [1]

        # Rows past the retention limit are not matched, and the next save deletes them.
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE image_phashes SET seen_at = now() - interval '100 days'"
                " WHERE listing_url = %s",
                (listing_b2,),
            )
        connection.commit()
        assert db.find_photo_reuse(connection, [PHOTO], listing_a, "seller-a", 90) == [0]
        db.save_photo_fingerprints(connection, [PHOTO], listing_a, "seller-a", 90)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM image_phashes WHERE listing_url = %s", (listing_b2,)
            )
            assert cursor.fetchone() == (0,)
    finally:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM image_phashes WHERE listing_url = ANY(%s)",
                ([listing_a, listing_b, listing_b2],),
            )
        connection.commit()
        connection.close()
