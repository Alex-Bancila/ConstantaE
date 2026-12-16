"""An analysis keeps going when one of its parts fails (issue #15)."""

import logging
import os
import threading
import uuid

import pytest
from rq.worker import SimpleWorker

from app import db
from app.ai.vision.detector import DOWNLOAD_FAILED_SIGNAL, INVALID_IMAGE_SIGNAL
from app.config import REPO_ROOT, get_settings
from app.schemas import ImageResult, LegalReport, PageData
from app.services import analysis


def _raise(*args, **kwargs):
    raise RuntimeError("boom")


def _detector_failing_on(bad_url: str):
    def detect(url: str) -> ImageResult:
        if url == bad_url:
            raise RuntimeError("model crashed")
        return ImageResult(url=url, ai_probability=0.42, signals=["ok"])

    return detect


def test_one_failing_image_does_not_break_the_others(client, monkeypatch, example_page):
    monkeypatch.setattr("app.ai.vision.detect", _detector_failing_on(example_page["images"][0]))

    response = client.post("/analyze", json=example_page)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "done"
    assert [image["url"] for image in body["images"]] == example_page["images"]
    broken, healthy = body["images"]
    assert broken["aiProbability"] == 0.0
    assert broken["signals"] == ["Image analysis failed: RuntimeError"]
    assert healthy["aiProbability"] == 0.42
    assert body["trust"] is not None
    assert body["legal"] is not None


def test_failing_legal_report_still_returns_images_and_trust(client, monkeypatch, example_page):
    monkeypatch.setattr(analysis, "generate_report", _raise)

    response = client.post("/analyze", json=example_page)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "done"
    assert body["legal"] is None
    assert len(body["images"]) == len(example_page["images"])
    assert body["trust"] is not None


def test_failing_trust_checks_still_produce_the_legal_report(client, monkeypatch, example_page):
    received = []

    def report(page, failed_checks):
        received.append(failed_checks)
        return LegalReport(summary="Ai 14 zile.", citations=[])

    monkeypatch.setattr(analysis, "run_trust_checks", _raise)
    monkeypatch.setattr(analysis, "generate_report", report)

    body = client.post("/analyze", json=example_page).json()

    assert body["trust"] is None
    assert body["legal"]["summary"] == "Ai 14 zile."
    assert received == [[]]


def test_everything_failing_is_still_a_done_response(client, monkeypatch, example_page):
    monkeypatch.setattr("app.ai.vision.detect", _raise)
    monkeypatch.setattr(analysis, "run_trust_checks", _raise)
    monkeypatch.setattr(analysis, "generate_report", _raise)

    response = client.post("/analyze", json=example_page)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "done"
    assert body["trust"] is None
    assert body["legal"] is None
    assert all(image["signals"][0].startswith("Image analysis failed") for image in body["images"])


def test_failed_download_is_retried_on_the_next_analysis(client, monkeypatch, example_page):
    calls = []

    def detect(url: str) -> ImageResult:
        calls.append(url)
        return ImageResult(url=url, ai_probability=0.0, signals=[f"{DOWNLOAD_FAILED_SIGNAL}: 503"])

    monkeypatch.setattr("app.ai.vision.detect", detect)

    client.post("/analyze", json=example_page)
    client.post("/analyze", json=example_page)

    assert len(calls) == 2 * len(example_page["images"])


def test_crashed_image_is_retried_on_the_next_analysis(client, monkeypatch, example_page):
    monkeypatch.setattr("app.ai.vision.detect", _raise)
    client.post("/analyze", json=example_page)

    monkeypatch.setattr("app.ai.vision.detect", _detector_failing_on("none"))
    body = client.post("/analyze", json=example_page).json()

    assert [image["aiProbability"] for image in body["images"]] == [0.42, 0.42]


