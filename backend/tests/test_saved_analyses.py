"""Saved-analysis endpoints (issue #79)."""

import pytest

from app.api.deps import get_store
from app.config import get_settings
from app.main import app
from app.schemas import AnalysisResponse
from app.services.accounts import MemoryAccountStore
from app.services.saved_analyses import scores_from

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


def test_save_duplicate_detail_and_delete(client, store, example_page, fake_redis):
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

    fake_redis.delete(f"analysis:{analysis['analysisId']}")
    detail = client.get(f"/me/analyses/{entry['id']}", headers=bearer(token))
    assert detail.status_code == 200
    assert detail.json()["entry"]["id"] == entry["id"]
    assert detail.json()["analysis"] == analysis

    deleted = client.delete(f"/me/analyses/{entry['id']}", headers=bearer(token))
    assert deleted.status_code == 204
    assert client.get(f"/me/analyses/{entry['id']}", headers=bearer(token)).status_code == 404
    assert client.delete(f"/me/analyses/{entry['id']}", headers=bearer(token)).status_code == 404


def test_save_unknown_expired_and_bad_uuid(client, store, fake_redis):
    token = signup(client)["token"]

    assert (
        client.post(
            "/me/analyses", headers=bearer(token), json={"analysisId": "unknown"}
        ).status_code
        == 404
    )
    assert client.get("/me/analyses/not-a-uuid", headers=bearer(token)).status_code == 404
    assert client.delete("/me/analyses/not-a-uuid", headers=bearer(token)).status_code == 404


def test_save_pending_returns_409(client, store, example_page, monkeypatch):
    monkeypatch.setenv("ASYNC", "true")
    get_settings.cache_clear()
    token = signup(client)["token"]
    analysis = client.post("/analyze", json=example_page).json()

    response = client.post(
        "/me/analyses",
        headers=bearer(token),
        json={"analysisId": analysis["analysisId"]},
    )
    assert response.status_code == 409
    get_settings.cache_clear()


def test_list_cursor_and_limit(client, store, example_page):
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
    assert len(first.json()["items"]) == 1
    first_id = first.json()["items"][0]["id"]
    cursor = first.json()["nextCursor"]
    assert cursor

    second = client.get(
        "/me/analyses",
        headers=bearer(token),
        params={"limit": 2, "cursor": cursor},
    )
    assert second.status_code == 200
    assert len(second.json()["items"]) == 2
    assert first_id not in {item["id"] for item in second.json()["items"]}

    assert client.get("/me/analyses?limit=0", headers=bearer(token)).status_code == 422
    assert client.get("/me/analyses?limit=51", headers=bearer(token)).status_code == 422
    bad = client.get(
        "/me/analyses",
        headers=bearer(token),
        params={"cursor": "definitely-not-a-cursor"},
    )
    assert bad.status_code == 422
    assert "definitely-not-a-cursor" not in bad.text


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
