"""Saved-analysis endpoints (issue #79)."""

import base64
import os
import uuid
from datetime import timedelta

import pytest

from app import db
from app.api.deps import get_store
from app.config import get_settings
from app.main import app
from app.schemas import AnalysisResponse, AnalysisStatus
from app.services import analysis as analysis_service
from app.services import passwords, sessions
from app.services.accounts import MemoryAccountStore, PostgresAccountStore
from app.services.saved_analyses import scores_from
from app.workers import store as result_store

PASSWORD = "correct horse battery"


@pytest.fixture
def store():
    memory = MemoryAccountStore()
    app.dependency_overrides[get_store] = lambda: memory
    yield memory
    app.dependency_overrides.pop(get_store, None)


def signup(client, email="saved@example.ro"):
    return client.post(
        "/auth/signup",
        json={"email": email, "password": PASSWORD},
    ).json()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/me/analyses"),
        ("post", "/me/analyses"),
        ("get", "/me/analyses/not-a-uuid"),
        ("delete", "/me/analyses/not-a-uuid"),
    ],
)
def test_saved_analysis_endpoints_require_auth(client, store, method, path):
    if method == "post":
        response = client.post(path, json={"analysisId": "missing"})
    else:
        response = getattr(client, method)(path)
    assert response.status_code == 401


