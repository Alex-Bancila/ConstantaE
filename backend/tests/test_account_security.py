"""Security tests for accounts (issue #107). See docs/accounts.md.

Each test runs against the in-memory store, and again against the Postgres store when
TEST_DATABASE_URL is set (as in CI). The API is the real one; only get_store is swapped.

Already proved elsewhere, and not repeated here:
- test_auth.py: the 401 for a missing, malformed or unknown token; renewal of a session;
  the per-email and per-IP log-in limits; only hashes are stored; the Credentials repr.
- test_rate_limit.py: the limiter itself (Redis, fallback to memory, Retry-After).
- test_saved_analyses.py / test_me.py: the endpoints' normal behaviour.
"""

import logging
import os
import statistics
import time
import uuid
from datetime import timedelta

import pytest
from fastapi.routing import APIRoute

from app import db, i18n
from app.api import analyze, auth, me, saved_analyses
from app.api.deps import NOT_AUTHENTICATED, current_session, get_store
from app.config import get_settings
from app.main import app
from app.services import passwords, rate_limit, sessions
from app.services.accounts import MemoryAccountStore, PostgresAccountStore


def ro(detail: str) -> str:
    """Error details come back in Romanian when the request has no Accept-Language (#81)."""
    return i18n.error_detail(detail, "ro")


# Distinctive values, so finding one in a response or a log line cannot be a coincidence.
PASSWORD = "Sec107-correct-Horse-battery"
WRONG_PASSWORD = "Sec107-wrong-Horse-battery"
ANA = "ana@example.ro"

POSTGRES_URL = os.environ.get("TEST_DATABASE_URL")
STORES = [
    "memory",
    pytest.param(
        "postgres",
        marks=pytest.mark.skipif(not POSTGRES_URL, reason="TEST_DATABASE_URL not set"),
    ),
]


@pytest.fixture(autouse=True)
def reset_limiter():
    rate_limit.clear_memory()
    yield
    rate_limit.clear_memory()


@pytest.fixture(scope="module")
def postgres_url():
    db.migrate(POSTGRES_URL)
    return POSTGRES_URL


# Each test's emails share a random prefix: runs against a shared database never collide,
# and the Postgres rows are deleted by that prefix afterwards.
_prefixes: dict[int, str] = {}


@pytest.fixture(params=STORES)
def store(request):
    """The account store behind the API: memory, or a real Postgres."""
    prefix = f"sec107-{uuid.uuid4().hex[:10]}-"
    connection = None
    if request.param == "memory":
        account_store = MemoryAccountStore()
    else:
        connection = db.connect(request.getfixturevalue("postgres_url"))
        account_store = PostgresAccountStore(connection)
    _prefixes[id(account_store)] = prefix
    app.dependency_overrides[get_store] = lambda: account_store
    try:
        yield account_store
    finally:
        app.dependency_overrides.pop(get_store, None)
        _prefixes.pop(id(account_store), None)
        if connection is not None:
            connection.rollback()
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM users WHERE email LIKE %s", (prefix + "%",))
            connection.commit()
            connection.close()


def email_for(store, name: str) -> str:
    return f"{_prefixes[id(store)]}{name}@example.ro"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def signup(client, email: str, password: str = PASSWORD, **kwargs):
    return client.post("/auth/signup", json={"email": email, "password": password}, **kwargs)


def login(client, email: str, password: str = PASSWORD, **kwargs):
    return client.post("/auth/login", json={"email": email, "password": password}, **kwargs)


def new_account(client, store, name: str) -> tuple[str, str]:
    email = email_for(store, name)
    response = signup(client, email)
    assert response.status_code == 201
    return email, response.json()["token"]


def analyse_and_save(client, token: str, page: dict) -> dict:
    analysis = client.post("/analyze", json=page)
    assert analysis.status_code == 200
    saved = client.post(
        "/me/analyses",
        headers=bearer(token),
        json={"analysisId": analysis.json()["analysisId"]},
    )
    assert saved.status_code == 201
    return saved.json()