@pytest.mark.parametrize(
    ("signals", "failed"),
    [
        ([f"{DOWNLOAD_FAILED_SIGNAL}: HTTP 404"], True),
        ([f"{INVALID_IMAGE_SIGNAL}: cannot identify image file"], True),
        ([f"{analysis.IMAGE_FAILED_SIGNAL}: RuntimeError"], True),
        (["No camera EXIF data", "Model score 0.03 (model)"], False),
        ([], False),
    ],
)
def test_is_failed_image(signals, failed):
    result = ImageResult(url="https://example.com/a.jpg", ai_probability=0.0, signals=signals)
    assert analysis.is_failed_image(result) is failed


def test_images_and_legal_report_run_at_the_same_time(monkeypatch, example_page):
    image_started, legal_started = threading.Event(), threading.Event()

    def detect(url: str) -> ImageResult:
        image_started.set()
        if not legal_started.wait(timeout=5):
            raise TimeoutError("the legal report did not start while the images ran")
        return ImageResult(url=url, ai_probability=0.1, signals=[])

    def report(page, failed_checks):
        legal_started.set()
        if not image_started.wait(timeout=5):
            raise TimeoutError("the images did not start while the legal report ran")
        return LegalReport(summary="ok", citations=[])

    monkeypatch.setattr("app.ai.vision.detect", detect)
    monkeypatch.setattr(analysis, "generate_report", report)

    result = analysis.run("parallel-1", PageData.model_validate(example_page))

    assert [image.signals for image in result.images] == [[], []]
    assert result.legal is not None and result.legal.summary == "ok"


def test_each_analysis_logs_how_long_each_part_took(example_page, caplog):
    caplog.set_level(logging.INFO, logger="app.services.analysis")

    result, timings = analysis.run_timed("timed-1", PageData.model_validate(example_page))

    assert result.status == "done"
    assert timings.total_ms >= timings.trust_ms >= 0
    assert timings.total_ms >= max(timings.images_ms, timings.legal_ms)
    assert "analysis timed-1 (mock, 2 images)" in caplog.text
    assert "total=" in caplog.text


def test_partial_failure_in_the_worker_ends_done_not_failed(
    client, fake_redis, monkeypatch, example_page
):
    monkeypatch.setenv("ASYNC", "true")
    get_settings.cache_clear()
    monkeypatch.setattr("app.ai.vision.detect", _detector_failing_on(example_page["images"][1]))
    monkeypatch.setattr(analysis, "generate_report", _raise)

    analysis_id = client.post("/analyze", json=example_page).json()["analysisId"]
    SimpleWorker(["default"], connection=fake_redis).work(burst=True)

    body = client.get(f"/analyze/{analysis_id}").json()
    assert body["status"] == "done"
    assert len(body["images"]) == len(example_page["images"])
    assert body["trust"] is not None
    assert body["legal"] is None


def test_real_mode_adds_listing_match_signals_and_feeds_the_summary(monkeypatch, example_page):
    """Issue #103: the listing-match verdict becomes signals and reaches the summary."""
    monkeypatch.setenv("AI_MODE", "real")
    monkeypatch.setenv("LLM_API_KEY", "test-key-not-used")
    get_settings.cache_clear()

    def detect(url: str) -> ImageResult:
        return ImageResult(url=url, ai_probability=0.1, signals=["No camera EXIF data"])

    monkeypatch.setattr("app.ai.vision.detect", detect)
    monkeypatch.setattr(analysis, "generate_report", lambda page, failed: None)
    # Avoid real downloads and the real vision call.
    monkeypatch.setattr(
        "app.ai.vision.detector._download_image", lambda url, *a, **k: b"\xff\xd8\xffjpegbody"
    )

    def fake_check_photos(title, downloaded, **kwargs):
        from app.ai.vision.listing_match import PhotoVerdict

        # First photo: mismatch; second: stock photo.
        verdicts = {}
        for index, (url, _bytes) in enumerate(downloaded):
            verdicts[url] = PhotoVerdict(matches_title=index != 0, is_stock_or_catalogue=index == 1)
        return verdicts

    monkeypatch.setattr("app.ai.vision.listing_match.check_photos", fake_check_photos)

    result = analysis.run("match-1", PageData.model_validate(example_page))

    first, second = result.images
    assert "Photo does not match the listing title" in first.signals
    assert "Looks like a stock or catalogue photo" in second.signals
    assert result.photo_summary is not None
    # example_page is Romanian (language defaults to "ro").
    assert "nu pare să arate produsul din titlu" in result.photo_summary
    assert "catalog" in result.photo_summary
    get_settings.cache_clear()


