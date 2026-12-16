"""GDPR self-service endpoints (GET /me/export, DELETE /me) and session cleanup (issue #84)."""

import logging
import os
import threading
import uuid
from datetime import timedelta

import pytest
from rq.worker import SimpleWorker

from app import db
from app.api.deps import get_store
from app.config import get_settings
from app.main import app
from app.schemas import AnalysisResponse, AnalysisStatus, PageData
from app.services import passwords, rate_limit, sessions
from app.services.accounts import MemoryAccountStore, PostgresAccountStore
from app.workers import cleanup, queue, worker

EMAIL = "ana@example.ro"
PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def reset_limiter():
    rate_limit.clear_memory()
    yield
    rate_limit.clear_memory()


@pytest.fixture
def store():
    memory = MemoryAccountStore()
    app.dependency_overrides[get_store] = lambda: memory
    yield memory
    app.dependency_overrides.pop(get_store, None)


def signup(client, email=EMAIL, password=PASSWORD):
    return client.post("/auth/signup", json={"email": email, "password": password})


def login(client, email=EMAIL, password=PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/me/export"),
        ("delete", "/me"),
    ],
)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": ""},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer not-a-real-token"},
    ],
)
def test_me_gdpr_endpoints_require_auth(client, store, method, path, headers):
    response = client.request(method, path, headers=headers)
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


def test_export_returns_user_and_all_saved_analyses_newest_first(
    client, store, example_page, caplog
):
    caplog.set_level(logging.DEBUG)
    created = signup(client).json()
    token = created["token"]
    user_id = uuid.UUID(created["user"]["id"])

    empty_export = client.get("/me/export", headers=bearer(token))
    assert empty_export.status_code == 200
    assert empty_export.json()["user"]["id"] == created["user"]["id"]
    assert empty_export.json()["user"]["email"] == EMAIL
    assert "createdAt" in empty_export.json()["user"]
    assert "exportedAt" in empty_export.json()
    assert empty_export.json()["savedAnalyses"] == []

    # Save more than SAVED_PAGE_MAX (50) analyses to prove export is never truncated.
    base_time = sessions.now() - timedelta(hours=2)
    for index in range(55):
        analysis = AnalysisResponse(
            analysis_id=f"analysis-{index}",
            status=AnalysisStatus.DONE,
            photo_summary=f"Summary {index}",
        )
        store.save_analysis(
            user_id=user_id,
            analysis_id=analysis.analysis_id,
            url=f"https://shop.ro/p/{index}",
            title=f"Product {index}",
            site="shop.ro",
            result=analysis,
            saved_at=base_time + timedelta(seconds=index),
        )

    other = signup(client, email="other@example.ro").json()
    store.save_analysis(
        user_id=uuid.UUID(other["user"]["id"]),
        analysis_id="other-analysis",
        url="https://other.ro/item",
        title="Other",
        site="other.ro",
        result=AnalysisResponse(analysis_id="other-analysis", status=AnalysisStatus.DONE),
        saved_at=base_time + timedelta(hours=1),
    )

    exported = client.get("/me/export", headers=bearer(token))
    assert exported.status_code == 200
    body = exported.json()

    assert set(body) == {"exportedAt", "user", "savedAnalyses"}
    assert body["user"]["email"] == EMAIL
    assert len(body["savedAnalyses"]) == 55
    assert [item["analysisId"] for item in body["savedAnalyses"]] == [
        f"analysis-{index}" for index in reversed(range(55))
    ]

    newest = body["savedAnalyses"][0]
    assert newest["url"] == "https://shop.ro/p/54"
    assert newest["title"] == "Product 54"
    assert newest["site"] == "shop.ro"
    assert newest["result"]["analysisId"] == "analysis-54"
    assert newest["result"]["photoSummary"] == "Summary 54"

    raw_text = exported.text
    for secret in (
        PASSWORD,
        store.get_user(user_id).password_hash,
        token,
        sessions.hash_token(token),
    ):
        assert secret not in raw_text
        assert secret not in caplog.text
    assert EMAIL not in caplog.text


