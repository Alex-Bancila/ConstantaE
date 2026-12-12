import hashlib
import time

from redis.exceptions import ConnectionError as RedisConnectionError
from rq.worker import SimpleWorker

from app.ai.vision import detector
from app.config import get_settings
from app.schemas import ImageResult
from app.workers import cache, store


def test_cache_key_includes_ai_mode_detector_version_and_url_hash():
    url = "https://example.com/products/watch-photo-1.png"
    expected_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()

    key = cache.make_cache_key(url)

    assert cache.hash_url(url) == expected_hash
    assert key == f"image:mock:{cache.get_detector_version()}:{expected_hash}"


def test_cache_key_isolates_ai_modes_and_detector_versions(fake_redis, monkeypatch):
    url = "https://example.com/products/watch-photo-1.png"
    mock_result = ImageResult(url=url, ai_probability=0.11, signals=["[MOCK] fake score"])
    real_result = ImageResult(url=url, ai_probability=0.92, signals=["Model score 0.92"])

    monkeypatch.setenv("AI_MODE", "mock")
    get_settings.cache_clear()
    cache.set(url, mock_result, connection=fake_redis)

    monkeypatch.setenv("AI_MODE", "real")
    get_settings.cache_clear()
    assert cache.get(url, connection=fake_redis) is None

    served_real = cache.detect_with_cache(
        url,
        detector=lambda _: real_result,
        connection=fake_redis,
    )
    assert served_real == real_result
    assert cache.get(url, connection=fake_redis) == real_result

    monkeypatch.setenv("AI_MODE", "mock")
    get_settings.cache_clear()
    assert cache.get(url, connection=fake_redis) == mock_result

    monkeypatch.setattr(cache, "DETECTOR_VERSION", "2")
    assert cache.get(url, connection=fake_redis) is None

    monkeypatch.setattr(cache, "DETECTOR_VERSION", "1")
    monkeypatch.setattr(detector, "MODEL_ID", "other/detector-model")
    assert cache.get(url, connection=fake_redis) is None


def test_set_and_get_image_result(fake_redis):
    url = "https://example.com/shoes.jpg"
    result = ImageResult(
        url=url,
        ai_probability=0.88,
        signals=["[TEST] high frequency noise", "[TEST] c2pa missing"],
    )

    cache.set(url, result, connection=fake_redis)
    cached = cache.get(url, connection=fake_redis)

    assert cached is not None
    assert cached.url == url
    assert cached.ai_probability == 0.88
    assert cached.signals == ["[TEST] high frequency noise", "[TEST] c2pa missing"]


def test_configurable_ttl(fake_redis):
    url = "https://example.com/bag.jpg"
    result = ImageResult(url=url, ai_probability=0.12, signals=[])

    cache.set(url, result, ttl=3600, connection=fake_redis)
    ttl = cache.get_ttl(url, connection=fake_redis)

    assert 3590 <= ttl <= 3600


def test_default_ttl_uses_settings(fake_redis, monkeypatch):
    monkeypatch.setenv("IMAGE_CACHE_TTL_SECONDS", "7200")
    get_settings.cache_clear()

    url = "https://example.com/shirt.jpg"
    result = ImageResult(url=url, ai_probability=0.05, signals=[])

    cache.set(url, result, connection=fake_redis)
    ttl = cache.get_ttl(url, connection=fake_redis)

    assert 7190 <= ttl <= 7200


def test_cache_expiration(fake_redis):
    url = "https://example.com/temp.jpg"
    result = ImageResult(url=url, ai_probability=0.45, signals=[])

    cache.set(url, result, ttl=1, connection=fake_redis)
    assert cache.get(url, connection=fake_redis) is not None

    time.sleep(1.1)
    assert cache.get(url, connection=fake_redis) is None


