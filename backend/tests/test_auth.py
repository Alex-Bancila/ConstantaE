"""Sign-up, log-in, log-out and GET /me (issue #78). See docs/accounts.md."""

import logging
import os
import uuid
from dataclasses import replace
from datetime import timedelta

import pytest
from argon2 import PasswordHasher

from app import db
from app.api import auth
from app.api.deps import get_store
from app.config import get_settings
from app.i18n import error_detail
from app.main import app
from app.services import passwords, rate_limit, sessions
from app.services.accounts import EmailTaken, MemoryAccountStore, PostgresAccountStore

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


def signup(client, email=EMAIL, password=PASSWORD, **kwargs):
    return client.post("/auth/signup", json={"email": email, "password": password}, **kwargs)


def login(client, email=EMAIL, password=PASSWORD, **kwargs):
    return client.post("/auth/login", json={"email": email, "password": password}, **kwargs)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- The four endpoints ---


def test_signup_creates_an_account_and_signs_in(client, store):
    response = signup(client)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"token", "expiresAt", "user"}
    assert body["user"]["email"] == EMAIL
    uuid.UUID(body["user"]["id"])
    assert len(body["token"]) >= 43  # 32 random bytes, base64url


def test_login_returns_a_new_token(client, store):
    first = signup(client).json()["token"]

    response = login(client)

    assert response.status_code == 200
    assert set(response.json()) == {"token", "expiresAt", "user"}
    assert response.json()["token"] != first


def test_me_returns_the_signed_in_user(client, store):
    created = signup(client).json()

    response = client.get("/me", headers=bearer(created["token"]))

    assert response.status_code == 200
    assert response.json()["id"] == created["user"]["id"]
    assert response.json()["email"] == EMAIL
    assert "createdAt" in response.json()
    assert "token" not in response.json()


def test_logout_returns_204_and_ends_the_session(client, store):
    token = signup(client).json()["token"]

    response = client.post("/auth/logout", headers=bearer(token))

    assert response.status_code == 204
    assert response.content == b""
    assert store.sessions == {}


def test_token_expires_after_the_configured_lifetime(client, store):
    before = sessions.now()
    expires_at = sessions.new_expiry(before)

    signup(client)

    (session,) = store.sessions.values()
    assert abs(session.expires_at - expires_at) < timedelta(minutes=1)
    assert expires_at - before == timedelta(days=30)


# --- Email already used: 409 ---


def test_used_email_returns_409(client, store):
    signup(client)

    response = signup(client, password="another password")

    assert response.status_code == 409
    # Romanian when the request has no Accept-Language (issue #81).
    assert response.json() == {"detail": error_detail(auth.EMAIL_TAKEN, "ro")}


def test_email_is_trimmed_and_lowercased(client, store):
    signup(client, email="  Ana@Example.RO ")

    assert signup(client, email="ana@example.ro").status_code == 409
    assert login(client, email="ANA@example.ro").status_code == 200


def test_memory_store_raises_email_taken():
    memory = MemoryAccountStore()
    memory.create_user(EMAIL, "h", sessions.now())
    with pytest.raises(EmailTaken):
        memory.create_user(EMAIL, "h", sessions.now())


# --- Wrong password and unknown email: same 401 ---


def test_wrong_password_and_unknown_email_get_the_same_401(client, store):
    signup(client)

    wrong_password = login(client, password="wrong password!")
    unknown_email = login(client, email="nobody@example.ro")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert wrong_password.json() == {"detail": error_detail(auth.INVALID_CREDENTIALS, "ro")}
    assert wrong_password.headers.get("www-authenticate") == "Bearer"
    assert unknown_email.headers.get("www-authenticate") == "Bearer"


def test_unknown_email_still_spends_an_argon2_check(client, store, monkeypatch):
    calls = []
    real = passwords.burn_dummy_verify
    monkeypatch.setattr(passwords, "burn_dummy_verify", lambda p: calls.append(1) or real(p))

    login(client, email="nobody@example.ro")

    assert calls == [1]


# --- Failed log-ins are rate limited ---


