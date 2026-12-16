"""Storage for accounts and sign-in sessions (owner: David). See docs/accounts.md.

The tables come from migration 0002 (users, sessions). Two stores share one interface:
- PostgresAccountStore, used by the API.
- MemoryAccountStore, used by the tests, which run without a database.

Only hashes are stored: password_hash (Argon2id) and token_hash (SHA-256 of the token).
"""

import threading
import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol

from app.schemas import AnalysisResponse


class EmailTaken(Exception):
    """An account with this email already exists."""


@dataclass(frozen=True)
class UserRecord:
    id: uuid.UUID
    email: str
    password_hash: str
    created_at: datetime


@dataclass(frozen=True)
class SessionRecord:
    id: uuid.UUID
    user_id: uuid.UUID
    expires_at: datetime
    last_used_at: datetime


@dataclass(frozen=True)
class SavedAnalysisRecord:
    id: uuid.UUID
    user_id: uuid.UUID
    analysis_id: str
    url: str
    title: str | None
    site: str | None
    result: dict[str, Any]
    saved_at: datetime


class AccountStore(Protocol):
    def create_user(self, email: str, password_hash: str, at: datetime) -> UserRecord: ...
    def get_user_by_email(self, email: str) -> UserRecord | None: ...
    def get_user(self, user_id: uuid.UUID) -> UserRecord | None: ...
    def update_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None: ...
    def create_session(
        self, user_id: uuid.UUID, token_hash: str, at: datetime, expires_at: datetime
    ) -> SessionRecord: ...
    def get_valid_session(self, token_hash: str, at: datetime) -> SessionRecord | None: ...
    def renew_session(self, session_id: uuid.UUID, at: datetime, expires_at: datetime) -> None: ...
    def delete_session(self, session_id: uuid.UUID) -> None: ...
    def delete_expired_sessions(self, at: datetime) -> int: ...
    def save_analysis(
        self,
        user_id: uuid.UUID,
        analysis_id: str,
        url: str,
        title: str | None,
        site: str | None,
        result: AnalysisResponse,
        saved_at: datetime,
    ) -> tuple[SavedAnalysisRecord, bool]: ...
    def list_saved_analyses(
        self, user_id: uuid.UUID, limit: int, after: tuple[datetime, uuid.UUID] | None
    ) -> list[SavedAnalysisRecord]: ...
    def list_all_saved_analyses(self, user_id: uuid.UUID) -> list[SavedAnalysisRecord]: ...
    def get_saved_analysis(
        self, user_id: uuid.UUID, saved_id: uuid.UUID
    ) -> SavedAnalysisRecord | None: ...
    def delete_saved_analysis(self, user_id: uuid.UUID, saved_id: uuid.UUID) -> bool: ...
    def delete_user(self, user_id: uuid.UUID) -> None: ...