def test_save_duplicate_detail_and_delete(client, store, example_page, fake_redis, monkeypatch):
    token = signup(client)["token"]
    analysis = client.post("/analyze", json=example_page).json()

    first = client.post(
        "/me/analyses",
        headers=bearer(token),
        json={"analysisId": analysis["analysisId"], "url": "https://evil.example", "result": {}},
    )
    assert first.status_code == 201
    entry = first.json()
    assert entry["url"] == example_page["url"]
    assert entry["title"] == example_page["title"]
    assert entry["site"] == "olx"
    assert entry["scores"]["imageProbability"] == 0.68
    assert entry["scores"]["sellerScore"] == 33
    assert entry["scores"]["legalSources"] == 2

    duplicate = client.post(
        "/me/analyses",
        headers=bearer(token),
        json={"analysisId": analysis["analysisId"]},
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == entry["id"]
    assert duplicate.json()["savedAt"] == entry["savedAt"]
    assert sum(len(pages) for pages in store.saved_analyses.values()) == 1

    result_store.delete(analysis["analysisId"], connection=fake_redis)
    assert fake_redis.get(f"analysis:{analysis['analysisId']}") is None
    assert fake_redis.get(f"analysis-page:{analysis['analysisId']}") is None

    def fail_if_rerun(*_args, **_kwargs):
        raise AssertionError("Saved analysis detail must not re-run analysis")

    monkeypatch.setattr(analysis_service, "run", fail_if_rerun)
    detail = client.get(f"/me/analyses/{entry['id']}", headers=bearer(token))
    assert detail.status_code == 200
    assert detail.json()["entry"]["id"] == entry["id"]
    assert detail.json()["analysis"] == analysis

    deleted = client.delete(f"/me/analyses/{entry['id']}", headers=bearer(token))
    assert deleted.status_code == 204
    assert client.get(f"/me/analyses/{entry['id']}", headers=bearer(token)).status_code == 404
    assert client.delete(f"/me/analyses/{entry['id']}", headers=bearer(token)).status_code == 404


def test_save_derives_site_from_url_hostname(client, store, example_page):
    token = signup(client)["token"]
    page = {**example_page, "site": None, "url": "https://shop.example.ro/produs/42"}
    analysis = client.post("/analyze", json=page).json()

    saved = client.post(
        "/me/analyses",
        headers=bearer(token),
        json={"analysisId": analysis["analysisId"]},
    )
    assert saved.status_code == 201
    assert saved.json()["site"] == "shop.example.ro"


def test_save_unknown_expired_and_bad_uuid(client, store, example_page, fake_redis):
    token = signup(client)["token"]

    assert (
        client.post(
            "/me/analyses", headers=bearer(token), json={"analysisId": "unknown"}
        ).status_code
        == 404
    )

    expired_result = client.post("/analyze", json=example_page).json()
    fake_redis.delete(f"analysis:{expired_result['analysisId']}")
    assert (
        client.post(
            "/me/analyses",
            headers=bearer(token),
            json={"analysisId": expired_result["analysisId"]},
        ).status_code
        == 404
    )

    expired_meta = client.post("/analyze", json=example_page).json()
    fake_redis.delete(f"analysis-page:{expired_meta['analysisId']}")
    assert (
        client.post(
            "/me/analyses",
            headers=bearer(token),
            json={"analysisId": expired_meta["analysisId"]},
        ).status_code
        == 404
    )

    assert client.get("/me/analyses/not-a-uuid", headers=bearer(token)).status_code == 404
    assert client.delete("/me/analyses/not-a-uuid", headers=bearer(token)).status_code == 404


def test_save_pending_or_failed_returns_409(client, store, example_page, fake_redis, monkeypatch):
    monkeypatch.setenv("ASYNC", "true")
    get_settings.cache_clear()
    token = signup(client)["token"]
    pending = client.post("/analyze", json=example_page).json()

    response = client.post(
        "/me/analyses",
        headers=bearer(token),
        json={"analysisId": pending["analysisId"]},
    )
    assert response.status_code == 409

    result_store.save(
        AnalysisResponse(analysis_id="failed-job", status=AnalysisStatus.FAILED),
        connection=fake_redis,
    )
    result_store.save_page(
        "failed-job",
        {"url": example_page["url"], "title": example_page["title"], "site": "olx"},
        connection=fake_redis,
    )
    failed_res = client.post(
        "/me/analyses",
        headers=bearer(token),
        json={"analysisId": "failed-job"},
    )
    assert failed_res.status_code == 409


def test_list_cursor_limit_and_validation(client, store, example_page):
    token = signup(client)["token"]
    ids = []
    for index in range(3):
        page = dict(example_page)
        page["title"] = f"Listing {index}"
        analysis = client.post("/analyze", json=page).json()
        saved = client.post(
            "/me/analyses",
            headers=bearer(token),
            json={"analysisId": analysis["analysisId"]},
        )
        assert saved.status_code == 201
        ids.append(saved.json()["id"])

    first = client.get("/me/analyses?limit=1", headers=bearer(token))
    assert first.status_code == 200
    assert [item["id"] for item in first.json()["items"]] == [ids[2]]
    cursor = first.json()["nextCursor"]
    assert cursor

    second = client.get(
        "/me/analyses",
        headers=bearer(token),
        params={"limit": 2, "cursor": cursor},
    )
    assert second.status_code == 200
    assert [item["id"] for item in second.json()["items"]] == [ids[1], ids[0]]
    assert second.json()["nextCursor"] is None

    # Deleting an item between page fetches does not repeat or skip remaining items.
    assert client.delete(f"/me/analyses/{ids[1]}", headers=bearer(token)).status_code == 204
    after_delete = client.get(
        "/me/analyses",
        headers=bearer(token),
        params={"limit": 2, "cursor": cursor},
    )
    assert after_delete.status_code == 200
    assert [item["id"] for item in after_delete.json()["items"]] == [ids[0]]
    assert after_delete.json()["nextCursor"] is None

    assert client.get("/me/analyses?limit=0", headers=bearer(token)).status_code == 422
    assert client.get("/me/analyses?limit=51", headers=bearer(token)).status_code == 422
    bad = client.get(
        "/me/analyses",
        headers=bearer(token),
        params={"cursor": "definitely-not-a-cursor"},
    )
    assert bad.status_code == 422
    assert "definitely-not-a-cursor" not in bad.text

    naive_cursor = (
        base64.urlsafe_b64encode(f"2026-12-13T20:00:00|{ids[0]}".encode())
        .decode("ascii")
        .rstrip("=")
    )
    naive = client.get(
        "/me/analyses",
        headers=bearer(token),
        params={"cursor": naive_cursor},
    )
    assert naive.status_code == 422
    assert naive_cursor not in naive.text


def test_another_users_page_is_hidden(client, store, example_page):
    owner = signup(client)["token"]
    other = signup(client, "other@example.ro")["token"]
    analysis = client.post("/analyze", json=example_page).json()
    entry = client.post(
        "/me/analyses",
        headers=bearer(owner),
        json={"analysisId": analysis["analysisId"]},
    ).json()

    assert client.get(f"/me/analyses/{entry['id']}", headers=bearer(other)).status_code == 404
    assert client.delete(f"/me/analyses/{entry['id']}", headers=bearer(other)).status_code == 404
    assert sum(len(pages) for pages in store.saved_analyses.values()) == 1
    assert client.get(f"/me/analyses/{entry['id']}", headers=bearer(owner)).status_code == 200


def test_scores_null_cases():
    result = AnalysisResponse.model_validate(
        {"analysisId": "empty", "status": "done", "images": [], "trust": None, "legal": None}
    )
    scores = scores_from(result)
    assert scores.image_probability is None
    assert scores.seller_score is None
    assert scores.legal_sources is None


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_postgres_saved_analyses_round_trip():
    url = os.environ["TEST_DATABASE_URL"]
    db.migrate(url)
    connection = db.connect(url)
    owner_email = f"saved-owner-{uuid.uuid4().hex[:8]}@example.ro"
    other_email = f"saved-other-{uuid.uuid4().hex[:8]}@example.ro"
    try:
        store = PostgresAccountStore(connection)
        at = sessions.now()
        owner = store.create_user(owner_email, passwords.hash_password(PASSWORD), at)
        other = store.create_user(other_email, passwords.hash_password(PASSWORD), at)

        result_one = AnalysisResponse(analysis_id="pg-1", status=AnalysisStatus.DONE)
        result_two = AnalysisResponse(analysis_id="pg-2", status=AnalysisStatus.DONE)

        first, created = store.save_analysis(
            owner.id, "pg-1", "https://example.ro/1", "First", "example.ro", result_one, at
        )
        assert created is True
        duplicate, created_dup = store.save_analysis(
            owner.id,
            "pg-1",
            "https://example.ro/changed",
            "Changed",
            "example.ro",
            result_one,
            at + timedelta(minutes=5),
        )
        assert created_dup is False
        assert duplicate.id == first.id
        assert duplicate.saved_at == first.saved_at
        assert duplicate.url == "https://example.ro/1"

        second, created_two = store.save_analysis(
            owner.id,
            "pg-2",
            "https://example.ro/2",
            "Second",
            "example.ro",
            result_two,
            at + timedelta(seconds=1),
        )
        assert created_two is True

        listed = store.list_saved_analyses(owner.id, limit=10, after=None)
        assert [row.id for row in listed] == [second.id, first.id]
        next_page = store.list_saved_analyses(
            owner.id, limit=10, after=(second.saved_at, second.id)
        )
        assert [row.id for row in next_page] == [first.id]

        loaded = store.get_saved_analysis(owner.id, first.id)
        assert loaded is not None
        assert loaded.result["analysisId"] == "pg-1"
        assert store.get_saved_analysis(other.id, first.id) is None

        assert store.delete_saved_analysis(other.id, first.id) is False
        assert store.delete_saved_analysis(owner.id, first.id) is True
        assert store.delete_saved_analysis(owner.id, first.id) is False
    finally:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM users WHERE email IN (%s, %s)",
                (owner_email, other_email),
            )
        connection.commit()
        connection.close()