# --- Every endpoint that needs a token ---

# Keep this in step with the API: test_every_protected_route_is_listed fails when a route
# that needs a token is added or removed, so the "401 everywhere" tests stay complete.
PROTECTED_ROUTES = {
    ("POST", "/auth/logout"),
    ("GET", "/me"),
    ("GET", "/me/export"),
    ("DELETE", "/me"),
    ("GET", "/me/analyses"),
    ("POST", "/me/analyses"),
    ("GET", "/me/analyses/{saved_id}"),
    ("DELETE", "/me/analyses/{saved_id}"),
}


def _uses_current_session(dependant) -> bool:
    return any(
        dep.call is current_session or _uses_current_session(dep) for dep in dependant.dependencies
    )


def test_every_protected_route_is_listed():
    routes = [
        route
        for router in (analyze.router, auth.router, me.router, saved_analyses.router)
        for route in router.routes
        if isinstance(route, APIRoute)
    ]
    # No router is missing from the list above: together they serve every path but /health.
    assert {route.path for route in routes} | {"/health"} == set(app.openapi()["paths"])

    found = {
        (method, route.path)
        for route in routes
        if _uses_current_session(route.dependant)
        for method in route.methods
    }
    assert found == PROTECTED_ROUTES


def protected_requests(saved_id: str, analysis_id: str) -> list[tuple[str, str, dict | None]]:
    """One request per protected route, aimed at real data so a 401 is the only reason to fail."""
    return [
        ("GET", "/me", None),
        ("GET", "/me/export", None),
        ("GET", "/me/analyses", None),
        ("POST", "/me/analyses", {"analysisId": analysis_id}),
        ("GET", f"/me/analyses/{saved_id}", None),
        ("DELETE", f"/me/analyses/{saved_id}", None),
        ("DELETE", "/me", None),
        ("POST", "/auth/logout", None),
    ]


def assert_rejected_everywhere(client, token: str, saved: dict) -> None:
    requests = protected_requests(saved["id"], saved["analysisId"])
    assert {(method, path.replace(saved["id"], "{saved_id}")) for method, path, _ in requests} == (
        PROTECTED_ROUTES
    )
    for method, path, body in requests:
        response = client.request(method, path, headers=bearer(token), json=body)
        assert response.status_code == 401, (method, path, response.text)
        assert response.json() == {"detail": ro(NOT_AUTHENTICATED)}, (method, path)
        assert response.headers.get("www-authenticate") == "Bearer", (method, path)


# --- Another user's saved page: 404, never 403 ---


def test_another_users_saved_page_is_404_and_looks_like_a_missing_one(client, store, example_page):
    _, owner = new_account(client, store, "owner")
    _, intruder = new_account(client, store, "intruder")
    entry = analyse_and_save(client, owner, example_page)
    missing = str(uuid.uuid4())

    for method in ("GET", "DELETE"):
        theirs = client.request(method, f"/me/analyses/{entry['id']}", headers=bearer(intruder))
        nothing = client.request(method, f"/me/analyses/{missing}", headers=bearer(intruder))
        assert theirs.status_code == 404, method
        # Same body as an id that does not exist, so the answer reveals nothing.
        assert theirs.json() == nothing.json() == {"detail": ro("Saved analysis not found")}

    # The DELETE above did not remove it: the owner still opens it.
    opened = client.get(f"/me/analyses/{entry['id']}", headers=bearer(owner))
    assert opened.status_code == 200
    assert opened.json()["entry"]["id"] == entry["id"]