class PostgresAccountStore:
    """Runs each call in its own transaction on one psycopg connection."""

    def __init__(self, connection: Any) -> None:
        self.connection = connection

    def _run(self, query: str, params: tuple, fetch: str | None = None) -> Any:
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(query, params)
                if fetch == "one":
                    result = cursor.fetchone()
                elif fetch == "all":
                    result = cursor.fetchall()
                elif fetch == "rowcount":
                    result = cursor.rowcount
                else:
                    result = None
            self.connection.commit()
            return result
        except Exception:
            self.connection.rollback()
            raise

    def create_user(self, email: str, password_hash: str, at: datetime) -> UserRecord:
        from psycopg.errors import UniqueViolation

        try:
            row = self._run(
                "INSERT INTO users (email, password_hash, created_at) VALUES (%s, %s, %s)"
                " RETURNING id, email, password_hash, created_at",
                (email, password_hash, at),
                fetch="one",
            )
        except UniqueViolation as error:
            raise EmailTaken from error
        return UserRecord(*row)

    def get_user_by_email(self, email: str) -> UserRecord | None:
        row = self._run(
            "SELECT id, email, password_hash, created_at FROM users WHERE email = %s",
            (email,),
            fetch="one",
        )
        return UserRecord(*row) if row else None

    def get_user(self, user_id: uuid.UUID) -> UserRecord | None:
        row = self._run(
            "SELECT id, email, password_hash, created_at FROM users WHERE id = %s",
            (user_id,),
            fetch="one",
        )
        return UserRecord(*row) if row else None

    def update_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None:
        self._run("UPDATE users SET password_hash = %s WHERE id = %s", (password_hash, user_id))

    def create_session(
        self, user_id: uuid.UUID, token_hash: str, at: datetime, expires_at: datetime
    ) -> SessionRecord:
        row = self._run(
            "INSERT INTO sessions (user_id, token_hash, created_at, expires_at, last_used_at)"
            " VALUES (%s, %s, %s, %s, %s) RETURNING id, user_id, expires_at, last_used_at",
            (user_id, token_hash, at, expires_at, at),
            fetch="one",
        )
        return SessionRecord(*row)

    def get_valid_session(self, token_hash: str, at: datetime) -> SessionRecord | None:
        row = self._run(
            "SELECT id, user_id, expires_at, last_used_at FROM sessions"
            " WHERE token_hash = %s AND expires_at > %s",
            (token_hash, at),
            fetch="one",
        )
        return SessionRecord(*row) if row else None

    def renew_session(self, session_id: uuid.UUID, at: datetime, expires_at: datetime) -> None:
        self._run(
            "UPDATE sessions SET last_used_at = %s, expires_at = %s WHERE id = %s",
            (at, expires_at, session_id),
        )

    def delete_session(self, session_id: uuid.UUID) -> None:
        self._run("DELETE FROM sessions WHERE id = %s", (session_id,))

    def delete_expired_sessions(self, at: datetime) -> int:
        return self._run("DELETE FROM sessions WHERE expires_at <= %s", (at,), fetch="rowcount")

    def save_analysis(
        self,
        user_id: uuid.UUID,
        analysis_id: str,
        url: str,
        title: str | None,
        site: str | None,
        result: AnalysisResponse,
        saved_at: datetime,
    ) -> tuple[SavedAnalysisRecord, bool]:
        from psycopg.types.json import Jsonb

        result_json = result.model_dump(mode="json", by_alias=True)
        for _ in range(2):
            row = self._run(
                "INSERT INTO saved_analyses"
                " (user_id, analysis_id, url, title, site, result, saved_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (user_id, analysis_id) DO NOTHING"
                " RETURNING id, user_id, analysis_id, url, title, site, result, saved_at",
                (user_id, analysis_id, url, title, site, Jsonb(result_json), saved_at),
                fetch="one",
            )
            if row is not None:
                return SavedAnalysisRecord(*row), True
            row = self._run(
                "SELECT id, user_id, analysis_id, url, title, site, result, saved_at"
                " FROM saved_analyses WHERE user_id = %s AND analysis_id = %s",
                (user_id, analysis_id),
                fetch="one",
            )
            if row is not None:
                return SavedAnalysisRecord(*row), False
        raise RuntimeError("Concurrent delete prevented saving analysis")

    def list_saved_analyses(
        self, user_id: uuid.UUID, limit: int, after: tuple[datetime, uuid.UUID] | None
    ) -> list[SavedAnalysisRecord]:
        if after is None:
            rows = self._run(
                "SELECT id, user_id, analysis_id, url, title, site, result, saved_at"
                " FROM saved_analyses WHERE user_id = %s"
                " ORDER BY saved_at DESC, id DESC LIMIT %s",
                (user_id, limit),
                fetch="all",
            )
        else:
            saved_at, saved_id = after
            rows = self._run(
                "SELECT id, user_id, analysis_id, url, title, site, result, saved_at"
                " FROM saved_analyses WHERE user_id = %s"
                " AND (saved_at, id) < (%s, %s)"
                " ORDER BY saved_at DESC, id DESC LIMIT %s",
                (user_id, saved_at, saved_id, limit),
                fetch="all",
            )
        return [SavedAnalysisRecord(*row) for row in rows]

    def get_saved_analysis(
        self, user_id: uuid.UUID, saved_id: uuid.UUID
    ) -> SavedAnalysisRecord | None:
        row = self._run(
            "SELECT id, user_id, analysis_id, url, title, site, result, saved_at"
            " FROM saved_analyses WHERE user_id = %s AND id = %s",
            (user_id, saved_id),
            fetch="one",
        )
        return SavedAnalysisRecord(*row) if row else None

    def delete_saved_analysis(self, user_id: uuid.UUID, saved_id: uuid.UUID) -> bool:
        return bool(
            self._run(
                "DELETE FROM saved_analyses WHERE user_id = %s AND id = %s",
                (user_id, saved_id),
                fetch="rowcount",
            )
        )

    def list_all_saved_analyses(self, user_id: uuid.UUID) -> list[SavedAnalysisRecord]:
        rows = self._run(
            "SELECT id, user_id, analysis_id, url, title, site, result, saved_at"
            " FROM saved_analyses WHERE user_id = %s"
            " ORDER BY saved_at DESC, id DESC",
            (user_id,),
            fetch="all",
        )
        return [SavedAnalysisRecord(*row) for row in rows]

    def delete_user(self, user_id: uuid.UUID) -> None:
        self._run("DELETE FROM users WHERE id = %s", (user_id,))


