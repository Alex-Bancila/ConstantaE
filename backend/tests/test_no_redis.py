"""ASYNC=false without Redis: in-memory result store, no image cache (issue #82).

These tests do not use fakeredis: REDIS_URL points at a port where nothing listens.
"""

import pytest

from app.api.deps import get_store
from app.config import get_settings
from app.main import app
from app.schemas import AnalysisResponse, AnalysisStatus, ImageResult
from app.services.accounts import MemoryAccountStore
from app.workers import cache, queue, store

CLOSED_REDIS_URL = "redis://localhost:6399/0"


def _redis_must_not_be_used():
    raise AssertionError("Redis was used after the store chose the in-memory mode")


@pytest.fixture
def no_redis(monkeypatch):
    """Undoes the fakeredis patches: only the store's first-use check may try Redis."""
    monkeypatch.setenv("REDIS_URL", CLOSED_REDIS_URL)
    get_settings.cache_clear()
    probes = []

    def real_connection():
        probes.append(get_settings().redis_url)
        return queue.create_redis_connection()

    monkeypatch.setattr("app.workers.store.get_redis_connection", real_connection)
    for target in (
        "app.workers.queue.get_redis_connection",
        "app.workers.cache.get_redis_connection",
        "app.services.anaf.get_redis_connection",
    ):
        monkeypatch.setattr(target, _redis_must_not_be_used)
    store.reset()
    yield probes
    store.reset()


def test_analyze_and_get_work_without_redis(client, no_redis, example_page):
    posted = client.post("/analyze", json=example_page)
    assert posted.status_code == 200
    body = posted.json()
    assert body["status"] == "done"

    fetched = client.get(f"/analyze/{body['analysisId']}")
    assert fetched.status_code == 200
    assert fetched.json() == body

    assert client.get("/analyze/unknown-id").status_code == 404
    assert store.in_memory()
    assert no_redis == [CLOSED_REDIS_URL]  # Redis was tried once, at the first use


def test_image_cache_is_off_without_redis(client, no_redis, example_page, monkeypatch):
    calls = []

    def spy_detect(image_url: str) -> ImageResult:
        calls.append(image_url)
        return ImageResult(url=image_url, ai_probability=0.4, signals=["spy"])

    monkeypatch.setattr("app.ai.vision.detect", spy_detect)

    assert client.post("/analyze", json=example_page).status_code == 200
    assert client.post("/analyze", json=example_page).status_code == 200

    assert len(calls) == 2 * len(example_page["images"])
    assert cache.get(example_page["images"][0]) is None


def test_saving_an_analysis_works_without_redis(client, no_redis, example_page):
    accounts = MemoryAccountStore()
    app.dependency_overrides[get_store] = lambda: accounts
    try:
        token = client.post(
            "/auth/signup",
            json={"email": "noredis@example.ro", "password": "correct horse battery"},
        ).json()["token"]
        analysis = client.post("/analyze", json=example_page).json()

        saved = client.post(
            "/me/analyses",
            headers={"Authorization": f"Bearer {token}"},
            json={"analysisId": analysis["analysisId"]},
        )
    finally:
        app.dependency_overrides.pop(get_store, None)

    assert saved.status_code == 201
    assert saved.json()["url"] == example_page["url"]
    assert saved.json()["title"] == example_page["title"]


def test_empty_redis_url_uses_memory_without_trying_redis(monkeypatch, no_redis):
    monkeypatch.setenv("REDIS_URL", "")
    get_settings.cache_clear()

    assert store.in_memory()
    assert no_redis == []


def test_async_mode_never_falls_back_to_memory(monkeypatch, no_redis):
    monkeypatch.setenv("ASYNC", "true")
    get_settings.cache_clear()

    assert not store.in_memory()
    assert no_redis == []


def test_reachable_redis_is_still_used_with_async_false(fake_redis):
    assert not store.in_memory()


def test_memory_store_keeps_results_and_page_until_they_expire(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.workers.store.time.monotonic", lambda: now[0])
    monkeypatch.setattr(store, "_use_memory", True)
    result = AnalysisResponse(analysis_id="mem-id", status=AnalysisStatus.DONE)

    store.save_page("mem-id", {"url": "https://example.com", "title": None, "site": None}, ttl=5)
    store.save(result, ttl=60)  # also extends the page metadata to 60 seconds

    assert store.load("mem-id") == result
    assert store.get_ttl("mem-id") == 60
    now[0] += 30
    assert store.load_page("mem-id") == {"url": "https://example.com", "title": None, "site": None}
    now[0] += 31
    assert store.load("mem-id") is None
    assert store.load_page("mem-id") is None
    assert store.get_ttl("mem-id") == -2


def test_memory_store_drops_the_oldest_entries_when_full():
    memory = store._MemoryStore(max_entries=2)
    memory.set("a", "1", ttl=60)
    memory.set("b", "2", ttl=60)
    memory.set("c", "3", ttl=60)

    assert memory.get("a") is None
    assert memory.get("b") == "2"
    assert memory.get("c") == "3"
