"""Shared FastAPI dependencies for the account endpoints (owner: David)."""

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app import db
from app.config import get_settings
from app.services import sessions
from app.services.accounts import AccountStore, PostgresAccountStore, SessionRecord, UserRecord
from app.services.rate_limit import extract_bearer_token

logger = logging.getLogger(__name__)

NOT_AUTHENTICATED = "Not authenticated"


def get_store() -> Iterator[AccountStore]:
    """One Postgres connection per request. Accounts need a database: 503 without one."""
    if not get_settings().database_url:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Accounts are not available")
    connection = db.connect()
    try:
        yield PostgresAccountStore(connection)
    finally:
        connection.close()


@dataclass(frozen=True)
class CurrentSession:
    session: SessionRecord
    user: UserRecord


def _unauthorized() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        NOT_AUTHENTICATED,
        headers={"WWW-Authenticate": "Bearer"},
    )


def current_session(
    request: Request, store: Annotated[AccountStore, Depends(get_store)]
) -> CurrentSession:
    """The signed-in user's session. 401 for a missing, unknown, expired or logged-out token.

    Renews the session's expiry when it is used, at most once per
    SESSION_RENEW_AFTER_SECONDS, so most requests do no write.
    """
    token = extract_bearer_token(request)
    if not token:
        raise _unauthorized()
    at = sessions.now()
    session = store.get_valid_session(sessions.hash_token(token), at)
    if session is None:
        raise _unauthorized()
    user = store.get_user(session.user_id)
    if user is None:
        raise _unauthorized()
    if sessions.needs_renewal(session.last_used_at, at):
        expires_at = sessions.new_expiry(at)
        store.renew_session(session.id, at, expires_at)
    return CurrentSession(session=session, user=user)