def _real_mode_with_photo_bytes(monkeypatch, photo_for_url):
    """Real mode with the detector, downloads and legal report stubbed out."""
    monkeypatch.setenv("AI_MODE", "real")
    get_settings.cache_clear()
    monkeypatch.setattr(
        "app.ai.vision.detect", lambda url: ImageResult(url=url, ai_probability=0.1, signals=[])
    )
    monkeypatch.setattr(analysis, "generate_report", lambda page, failed: None)
    downloads: list[str] = []

    def download(url, *args, **kwargs):
        downloads.append(url)
        return photo_for_url(url)

    monkeypatch.setattr("app.ai.vision.detector._download_image", download)
    return downloads


def test_real_mode_skips_the_photo_downloads_when_no_photo_check_can_run(monkeypatch, example_page):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    downloads = _real_mode_with_photo_bytes(monkeypatch, lambda url: b"unused")

    result = analysis.run("no-photo-checks", PageData.model_validate(example_page))

    assert downloads == []
    assert all(image.signals == [] for image in result.images)
    get_settings.cache_clear()


def test_redis_error_in_the_listing_match_cache_does_not_break_the_analysis(
    monkeypatch, example_page
):
    monkeypatch.setenv("LLM_API_KEY", "test-key-not-used")
    _real_mode_with_photo_bytes(monkeypatch, lambda url: b"\xff\xd8\xffjpegbody")

    def broken_cache(*args, **kwargs):
        raise ConnectionError("Redis is down")

    monkeypatch.setattr("app.workers.listing_match_cache.get", broken_cache)

    result = analysis.run("redis-down", PageData.model_validate(example_page))

    assert result.status.value == "done"
    assert len(result.images) == len(example_page["images"])
    get_settings.cache_clear()


def test_real_mode_flags_a_reused_photo_and_stores_the_listing(monkeypatch, example_page):
    """Issue #104 wiring: one lookup and one save per analysis, keyed by listing."""
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    monkeypatch.setenv("SELLER_HASH_SECRET", "test-secret")
    photo = (REPO_ROOT / "qa" / "images" / "real" / "bicicleta.png").read_bytes()
    _real_mode_with_photo_bytes(monkeypatch, lambda url: photo)
    monkeypatch.setattr(db, "record", lambda result, page=None: None)
    monkeypatch.setattr(db, "connect", lambda *a, **k: type("C", (), {"close": lambda s: None})())
    calls: dict[str, tuple] = {}

    def find(connection, fingerprints, listing, seller, retention_days):
        calls["find"] = (len(fingerprints), listing, seller, retention_days)
        return [3, 0][: len(fingerprints)]

    def save(connection, analysis_id, fingerprints, listing, seller, retention_days):
        calls["save"] = (analysis_id, len(fingerprints), listing, seller, retention_days)

    monkeypatch.setattr(db, "find_photo_reuse", find)
    monkeypatch.setattr(db, "save_photo_fingerprints", save)
    page = PageData.model_validate(
        {**example_page, "url": example_page["url"] + "?utm_source=x#gallery"}
    )

    result = analysis.run("reuse-wiring", page)

    listing = "https://olx.ro/d/oferta/iphone-15-pro-sigilat-IDexample.html"
    seller = db.seller_hash("cui:12345678")
    assert calls["find"] == (2, listing, seller, 90)
    assert calls["save"] == ("reuse-wiring", 2, listing, seller, 90)
    first, second = result.images
    assert "This photo also appears in 3 other listings" in first.signals
    assert not any(signal.startswith("This photo also appears") for signal in second.signals)
    get_settings.cache_clear()


