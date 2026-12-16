import io
import json
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app import db
from app.config import get_settings
from app.schemas import (
    AnalysisResponse,
    AnalysisStatus,
    ImageResult,
    LegalReport,
    PageData,
    TrustCheck,
    TrustReport,
)
from app.services import analysis


class FakeCursor:
    def __init__(self) -> None:
        self.queries: list[tuple[str, tuple | None]] = []

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, query: str, params: tuple | None = None) -> None:
        self.queries.append((" ".join(query.split()), params))


class FakeConnection:
    def __init__(self, fail_on: str | None = None) -> None:
        self.cursor_instance = FakeCursor()
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self.fail_on = fail_on

    def cursor(self) -> FakeCursor:
        if self.fail_on:
            self.cursor_instance.execute = self._fail  # type: ignore[method-assign]
        return self.cursor_instance

    def _fail(self, *args: object) -> None:
        raise RuntimeError(self.fail_on)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


def make_result() -> AnalysisResponse:
    return AnalysisResponse(
        analysis_id="abc123",
        status=AnalysisStatus.DONE,
        images=[
            ImageResult(url="https://x.ro/1.jpg", ai_probability=0.9, signals=["no camera data"]),
            ImageResult(url="https://x.ro/2.jpg", ai_probability=0.1),
        ],
        trust=TrustReport(score=80, checks=[TrustCheck(id="https", passed=True, message="ok")]),
        legal=LegalReport(summary="Fine.", citations=[]),
    )


def test_schema_has_both_tables_and_cascading_foreign_key():
    connection = FakeConnection()

    db.ensure_schema(connection)

    ((query, _),) = connection.cursor_instance.queries
    assert "CREATE TABLE IF NOT EXISTS analyses" in query
    assert "CREATE TABLE IF NOT EXISTS image_results" in query
    assert "CREATE TABLE IF NOT EXISTS image_phashes" in query
    assert "REFERENCES analyses (id) ON DELETE CASCADE" in query
    assert connection.commits == 1


def test_save_analysis_writes_the_analysis_and_one_row_per_image():
    connection = FakeConnection()
    page = PageData(url="https://shop.ro/p", title="Product")

    db.save_analysis(connection, make_result(), page)

    queries = connection.cursor_instance.queries
    assert queries[0][0].startswith("INSERT INTO analyses")
    assert queries[0][1][:5] == ("abc123", "https://shop.ro/p", "Product", "done", 80)
    assert queries[1][0].startswith("DELETE FROM image_results")
    images = [params for query, params in queries if query.startswith("INSERT INTO image_results")]
    assert [(p[1], p[2], p[3]) for p in images] == [
        (0, "https://x.ro/1.jpg", 0.9),
        (1, "https://x.ro/2.jpg", 0.1),
    ]
    assert connection.commits == 1
    assert connection.rollbacks == 0


def test_save_analysis_rolls_back_on_error():
    connection = FakeConnection(fail_on="boom")

    with pytest.raises(RuntimeError):
        db.save_analysis(connection, make_result())

    assert connection.rollbacks == 1
    assert connection.commits == 0