def test_a_users_analyses_are_not_in_another_users_list_or_export(client, store, example_page):
    _, alice = new_account(client, store, "alice")
    _, bob = new_account(client, store, "bob")
    alice_entry = analyse_and_save(client, alice, example_page)
    # Both save the very same analysis: each gets an entry of their own.
    bob_entry = client.post(
        "/me/analyses", headers=bearer(bob), json={"analysisId": alice_entry["analysisId"]}
    )
    assert bob_entry.status_code == 201
    bob_entry = bob_entry.json()
    assert bob_entry["id"] != alice_entry["id"]
    alice_only = analyse_and_save(client, alice, {**example_page, "url": "https://olx.ro/d/2"})

    bob_list = client.get("/me/analyses", headers=bearer(bob)).json()
    assert [item["id"] for item in bob_list["items"]] == [bob_entry["id"]]
    bob_export = client.get("/me/export", headers=bearer(bob)).json()
    assert [item["id"] for item in bob_export["savedAnalyses"]] == [bob_entry["id"]]
    for text in (str(bob_list), str(bob_export)):
        assert alice_entry["id"] not in text
        assert alice_only["id"] not in text
        assert alice_only["analysisId"] not in text

    # Bob removing his copy leaves Alice's alone.
    assert client.delete(f"/me/analyses/{bob_entry['id']}", headers=bearer(bob)).status_code == 204
    alice_list = client.get("/me/analyses", headers=bearer(alice)).json()
    assert {item["id"] for item in alice_list["items"]} == {alice_entry["id"], alice_only["id"]}


# --- Tokens: logged out, expired, deleted account ---


def test_logged_out_token_gets_401_everywhere_and_changes_nothing(client, store, example_page):
    email, token = new_account(client, store, "logout")
    saved = analyse_and_save(client, token, example_page)

    assert client.post("/auth/logout", headers=bearer(token)).status_code == 204
    assert_rejected_everywhere(client, token, saved)

    # The rejected DELETE /me and DELETE /me/analyses/{id} did nothing.
    again = login(client, email)
    assert again.status_code == 200
    items = client.get("/me/analyses", headers=bearer(again.json()["token"])).json()["items"]
    assert [item["id"] for item in items] == [saved["id"]]


def test_expired_token_gets_401_everywhere(client, store, example_page, monkeypatch):
    email, token = new_account(client, store, "expired")
    saved = analyse_and_save(client, token, example_page)
    assert client.get("/me", headers=bearer(token)).json()["email"] == email  # valid now

    session = store.get_valid_session(sessions.hash_token(token), sessions.now())
    assert session is not None
    lifetime = timedelta(days=get_settings().session_ttl_days)
    assert session.expires_at - session.last_used_at == lifetime

    # Move the clock to one second after the session expires.
    later = session.expires_at + timedelta(seconds=1)
    monkeypatch.setattr(sessions, "now", lambda: later)

    assert_rejected_everywhere(client, token, saved)


def test_deleted_accounts_token_gets_401_and_its_data_is_gone(client, store, example_page):
    email, token = new_account(client, store, "deleted")
    second_token = login(client, email).json()["token"]
    saved = analyse_and_save(client, token, example_page)
    user_id = client.get("/me", headers=bearer(token)).json()["id"]

    assert client.delete("/me", headers=bearer(token)).status_code == 204

    assert_rejected_everywhere(client, token, saved)
    assert_rejected_everywhere(client, second_token, saved)
    assert store.get_user(uuid.UUID(user_id)) is None
    assert store.list_all_saved_analyses(uuid.UUID(user_id)) == []
    assert store.get_valid_session(sessions.hash_token(second_token), sessions.now()) is None

    # The account is gone: its password no longer logs in, and the same email starts afresh.
    refused = login(client, email)
    assert refused.status_code == 401
    assert refused.json() == {"detail": ro(auth.INVALID_CREDENTIALS)}
    fresh = signup(client, email)
    assert fresh.status_code == 201
    assert fresh.json()["user"]["id"] != user_id
    fresh_token = fresh.json()["token"]
    assert client.get("/me/analyses", headers=bearer(fresh_token)).json()["items"] == []
    assert client.get("/me/export", headers=bearer(fresh_token)).json()["savedAnalyses"] == []
    assert client.get(f"/me/analyses/{saved['id']}", headers=bearer(fresh_token)).status_code == 404