def test_retail_shops_skip_the_photo_reuse_check(monkeypatch, example_page):
    """eMAG/Altex/Flanco sellers share manufacturer photos: no lookup, nothing stored."""
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    photo = (REPO_ROOT / "qa" / "images" / "real" / "bicicleta.png").read_bytes()
    _real_mode_with_photo_bytes(monkeypatch, lambda url: photo)
    monkeypatch.setattr(db, "record", lambda result, page=None: None)

    def must_not_run(*args, **kwargs):
        raise AssertionError("the reuse check must not run on a retail shop")

    monkeypatch.setattr(db, "connect", must_not_run)
    monkeypatch.setattr(db, "find_photo_reuse", must_not_run)
    monkeypatch.setattr(db, "save_photo_fingerprints", must_not_run)
    page = PageData.model_validate(
        {**example_page, "url": "https://www.emag.ro/telefon-apple-iphone-15/pd/DXYZ/"}
    )

    result = analysis.run("reuse-retail", page)

    assert result.status.value == "done"
    assert not any(
        signal.startswith("This photo also appears")
        for img in result.images
        for signal in img.signals
    )
    get_settings.cache_clear()


# The reviewer's repro, end to end against a real Postgres: one listing by seller B
# analysed four times, then seller A's listing with the same photo (as a smaller JPEG).
@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_reanalysing_a_listing_counts_it_once_in_a_real_database(monkeypatch, example_page):
    import io

    from PIL import Image

    url = os.environ["TEST_DATABASE_URL"]
    db.migrate(url)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", url)
    photo = (REPO_ROOT / "qa" / "images" / "real" / "bicicleta.png").read_bytes()
    with Image.open(io.BytesIO(photo)) as img:
        buffer = io.BytesIO()
        img.convert("RGB").resize((img.width // 2, img.height // 2)).save(
            buffer, "JPEG", quality=60
        )
    copy = buffer.getvalue()
    run = uuid.uuid4().hex[:8]
    listing_b = f"https://olx.ro/d/oferta/bicicleta-{run}-B.html"
    listing_a = f"https://olx.ro/d/oferta/bicicleta-{run}-A.html"
    analysis_ids: list[str] = []
    try:
        _real_mode_with_photo_bytes(monkeypatch, lambda image_url: photo)
        for attempt in range(4):
            page = {
                **example_page,
                "url": f"{listing_b}?attempt={attempt}",
                "images": ["https://cdn.example/b.png"],
                "seller": {"name": f"Vanzator B {run}", "cui": None},
            }
            analysis_ids.append(f"reuse-b-{run}-{attempt}")
            analysis.run(analysis_ids[-1], PageData.model_validate(page))

        _real_mode_with_photo_bytes(monkeypatch, lambda image_url: copy)
        page = {
            **example_page,
            "url": listing_a,
            "images": ["https://cdn.example/a.jpg"],
            "seller": {"name": f"Vanzator A {run}", "cui": None},
        }
        analysis_ids.append(f"reuse-a-{run}")
        result = analysis.run(analysis_ids[-1], PageData.model_validate(page))

        assert "This photo also appears in 1 other listing" in result.images[0].signals
        connection = db.connect(url)
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT seller_hash FROM image_phashes WHERE listing_url = %s", (listing_b,)
                )
                rows = cursor.fetchall()
        finally:
            connection.close()
        assert len(rows) == 4  # append-only: one row per analysis, counted once
        assert all("vanzator" not in row[0].lower() for row in rows)
    finally:
        connection = db.connect(url)
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM image_phashes WHERE listing_url = ANY(%s)",
                    ([listing_a, listing_b],),
                )
                cursor.execute("DELETE FROM analyses WHERE id = ANY(%s)", (analysis_ids,))
            connection.commit()
        finally:
            connection.close()
        get_settings.cache_clear()