def test_failed_logins_are_limited_then_return_429(client, store):
    signup(client)
    limit = get_settings().login_rate_limit_email

    for _ in range(limit):
        assert login(client, password="wrong password!").status_code == 401

    blocked = login(client)  # even the right password is refused while blocked
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


def test_limit_is_per_email_and_ip(client, store, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    get_settings.cache_clear()
    signup(client)
    signup(client, email="other@example.ro")
    attacker = {"X-Forwarded-For": "203.0.113.9"}

    for _ in range(get_settings().login_rate_limit_email):
        login(client, password="wrong password!", headers=attacker)

    assert login(client, headers=attacker).status_code == 429
    other = login(client, email="other@example.ro", headers={"X-Forwarded-For": "198.51.100.1"})
    assert other.status_code == 200


def test_successful_login_clears_the_email_counter(client, store, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    get_settings.cache_clear()
    signup(client)
    limit = get_settings().login_rate_limit_email
    home = {"X-Forwarded-For": "198.51.100.1"}

    for _ in range(limit - 1):
        login(client, password="wrong password!", headers=home)
    assert login(client, headers=home).status_code == 200

    # The email counter starts again. The per-IP counter is not cleared on success,
    # so the next failures come from another address.
    phone = {"X-Forwarded-For": "198.51.100.2"}
    for _ in range(limit):
        assert login(client, password="wrong password!", headers=phone).status_code == 401
    assert login(client, headers=phone).status_code == 429


def test_duplicate_signups_count_as_failures(client, store):
    signup(client)

    for _ in range(get_settings().login_rate_limit_email):
        assert signup(client).status_code == 409

    assert signup(client).status_code == 429
    assert login(client).status_code == 429


def test_rate_limit_can_be_turned_off(client, store, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    get_settings.cache_clear()
    signup(client)

    for _ in range(get_settings().login_rate_limit_email + 2):
        assert login(client, password="wrong password!").status_code == 401


# --- Logged-out or expired token: 401 ---


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": ""},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer "},
        {"Authorization": "Basic YW5hOnBhc3M="},
        {"Authorization": "Bearer not-a-real-token"},
    ],
)
def test_missing_or_unknown_token_is_401(client, store, headers):
    signup(client)

    for method, path in (("get", "/me"), ("post", "/auth/logout")):
        response = client.request(method, path, headers=headers)
        assert response.status_code == 401
        assert response.json() == {"detail": "Nu ești autentificat"}
        assert response.headers.get("www-authenticate") == "Bearer"


def test_logged_out_token_is_rejected(client, store):
    token = signup(client).json()["token"]
    client.post("/auth/logout", headers=bearer(token))

    assert client.get("/me", headers=bearer(token)).status_code == 401
    assert client.post("/auth/logout", headers=bearer(token)).status_code == 401


def test_logout_ends_only_that_session(client, store):
    first = signup(client).json()["token"]
    second = login(client).json()["token"]

    client.post("/auth/logout", headers=bearer(first))

    assert client.get("/me", headers=bearer(second)).status_code == 200


def test_expired_token_is_rejected(client, store):
    token = signup(client).json()["token"]
    key = sessions.hash_token(token)
    store.sessions[key] = replace(
        store.sessions[key], expires_at=sessions.now() - timedelta(seconds=1)
    )

    assert client.get("/me", headers=bearer(token)).status_code == 401


def test_login_deletes_expired_sessions(client, store):
    old = signup(client).json()["token"]
    key = sessions.hash_token(old)
    store.sessions[key] = replace(
        store.sessions[key], expires_at=sessions.now() - timedelta(days=1)
    )

    login(client)

    assert key not in store.sessions
    assert len(store.sessions) == 1


def test_session_is_renewed_only_after_a_day(client, store):
    token = signup(client).json()["token"]
    key = sessions.hash_token(token)

    recent = sessions.now() - timedelta(hours=1)
    store.sessions[key] = replace(
        store.sessions[key], last_used_at=recent, expires_at=recent + timedelta(days=5)
    )
    client.get("/me", headers=bearer(token))
    assert store.sessions[key].last_used_at == recent  # no write within a day

    old = sessions.now() - timedelta(days=2)
    store.sessions[key] = replace(
        store.sessions[key], last_used_at=old, expires_at=old + timedelta(days=5)
    )
    client.get("/me", headers=bearer(token))
    renewed = store.sessions[key]
    assert renewed.last_used_at > old
    assert renewed.expires_at > sessions.now() + timedelta(days=29)