# --- Wrong password and unknown email: the same answer ---


def test_wrong_password_and_unknown_email_get_identical_answers(client, store, monkeypatch):
    email, _ = new_account(client, store, "known")
    checks = []
    real_verify = passwords.verify_password

    def spy(password_hash, password):
        checks.append(password_hash)
        return real_verify(password_hash, password)

    monkeypatch.setattr(passwords, "verify_password", spy)

    wrong_password = login(client, email, WRONG_PASSWORD)
    wrong_checks, checks[:] = list(checks), []
    unknown_email = login(client, email_for(store, "nobody"), WRONG_PASSWORD)
    unknown_checks = list(checks)

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.content == unknown_email.content
    assert wrong_password.json() == {"detail": ro(auth.INVALID_CREDENTIALS)}
    for header in ("content-type", "content-length", "www-authenticate"):
        assert wrong_password.headers.get(header) == unknown_email.headers.get(header), header
    assert set(wrong_password.headers) == set(unknown_email.headers)

    # The password hash runs once in both cases, at the same Argon2 cost.
    stored_hash = store.get_user_by_email(email).password_hash
    assert wrong_checks == [stored_hash]
    assert unknown_checks == [passwords.DUMMY_HASH]

    def cost(password_hash: str) -> str:
        # "$argon2id$v=19$m=65536,t=3,p=4$salt$hash" -> "argon2id$v=19$m=65536,t=3,p=4"
        return "$".join(password_hash.split("$")[1:4])

    assert cost(passwords.DUMMY_HASH) == cost(stored_hash)


def test_wrong_password_and_unknown_email_take_about_as_long(client, store, monkeypatch):
    """A loose check: without the dummy hash an unknown email answers ~50x faster.

    Medians of several tries and a 4x margin keep a slow CI runner from failing it.
    The exact proof that the hash runs in both cases is the test above.
    """
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    get_settings.cache_clear()
    email, _ = new_account(client, store, "timing")
    unknown = email_for(store, "nobody")

    def timed(address: str) -> float:
        started = time.perf_counter()
        assert login(client, address, WRONG_PASSWORD).status_code == 401
        return time.perf_counter() - started

    timed(email)  # warm up
    timed(unknown)
    wrong_times, unknown_times = [], []
    for _ in range(5):
        wrong_times.append(timed(email))
        unknown_times.append(timed(unknown))

    ratio = statistics.median(wrong_times) / statistics.median(unknown_times)
    assert 0.25 < ratio < 4, (wrong_times, unknown_times)


# --- Passwords never in responses or logs ---