def test_detect_with_cache_avoids_running_detector(fake_redis):
    url = "https://example.com/jacket.jpg"
    call_count = 0

    def mock_detector(image_url: str) -> ImageResult:
        nonlocal call_count
        call_count += 1
        return ImageResult(url=image_url, ai_probability=0.77, signals=["mock-detector"])

    # First call: runs the detector
    res1 = cache.detect_with_cache(url, detector=mock_detector, connection=fake_redis)
    assert call_count == 1
    assert res1.ai_probability == 0.77

    # Second call: fetches from cache, detector is NOT run again
    res2 = cache.detect_with_cache(url, detector=mock_detector, connection=fake_redis)
    assert call_count == 1
    assert res2.ai_probability == 0.77
    assert res2.signals == ["mock-detector"]


def test_detect_with_cache_skips_results_the_caller_vetoes(fake_redis):
    url = "https://example.com/unreachable.jpg"

    def failing_detector(image_url: str) -> ImageResult:
        return ImageResult(url=image_url, ai_probability=0.0, signals=["download failed"])

    result = cache.detect_with_cache(
        url, detector=failing_detector, connection=fake_redis, should_cache=lambda r: False
    )

    assert result.signals == ["download failed"]
    assert cache.get(url, connection=fake_redis) is None


def test_analysing_same_page_twice_does_not_run_model_again(
    client, fake_redis, monkeypatch, example_page
):
    monkeypatch.setenv("ASYNC", "true")
    get_settings.cache_clear()

    call_count = 0
    from app.ai.vision.detector import detect as original_detect

    def spy_detect(image_url: str) -> ImageResult:
        nonlocal call_count
        call_count += 1
        return original_detect(image_url)

    monkeypatch.setattr("app.ai.vision.detect", spy_detect)

    num_images = len(example_page["images"])
    assert num_images > 0

    # First analysis: model runs once for each image on the page
    res1 = client.post("/analyze", json=example_page)
    assert res1.status_code == 200
    SimpleWorker(["default"], connection=fake_redis).work(burst=True)
    body1 = client.get(f"/analyze/{res1.json()['analysisId']}").json()
    assert call_count == num_images

    # Second analysis: analysing the same page MUST NOT run the model again
    res2 = client.post("/analyze", json=example_page)
    assert res2.status_code == 200
    SimpleWorker(["default"], connection=fake_redis).work(burst=True)
    body2 = client.get(f"/analyze/{res2.json()['analysisId']}").json()
    assert call_count == num_images  # Call count remains unchanged!

    # Verify results match
    assert len(body2["images"]) == num_images
    assert body1["images"] == body2["images"]


def test_async_false_switches_cache_off(client, monkeypatch, example_page):
    store.clear()
    monkeypatch.setenv("ASYNC", "false")
    get_settings.cache_clear()

    def no_redis():
        raise RedisConnectionError("Redis is not running")

    monkeypatch.setattr("app.workers.cache.get_redis_connection", no_redis)
    monkeypatch.setattr("app.workers.store.get_redis_connection", no_redis)

    call_count = 0
    from app.ai.vision.detector import detect as original_detect

    def spy_detect(image_url: str) -> ImageResult:
        nonlocal call_count
        call_count += 1
        return original_detect(image_url)

    monkeypatch.setattr("app.ai.vision.detect", spy_detect)

    num_images = len(example_page["images"])
    res1 = client.post("/analyze", json=example_page)
    res2 = client.post("/analyze", json=example_page)

    assert res1.status_code == 200
    assert res2.status_code == 200
    assert call_count == 2 * num_images

    url = example_page["images"][0]
    assert cache.get(url) is None
    assert cache.get_ttl(url) == -2
    assert cache.delete(url) is False
    cache.set(url, ImageResult(url=url, ai_probability=0.5, signals=[]))


def test_delete_and_missing(fake_redis):
    assert cache.get("https://example.com/missing.jpg", connection=fake_redis) is None
    assert cache.delete("https://example.com/missing.jpg", connection=fake_redis) is False

    dummy = ImageResult(url="https://example.com/del.jpg", ai_probability=0.2, signals=[])
    cache.set("https://example.com/del.jpg", dummy, connection=fake_redis)
    assert cache.get("https://example.com/del.jpg", connection=fake_redis) is not None

    assert cache.delete("https://example.com/del.jpg", connection=fake_redis) is True
    assert cache.get("https://example.com/del.jpg", connection=fake_redis) is None