# --- Passwords and tokens never in logs or responses ---


@pytest.mark.parametrize("password", ["short7!", "x" * 129])
@pytest.mark.parametrize("path", ["/auth/signup", "/auth/login"])
def test_422_does_not_echo_the_password(client, store, path, password):
    response = client.post(path, json={"email": EMAIL, "password": password})

    assert response.status_code == 422
    assert password not in response.text
    assert all("input" not in error for error in response.json()["detail"])


def test_422_for_a_bad_email_does_not_echo_the_password(client, store):
    response = client.post("/auth/signup", json={"email": "not-an-email", "password": PASSWORD})

    assert response.status_code == 422
    assert PASSWORD not in response.text


def test_passwords_and_tokens_never_appear_in_logs(client, store, caplog):
    caplog.set_level(logging.DEBUG)

    token = signup(client).json()["token"]
    login(client, password="wrong password!")
    second = login(client).json()["token"]
    client.get("/me", headers=bearer(second))
    client.post("/auth/logout", headers=bearer(token))
    client.post("/auth/signup", json={"email": EMAIL, "password": "short"})

    logs = caplog.text
    for secret in (PASSWORD, "wrong password!", token, second, sessions.hash_token(token)):
        assert secret not in logs
    assert EMAIL not in logs


def test_only_hashes_are_stored(client, store):
    token = signup(client).json()["token"]

    (user,) = store.users.values()
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert list(store.sessions) == [sessions.hash_token(token)]
    assert token not in store.sessions


def test_credentials_repr_hides_the_password():
    from app.schemas import Credentials

    credentials = Credentials(email=EMAIL, password=PASSWORD)
    assert PASSWORD not in repr(credentials)
    assert PASSWORD not in str(credentials.model_dump())


# --- Other behaviour ---


def test_login_rehashes_an_outdated_password_hash(client, store):
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    user = store.create_user(EMAIL, weak.hash(PASSWORD), sessions.now())

    assert login(client).status_code == 200

    new_hash = store.get_user(user.id).password_hash
    assert new_hash != user.password_hash
    assert passwords.verify_password(new_hash, PASSWORD) == passwords.Verification(ok=True)


def test_verify_password_handles_a_broken_hash():
    assert passwords.verify_password("not a hash", PASSWORD).ok is False


def test_token_hash_matches_the_rate_limiter():
    token = sessions.new_token()
    assert sessions.hash_token(token) == rate_limit._hash_identifier(token)
    assert len(sessions.hash_token(token)) == 64


def test_analyze_ignores_a_bad_token(client, store, example_page):
    response = client.post("/analyze", json=example_page, headers=bearer("expired-or-junk"))

    assert response.status_code == 200


def test_accounts_need_a_database(client):
    response = signup(client)

    assert response.status_code == 503


# Runs against a real Postgres. Set TEST_DATABASE_URL to run it; it is skipped otherwise.
@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_postgres_store_round_trip():
    url = os.environ["TEST_DATABASE_URL"]
    db.migrate(url)
    connection = db.connect(url)
    email = f"test-{uuid.uuid4().hex[:8]}@example.ro"
    try:
        store = PostgresAccountStore(connection)
        at = sessions.now()
        user = store.create_user(email, passwords.hash_password(PASSWORD), at)
        with pytest.raises(EmailTaken):
            store.create_user(email, "x", at)
        assert store.get_user_by_email(email).id == user.id

        token_hash = sessions.hash_token(sessions.new_token())
        session = store.create_session(user.id, token_hash, at, sessions.new_expiry(at))
        assert store.get_valid_session(token_hash, at).id == session.id
        assert store.get_valid_session(token_hash, session.expires_at) is None

        store.delete_session(session.id)
        assert store.get_valid_session(token_hash, at) is None
    finally:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM users WHERE email = %s", (email,))
        connection.commit()
        connection.close()