def test_password_never_appears_in_any_response(client, store, example_page, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    get_settings.cache_clear()
    email = email_for(store, "responses")
    responses = []

    def keep(response, status: int):
        assert response.status_code == status, response.text
        responses.append(response)
        return response

    token = keep(signup(client, email), 201).json()["token"]
    keep(signup(client, email), 409)
    keep(login(client, email, WRONG_PASSWORD), 401)
    keep(login(client, email), 200)  # clears the email's failure count
    keep(client.get("/me", headers=bearer(token)), 200)
    analyse_and_save(client, token, example_page)
    keep(client.get("/me/export", headers=bearer(token)), 200)
    keep(client.get("/me/analyses", headers=bearer(token)), 200)

    attacker = {"X-Forwarded-For": "203.0.113.7"}
    for _ in range(get_settings().login_rate_limit_email):
        keep(login(client, email, WRONG_PASSWORD, headers=attacker), 401)
    keep(login(client, email, WRONG_PASSWORD, headers=attacker), 429)
    keep(login(client, email, headers=attacker), 429)

    keep(client.post("/auth/logout", headers=bearer(token)), 204)

    password_hash = store.get_user_by_email(email).password_hash
    for response in responses:
        where = f"{response.request.method} {response.request.url.path} {response.status_code}"
        for secret in (PASSWORD, WRONG_PASSWORD, password_hash, "$argon2"):
            assert secret not in response.text, where
            assert secret not in str(response.headers), where


@pytest.mark.parametrize("path", ["/auth/signup", "/auth/login"])
@pytest.mark.parametrize(
    "request_kwargs",
    [
        pytest.param({"json": {"email": ANA, "password": "Sec107!"}}, id="too-short"),
        pytest.param({"json": {"email": ANA, "password": PASSWORD * 5}}, id="too-long"),
        pytest.param({"json": {"email": "not-an-email", "password": PASSWORD}}, id="bad-email"),
        pytest.param({"json": {"email": PASSWORD, "password": PASSWORD}}, id="password-as-email"),
        pytest.param({"json": {"password": PASSWORD}}, id="no-email"),
        pytest.param({"json": {"email": ANA, "password": [PASSWORD]}}, id="list"),
        pytest.param({"json": [PASSWORD]}, id="not-an-object"),
        pytest.param(
            {
                "content": '{"email": "ana@example.ro", "password": "' + PASSWORD + '",',
                "headers": {"Content-Type": "application/json"},
            },
            id="broken-json",
        ),
        pytest.param({"data": {"email": ANA, "password": PASSWORD}}, id="form-encoded"),
    ],
)
def test_validation_errors_never_echo_the_password(client, store, path, request_kwargs):
    # FastAPI opens the store (a 503 without one) before it reports the 422.
    response = client.post(path, **request_kwargs)

    assert response.status_code == 422, response.text
    assert PASSWORD not in response.text
    assert "Sec107!" not in response.text
    for error in response.json()["detail"]:
        assert "input" not in error
        assert "ctx" not in error


def test_password_never_appears_in_logs(client, store, caplog):
    caplog.set_level(logging.DEBUG)
    email = email_for(store, "logs")

    token = signup(client, email).json()["token"]
    signup(client, email)  # 409
    login(client, email)
    login(client, email, WRONG_PASSWORD)
    login(client, email_for(store, "nobody"), WRONG_PASSWORD)
    client.post("/auth/signup", json={"email": "not-an-email", "password": PASSWORD})
    client.get("/me/export", headers=bearer(token))
    password_hash = store.get_user_by_email(email).password_hash
    client.delete("/me", headers=bearer(token))

    assert "Signed up user" in caplog.text  # the logs were captured
    assert "Log-in failed" in caplog.text
    for secret in (PASSWORD, WRONG_PASSWORD, password_hash, token):
        assert secret not in caplog.text
        for record in caplog.records:
            assert secret not in repr(record.args)


# --- Too many log-ins: 429 ---


def test_too_many_logins_get_429_with_retry_after_for_known_and_unknown_emails(
    client, store, monkeypatch
):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    get_settings.cache_clear()
    settings = get_settings()
    email, _ = new_account(client, store, "limited")
    unknown = email_for(store, "unknown")

    blocked = {}
    for address, ip in ((email, "198.51.100.10"), (unknown, "198.51.100.20")):
        headers = {"X-Forwarded-For": ip}
        for _ in range(settings.login_rate_limit_email):
            assert login(client, address, WRONG_PASSWORD, headers=headers).status_code == 401
        blocked[address] = login(client, address, headers=headers)

    known, unknown_response = blocked[email], blocked[unknown]
    # Even the right password is refused while blocked, and an unknown email is blocked the
    # same way, so the limit does not reveal which emails have accounts.
    assert known.status_code == unknown_response.status_code == 429
    assert known.json() == unknown_response.json()
    assert "detail" in known.json()
    for response in (known, unknown_response):
        retry_after = int(response.headers["Retry-After"])
        assert 0 < retry_after <= settings.login_rate_limit_window_seconds