def test_delete_me_removes_user_sessions_and_saved_analyses(client, store, example_page, caplog):
    caplog.set_level(logging.DEBUG)
    first_token = signup(client).json()["token"]
    second_token = login(client).json()["token"]

    analysis = client.post("/analyze", json=example_page).json()
    saved = client.post(
        "/me/analyses",
        headers=bearer(first_token),
        json={"analysisId": analysis["analysisId"]},
    )
    assert saved.status_code == 201

    other_token = signup(client, email="other@example.ro").json()["token"]
    other_analysis = client.post("/analyze", json=example_page).json()
    other_saved = client.post(
        "/me/analyses",
        headers=bearer(other_token),
        json={"analysisId": other_analysis["analysisId"]},
    )
    assert other_saved.status_code == 201

    deleted = client.delete("/me", headers=bearer(first_token))
    assert deleted.status_code == 204
    assert deleted.content == b""

    assert store.get_user_by_email(EMAIL) is None
    assert client.get("/me", headers=bearer(first_token)).status_code == 401
    assert client.get("/me", headers=bearer(second_token)).status_code == 401
    assert client.get("/me/export", headers=bearer(first_token)).status_code == 401
    assert client.get("/me/analyses", headers=bearer(first_token)).status_code == 401
    assert login(client).status_code == 401

    # Another user's account, session, and saved analyses remain untouched.
    assert client.get("/me", headers=bearer(other_token)).status_code == 200
    other_export = client.get("/me/export", headers=bearer(other_token))
    assert other_export.status_code == 200
    assert len(other_export.json()["savedAnalyses"]) == 1

    # The public analysis record stays available (not tied to the user).
    assert client.get(f"/analyze/{analysis['analysisId']}").status_code == 200

    for secret in (PASSWORD, first_token, second_token, sessions.hash_token(first_token), EMAIL):
        assert secret not in caplog.text


def test_cleanup_expired_sessions_removes_only_expired_from_store():
    memory = MemoryAccountStore()
    now = sessions.now()
    user = memory.create_user(EMAIL, "hash", now)

    expired_1 = memory.create_session(
        user.id, "hash-expired-1", now - timedelta(days=31), now - timedelta(minutes=1)
    )
    expired_2 = memory.create_session(user.id, "hash-expired-2", now - timedelta(days=30), now)
    active = memory.create_session(user.id, "hash-active", now, now + timedelta(days=29))

    removed = cleanup.cleanup_expired_sessions(store=memory, at=now)

    assert removed == 2
    assert memory.get_valid_session("hash-expired-1", now - timedelta(days=1)) is None
    assert memory.get_valid_session("hash-expired-2", now - timedelta(days=1)) is None
    loaded = memory.get_valid_session("hash-active", now)
    assert loaded is not None
    assert loaded.id == active.id
    assert expired_1.id != active.id and expired_2.id != active.id


def test_cleanup_expired_sessions_skips_without_database_url():
    assert cleanup.cleanup_expired_sessions() == 0