def test_record_does_nothing_without_database_url(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("must not connect")

    monkeypatch.setattr(db, "connect", fail)

    db.record(make_result())


def test_record_saves_and_closes_the_connection(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    get_settings.cache_clear()
    connection = FakeConnection()
    monkeypatch.setattr(db, "connect", lambda: connection)

    db.record(make_result(), PageData(url="https://shop.ro"))

    assert connection.commits == 1
    assert connection.closed is True


def test_record_swallows_database_errors(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    get_settings.cache_clear()

    def down():
        raise OSError("connection refused")

    monkeypatch.setattr(db, "connect", down)

    db.record(make_result())


def test_finished_analysis_is_recorded(monkeypatch, example_page):
    recorded = []
    monkeypatch.setattr(db, "record", lambda result, page=None: recorded.append((result, page)))

    result = analysis.run("id1", PageData.model_validate(example_page))

    assert recorded[0][0] is result
    assert recorded[0][1].url == example_page["url"]


def _alembic_config(output: io.StringIO | None = None) -> Config:
    backend_dir = Path(__file__).resolve().parents[1]
    config = Config(str(backend_dir / "alembic.ini"), stdout=output or io.StringIO())
    config.set_main_option("script_location", str(backend_dir / "migrations"))
    return config


def test_alembic_migrations_generate_expected_tables_and_cascades():
    output = io.StringIO()
    config = _alembic_config(output)
    script = ScriptDirectory.from_config(config)

    assert script.get_heads() == ["0003"]

    command.upgrade(config, "head", sql=True)
    sql = output.getvalue()

    assert "CREATE TABLE IF NOT EXISTS analyses" in sql
    assert "CREATE TABLE IF NOT EXISTS image_results" in sql
    assert "CREATE TABLE users" in sql
    assert "CONSTRAINT uq_users_email UNIQUE (email)" in sql
    assert "lower(btrim(email))" in sql
    assert "password_hash TEXT NOT NULL" in sql
    assert "CREATE TABLE sessions" in sql
    assert "CONSTRAINT uq_sessions_token_hash UNIQUE (token_hash)" in sql
    assert "expires_at TIMESTAMP WITH TIME ZONE NOT NULL" in sql
    assert "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE" in sql
    assert "CREATE TABLE saved_analyses" in sql
    assert "analysis_id TEXT NOT NULL" in sql
    assert "url TEXT NOT NULL" in sql
    assert "title TEXT" in sql
    assert "site TEXT" in sql
    assert "result JSONB NOT NULL" in sql
    assert "saved_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in sql
    assert "CONSTRAINT uq_saved_analyses_user_analysis UNIQUE (user_id, analysis_id)" in sql
    assert "CREATE TABLE IF NOT EXISTS image_phashes" in sql
    assert "analysis_id TEXT NOT NULL" in sql
    assert "listing_url TEXT NOT NULL" in sql
    assert "seller_hash TEXT NOT NULL" in sql
    assert "dhash TEXT NOT NULL" in sql
    assert "phash TEXT NOT NULL" in sql
    assert "seen_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in sql
    assert "seller_key" not in sql  # seller names are never stored in clear


def test_alembic_downgrade_sql_drops_tables_in_reverse_order():
    output = io.StringIO()
    config = _alembic_config(output)

    command.downgrade(config, "0003:base", sql=True)
    sql = output.getvalue()

    for table in (
        "image_phashes",
        "saved_analyses",
        "sessions",
        "users",
        "image_results",
        "analyses",
    ):
        assert "DROP TABLE" in sql and table in sql
    assert sql.index("DROP TABLE image_phashes") < sql.index("DROP TABLE IF EXISTS analyses")
    assert sql.index("DROP TABLE saved_analyses") < sql.index("DROP TABLE users")
    assert sql.index("DROP TABLE sessions") < sql.index("DROP TABLE users")
    assert sql.index("DROP TABLE IF EXISTS image_results") < sql.index(
        "DROP TABLE IF EXISTS analyses"
    )


@pytest.mark.parametrize(
    "url",
    [
        "postgres://postgres:postgres@localhost:5432/constantae",
        "postgresql://postgres:postgres@localhost:5432/constantae",
    ],
)
def test_alembic_offline_accepts_standard_postgres_urls(monkeypatch, url):
    output = io.StringIO()
    config = _alembic_config(output)
    monkeypatch.setenv("DATABASE_URL", url)

    command.upgrade(config, "head", sql=True)

    assert "CREATE TABLE users" in output.getvalue()


def test_db_migrate_requires_database_url():
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
        db.migrate()


def test_db_migrate_and_main_invoke_alembic_upgrade(monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_upgrade(config: Config, revision: str) -> None:
        calls.append((config.get_main_option("sqlalchemy.url") or "", revision))

    monkeypatch.setattr("alembic.command.upgrade", fake_upgrade)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:p%40ss@db:5432/constantae")
    get_settings.cache_clear()

    db.main()

    assert calls == [("postgresql://user:p%40ss@db:5432/constantae", "head")]


# Runs against a real Postgres. Set TEST_DATABASE_URL to run it; it is skipped otherwise.
@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_round_trip_in_a_real_database():
    url = os.environ["TEST_DATABASE_URL"]
    db.migrate(url)
    db.migrate(url)  # running migrations twice is safe
    connection = db.connect(url)
    try:
        db.ensure_schema(connection)
        result = make_result()
        db.save_analysis(connection, result, PageData(url="https://shop.ro/p", title="Product"))
        db.save_analysis(connection, result, PageData(url="https://shop.ro/p", title="Product"))
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status, trust_score, trust->>'score' FROM analyses WHERE id=%s", ("abc123",)
            )
            assert cursor.fetchone() == ("done", 80, "80")
            cursor.execute(
                "SELECT url, ai_probability, signals FROM image_results"
                " WHERE analysis_id=%s ORDER BY position",
                ("abc123",),
            )
            assert cursor.fetchall() == [
                ("https://x.ro/1.jpg", 0.9, ["no camera data"]),
                ("https://x.ro/2.jpg", 0.1, []),
            ]
            cursor.execute("DELETE FROM analyses WHERE id=%s", ("abc123",))
            cursor.execute("SELECT count(*) FROM image_results WHERE analysis_id=%s", ("abc123",))
            assert cursor.fetchone() == (0,)
        connection.commit()
    finally:
        connection.close()


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_accounts_tables_constraints_and_cascades_in_a_real_database():
    import psycopg

    url = os.environ["TEST_DATABASE_URL"]
    db.migrate(url)
    connection = db.connect(url)
    try:
        for bad_email in ("Ana@x.ro", " ana@x.ro ", ""):
            with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
                connection.execute(
                    "INSERT INTO users (email, password_hash) VALUES (%s, %s)",
                    (bad_email, "argon2hash"),
                )

        with connection.transaction():
            row = connection.execute(
                "INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id",
                ("ana@x.ro", "argon2hash-1"),
            ).fetchone()
            assert row is not None
            user_id = row[0]

            with pytest.raises(psycopg.errors.UniqueViolation), connection.transaction():
                connection.execute(
                    "INSERT INTO users (email, password_hash) VALUES (%s, %s)",
                    ("ana@x.ro", "argon2hash-2"),
                )

            other_row = connection.execute(
                "INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id",
                ("other@x.ro", "argon2hash-other"),
            ).fetchone()
            assert other_row is not None
            other_user_id = other_row[0]

            connection.execute(
                "INSERT INTO sessions (user_id, token_hash, expires_at)"
                " VALUES (%s, %s, now() + interval '30 days')",
                (user_id, "sha256-token-1"),
            )
            connection.execute(
                "INSERT INTO sessions (user_id, token_hash, expires_at)"
                " VALUES (%s, %s, now() + interval '30 days')",
                (other_user_id, "sha256-token-other"),
            )

            payload = json.dumps(make_result().model_dump(mode="json", by_alias=True))
            connection.execute(
                "INSERT INTO saved_analyses (user_id, analysis_id, url, title, site, result)"
                " VALUES (%s, %s, %s, %s, %s, %s::jsonb)",
                (user_id, "abc123", "https://shop.ro/p", "Product", "shop.ro", payload),
            )
            with pytest.raises(psycopg.errors.UniqueViolation), connection.transaction():
                connection.execute(
                    "INSERT INTO saved_analyses (user_id, analysis_id, url, title, site, result)"
                    " VALUES (%s, %s, %s, %s, %s, %s::jsonb)",
                    (user_id, "abc123", "https://shop.ro/p", "Product", "shop.ro", payload),
                )

            connection.execute(
                "INSERT INTO saved_analyses (user_id, analysis_id, url, title, site, result)"
                " VALUES (%s, %s, %s, %s, %s, %s::jsonb)",
                (other_user_id, "abc123", "https://shop.ro/p", "Product", "shop.ro", payload),
            )

            connection.execute("DELETE FROM users WHERE id = %s", (user_id,))
            assert connection.execute(
                "SELECT count(*) FROM sessions WHERE user_id = %s", (user_id,)
            ).fetchone() == (0,)
            assert connection.execute(
                "SELECT count(*) FROM saved_analyses WHERE user_id = %s", (user_id,)
            ).fetchone() == (0,)

            assert connection.execute(
                "SELECT count(*) FROM sessions WHERE user_id = %s", (other_user_id,)
            ).fetchone() == (1,)
            assert connection.execute(
                "SELECT count(*) FROM saved_analyses WHERE user_id = %s", (other_user_id,)
            ).fetchone() == (1,)

            connection.execute("DELETE FROM users WHERE id = %s", (other_user_id,))
    finally:
        connection.close()
