import time

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.config import get_settings
from app.main import app, rate_limit_exceeded_handler
from app.services import rate_limit
from app.services.rate_limit import RateLimitExceeded


@pytest.fixture(autouse=True)
def reset_in_memory_counters():
    rate_limit.clear_memory()
    yield
    rate_limit.clear_memory()


def test_anonymous_analyze_is_limited_per_ip_with_retry_after(
    client, fake_redis, monkeypatch, example_page
):
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_ANON", "2")
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_WINDOW_SECONDS", "60")
    get_settings.cache_clear()

    assert client.post("/analyze", json=example_page).status_code == 200
    assert client.post("/analyze", json=example_page).status_code == 200

    blocked = client.post("/analyze", json=example_page)
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    retry_after = int(blocked.headers["Retry-After"])
    assert 1 <= retry_after <= 60
    assert "detail" in blocked.json()
    assert fake_redis.keys("ratelimit:analyze:ip:*")


def test_proxy_headers_ignored_unless_trusted(client, monkeypatch, example_page):
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_ANON", "1")
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
    get_settings.cache_clear()

    assert (
        client.post(
            "/analyze",
            json=example_page,
            headers={"X-Forwarded-For": "203.0.113.1"},
        ).status_code
        == 200
    )
    # Spoofing a different X-Forwarded-For must not bypass the limit when untrusted.
    assert (
        client.post(
            "/analyze",
            json=example_page,
            headers={"X-Forwarded-For": "203.0.113.2"},
        ).status_code
        == 429
    )