class MemoryAccountStore:
    """In-memory store with the same behaviour, for tests and local runs without Postgres."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.users: dict[uuid.UUID, UserRecord] = {}
        # token_hash -> session
        self.sessions: dict[str, SessionRecord] = {}
        self.saved_analyses: dict[uuid.UUID, dict[uuid.UUID, SavedAnalysisRecord]] = {}

    def create_user(self, email: str, password_hash: str, at: datetime) -> UserRecord:
        with self._lock:
            if any(user.email == email for user in self.users.values()):
                raise EmailTaken
            user = UserRecord(uuid.uuid4(), email, password_hash, at)
            self.users[user.id] = user
            return user

    def get_user_by_email(self, email: str) -> UserRecord | None:
        return next((u for u in self.users.values() if u.email == email), None)

    def get_user(self, user_id: uuid.UUID) -> UserRecord | None:
        return self.users.get(user_id)

    def update_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None:
        with self._lock:
            self.users[user_id] = replace(self.users[user_id], password_hash=password_hash)

    def create_session(
        self, user_id: uuid.UUID, token_hash: str, at: datetime, expires_at: datetime
    ) -> SessionRecord:
        with self._lock:
            session = SessionRecord(uuid.uuid4(), user_id, expires_at, at)
            self.sessions[token_hash] = session
            return session

    def get_valid_session(self, token_hash: str, at: datetime) -> SessionRecord | None:
        session = self.sessions.get(token_hash)
        if session is None or session.expires_at <= at or session.user_id not in self.users:
            return None
        return session

    def renew_session(self, session_id: uuid.UUID, at: datetime, expires_at: datetime) -> None:
        with self._lock:
            for key, session in self.sessions.items():
                if session.id == session_id:
                    self.sessions[key] = replace(session, last_used_at=at, expires_at=expires_at)

    def delete_session(self, session_id: uuid.UUID) -> None:
        with self._lock:
            for key in [k for k, s in self.sessions.items() if s.id == session_id]:
                del self.sessions[key]

    def delete_expired_sessions(self, at: datetime) -> int:
        with self._lock:
            expired = [k for k, s in self.sessions.items() if s.expires_at <= at]
            for key in expired:
                del self.sessions[key]
            return len(expired)

    def save_analysis(
        self,
        user_id: uuid.UUID,
        analysis_id: str,
        url: str,
        title: str | None,
        site: str | None,
        result: AnalysisResponse,
        saved_at: datetime,
    ) -> tuple[SavedAnalysisRecord, bool]:
        with self._lock:
            user_pages = self.saved_analyses.setdefault(user_id, {})
            for record in user_pages.values():
                if record.analysis_id == analysis_id:
                    return record, False
            record = SavedAnalysisRecord(
                id=uuid.uuid4(),
                user_id=user_id,
                analysis_id=analysis_id,
                url=url,
                title=title,
                site=site,
                result=result.model_dump(mode="json", by_alias=True),
                saved_at=saved_at,
            )
            user_pages[record.id] = record
            return record, True

    def list_saved_analyses(
        self, user_id: uuid.UUID, limit: int, after: tuple[datetime, uuid.UUID] | None
    ) -> list[SavedAnalysisRecord]:
        rows = self.list_all_saved_analyses(user_id)
        if after is not None:
            saved_at, saved_id = after
            rows = [row for row in rows if (row.saved_at, row.id) < (saved_at, saved_id)]
        return rows[:limit]

    def list_all_saved_analyses(self, user_id: uuid.UUID) -> list[SavedAnalysisRecord]:
        with self._lock:
            rows = list(self.saved_analyses.get(user_id, {}).values())
        rows.sort(key=lambda row: (row.saved_at, row.id), reverse=True)
        return rows

    def get_saved_analysis(
        self, user_id: uuid.UUID, saved_id: uuid.UUID
    ) -> SavedAnalysisRecord | None:
        with self._lock:
            return self.saved_analyses.get(user_id, {}).get(saved_id)

    def delete_saved_analysis(self, user_id: uuid.UUID, saved_id: uuid.UUID) -> bool:
        with self._lock:
            user_pages = self.saved_analyses.get(user_id)
            if user_pages is None or saved_id not in user_pages:
                return False
            del user_pages[saved_id]
            return True

    def delete_user(self, user_id: uuid.UUID) -> None:
        with self._lock:
            self.users.pop(user_id, None)
            for token_hash, session in list(self.sessions.items()):
                if session.user_id == user_id:
                    del self.sessions[token_hash]
            self.saved_analyses.pop(user_id, None)