def test_cleanup_expired_sessions_uses_postgres_when_configured(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://example/db")
    get_settings.cache_clear()

    closed = False
    executed: list[tuple[str, tuple]] = []

    class FakeCursor:
        rowcount = 3

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def execute(self, query, params):
            executed.append((query, params))

    class FakeConnection:
        def cursor(self):
            return FakeCursor()

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            nonlocal closed
            closed = True

    monkeypatch.setattr(db, "connect", lambda: FakeConnection())

    removed = cleanup.cleanup_expired_sessions()

    assert removed == 3
    assert closed is True
    assert executed and "DELETE FROM sessions WHERE expires_at <=" in executed[0][0]


def test_enqueue_session_cleanup_runs_via_rq_worker(fake_redis, monkeypatch):
    monkeypatch.setattr(cleanup, "cleanup_expired_sessions", lambda: 4)

    job = queue.enqueue_session_cleanup(connection=fake_redis)
    SimpleWorker(["default"], connection=fake_redis).work(burst=True)

    job.refresh()
    assert job.get_status() == "finished"
    assert job.return_value() == 4


def test_start_daily_session_cleanup_runs_periodically_and_stops(monkeypatch):
    calls = 0
    enough_calls = threading.Event()

    def flaky_then_ok():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("transient db error")
        if calls >= 2:
            enough_calls.set()
        return 1

    monkeypatch.setattr(cleanup, "cleanup_expired_sessions", flaky_then_ok)

    stop = threading.Event()
    thread = cleanup.start_daily_session_cleanup(interval_seconds=1, stop_event=stop)
    try:
        assert enough_calls.wait(timeout=3)
    finally:
        stop.set()
        thread.join(timeout=2)

    assert not thread.is_alive()


def test_run_worker_starts_daily_cleanup_when_not_burst(fake_redis, monkeypatch):
    started: list[threading.Event] = []

    def fake_start(interval_seconds=None, stop_event=None):
        assert stop_event is not None
        started.append(stop_event)
        return threading.Thread()

    class DummyWorker:
        def work(self, burst: bool = False) -> None:
            assert burst is False
            assert len(started) == 1
            assert not started[0].is_set()

    monkeypatch.setattr(worker, "start_daily_session_cleanup", fake_start)
    monkeypatch.setattr(worker, "create_worker", lambda queues=None, connection=None: DummyWorker())

    worker.run_worker(burst=False, connection=fake_redis)

    assert len(started) == 1
    assert started[0].is_set()


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_postgres_export_delete_and_session_cleanup():
    url = os.environ["TEST_DATABASE_URL"]
    db.migrate(url)
    connection = db.connect(url)
    email = f"gdpr-{uuid.uuid4().hex[:8]}@example.ro"
    analysis_id = f"gdpr-analysis-{uuid.uuid4().hex[:8]}"
    try:
        account_store = PostgresAccountStore(connection)
        at = sessions.now()

        # Keep an existing row in the public analyses table to confirm DELETE /me keeps it.
        db.save_analysis(
            connection,
            AnalysisResponse(analysis_id=analysis_id, status=AnalysisStatus.DONE),
            PageData(url="https://shop.ro/item", title="Item"),
        )

        user = account_store.create_user(email, passwords.hash_password(PASSWORD), at)
        account_store.create_session(
            user.id,
            sessions.hash_token("expired-token"),
            at - timedelta(days=31),
            at - timedelta(minutes=5),
        )
        active_hash = sessions.hash_token("active-token")
        account_store.create_session(user.id, active_hash, at, sessions.new_expiry(at))

        account_store.save_analysis(
            user.id,
            analysis_id,
            "https://shop.ro/item",
            "Item",
            "shop.ro",
            AnalysisResponse(analysis_id=analysis_id, status=AnalysisStatus.DONE),
            at,
        )

        assert len(account_store.list_all_saved_analyses(user.id)) == 1
        assert account_store.delete_expired_sessions(at) >= 1
        assert account_store.get_valid_session(active_hash, at) is not None

        account_store.delete_user(user.id)
        assert account_store.get_user(user.id) is None
        assert account_store.get_valid_session(active_hash, at) is None
        assert account_store.list_all_saved_analyses(user.id) == []

        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM analyses WHERE id = %s", (analysis_id,))
            assert cursor.fetchone() == (1,)
            cursor.execute("DELETE FROM analyses WHERE id = %s", (analysis_id,))
        connection.commit()
    finally:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM users WHERE email = %s", (email,))
            cursor.execute("DELETE FROM analyses WHERE id = %s", (analysis_id,))
        connection.commit()
        connection.close()