def test_proxy_headers_separate_client_ips_when_trusted(client, monkeypatch, example_page):
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_ANON", "1")
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    get_settings.cache_clear()

    assert (
        client.post(
            "/analyze",
            json=example_page,
            headers={"X-Forwarded-For": "203.0.113.1, 10.0.0.1"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/analyze",
            json=example_page,
            headers={"X-Forwarded-For": "203.0.113.1, 10.0.0.1"},
        ).status_code
        == 429
    )
    assert (
        client.post(
            "/analyze",
            json=example_page,
            headers={"X-Forwarded-For": "203.0.113.2"},
        ).status_code
        == 200
    )


def test_authenticated_account_has_higher_analyze_limit(
    client, fake_redis, monkeypatch, example_page
):
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_ANON", "1")
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_AUTH", "3")
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_WINDOW_SECONDS", "120")
    get_settings.cache_clear()

    tokens = {"tok-alice": "user-alice", "tok-bob": "user-bob"}
    monkeypatch.setattr(rate_limit, "resolve_account_id", lambda token: tokens.get(token))

    # Exhaust anonymous IP limit.
    assert client.post("/analyze", json=example_page).status_code == 200
    assert client.post("/analyze", json=example_page).status_code == 429

    # Invalid bearer token falls back to the anonymous IP bucket (never 401).
    assert (
        client.post(
            "/analyze",
            json=example_page,
            headers={"Authorization": "Bearer forged-token"},
        ).status_code
        == 429
    )

    # Authenticated user gets the higher per-account limit independently of the IP bucket.
    alice_headers = {"Authorization": "Bearer tok-alice"}
    for _ in range(3):
        assert client.post("/analyze", json=example_page, headers=alice_headers).status_code == 200

    blocked = client.post("/analyze", json=example_page, headers=alice_headers)
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 120

    # A second account keeps its own independent limit.
    assert (
        client.post(
            "/analyze",
            json=example_page,
            headers={"Authorization": "Bearer tok-bob"},
        ).status_code
        == 200
    )
    assert fake_redis.keys("ratelimit:analyze:account:*")


def test_analyze_rate_limit_resets_after_window(client, monkeypatch, example_page):
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_ANON", "1")
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_WINDOW_SECONDS", "1")
    get_settings.cache_clear()

    assert client.post("/analyze", json=example_page).status_code == 200
    assert client.post("/analyze", json=example_page).status_code == 429

    time.sleep(1.1)
    assert client.post("/analyze", json=example_page).status_code == 200


def test_failed_logins_limited_per_email_across_ips(fake_redis, monkeypatch):
    monkeypatch.setenv("LOGIN_RATE_LIMIT_EMAIL", "3")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_IP", "10")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "900")
    get_settings.cache_clear()

    # 3 failed attempts for the same email (case/whitespace variants) from 3 different IPs.
    for idx, variant in enumerate(["ana@x.ro", "Ana@x.ro", " ana@x.ro "]):
        ip = f"198.51.100.{idx + 1}"
        rate_limit.check_login_rate_limit(variant, ip, connection=fake_redis)
        rate_limit.record_failed_login(variant, ip, connection=fake_redis)

    # 4th attempt for the same email from yet another IP is blocked.
    with pytest.raises(RateLimitExceeded) as exc_info:
        rate_limit.check_login_rate_limit("ANA@X.RO", "198.51.100.99", connection=fake_redis)
    assert 1 <= exc_info.value.retry_after <= 900

    # A different email from a clean IP is still allowed.
    rate_limit.check_login_rate_limit("bob@x.ro", "198.51.100.99", connection=fake_redis)

    # Clearing failures after a successful login unblocks the email.
    rate_limit.clear_failed_login("ana@x.ro", connection=fake_redis)
    rate_limit.check_login_rate_limit("ana@x.ro", "198.51.100.99", connection=fake_redis)


def test_failed_logins_limited_per_ip_across_emails(fake_redis, monkeypatch):
    monkeypatch.setenv("LOGIN_RATE_LIMIT_EMAIL", "10")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_IP", "3")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "600")
    get_settings.cache_clear()

    attacker_ip = "203.0.113.50"
    for idx in range(3):
        email = f"victim{idx}@x.ro"
        rate_limit.check_login_rate_limit(email, attacker_ip, connection=fake_redis)
        rate_limit.record_failed_login(email, attacker_ip, connection=fake_redis)

    # Even a brand new email from the same IP is now blocked.
    with pytest.raises(RateLimitExceeded) as exc_info:
        rate_limit.check_login_rate_limit("brandnew@x.ro", attacker_ip, connection=fake_redis)
    assert 1 <= exc_info.value.retry_after <= 600

    # The same email from another IP is not blocked.
    rate_limit.check_login_rate_limit("brandnew@x.ro", "203.0.113.51", connection=fake_redis)


def test_login_rate_limit_exception_produces_429_with_retry_after(monkeypatch):
    monkeypatch.setenv("LOGIN_RATE_LIMIT_EMAIL", "1")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_IP", "5")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "300")
    get_settings.cache_clear()

    test_app = FastAPI()
    test_app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    @test_app.post("/_test_login")
    def _login(request: Request, email: str) -> dict[str, str]:
        ip = rate_limit.get_client_ip(request)
        rate_limit.check_login_rate_limit(email, ip)
        rate_limit.record_failed_login(email, ip)
        return {"status": "failed"}

    local_client = TestClient(test_app)
    assert local_client.post("/_test_login", params={"email": "u@x.ro"}).status_code == 200
    blocked = local_client.post("/_test_login", params={"email": "u@x.ro"})
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 300


def test_rate_limiter_falls_back_to_memory_when_redis_unavailable(
    client, monkeypatch, example_page
):
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_ANON", "1")
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_WINDOW_SECONDS", "60")
    get_settings.cache_clear()

    def no_redis():
        raise RedisConnectionError("Redis is down")

    monkeypatch.setattr("app.workers.queue.get_redis_connection", no_redis)

    assert client.post("/analyze", json=example_page).status_code == 200
    blocked = client.post("/analyze", json=example_page)
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 60


def test_login_rate_limit_falls_back_to_memory_when_redis_commands_fail(monkeypatch):
    monkeypatch.setenv("LOGIN_RATE_LIMIT_EMAIL", "1")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_IP", "5")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "60")
    get_settings.cache_clear()

    class BrokenRedis:
        def get(self, key):
            raise RedisConnectionError("connection lost")

        def incr(self, key):
            raise RedisConnectionError("connection lost")

        def delete(self, key):
            raise RedisConnectionError("connection lost")

    monkeypatch.setattr("app.workers.queue.get_redis_connection", lambda: BrokenRedis())

    rate_limit.check_login_rate_limit("ana@x.ro", "1.2.3.4")
    rate_limit.record_failed_login("ana@x.ro", "1.2.3.4")
    with pytest.raises(RateLimitExceeded) as exc_info:
        rate_limit.check_login_rate_limit("ana@x.ro", "9.9.9.9")
    assert 1 <= exc_info.value.retry_after <= 60

    rate_limit.clear_failed_login("ana@x.ro")
    rate_limit.check_login_rate_limit("ana@x.ro", "9.9.9.9")


def test_rate_limiting_can_be_disabled_via_settings(client, monkeypatch, example_page):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    monkeypatch.setenv("ANALYZE_RATE_LIMIT_ANON", "1")
    get_settings.cache_clear()

    for _ in range(3):
        assert client.post("/analyze", json=example_page).status_code == 200


def test_main_app_registers_rate_limit_handler():
    assert RateLimitExceeded in app.exception_handlers
