"""Sign-up, log-in, log-out and GET /me (owner: David). See docs/accounts.md, issue #78.

Rules this module keeps:
- A wrong password and an unknown email give the same 401, and take about the same time.
- Failed log-ins are limited per email and per IP by Marius's limiter (429 + Retry-After).
- Passwords and tokens never appear in a log line or an error. The token is returned once.
"""

import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.api.deps import CurrentSession, current_session, get_store
from app.schemas import AuthResponse, AuthUser, Credentials, User
from app.services import passwords, rate_limit, sessions
from app.services.accounts import AccountStore, EmailTaken, UserRecord

logger = logging.getLogger(__name__)

router = APIRouter(tags=["accounts"])

Store = Annotated[AccountStore, Depends(get_store)]
Current = Annotated[CurrentSession, Depends(current_session)]

INVALID_CREDENTIALS = "Invalid email or password"
EMAIL_TAKEN = "Email already registered"


def _start_session(store: AccountStore, user: UserRecord, at: datetime) -> AuthResponse:
    token = sessions.new_token()
    session = store.create_session(user.id, sessions.hash_token(token), at, sessions.new_expiry(at))
    return AuthResponse(
        token=token,
        expires_at=session.expires_at,
        user=AuthUser(id=user.id, email=user.email),
    )


@router.post("/auth/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup(credentials: Credentials, request: Request, store: Store) -> AuthResponse:
    email = credentials.email
    ip = rate_limit.get_client_ip(request)
    rate_limit.check_login_rate_limit(email, ip)

    at = sessions.now()
    password_hash = passwords.hash_password(credentials.password.get_secret_value())
    try:
        user = store.create_user(email, password_hash, at)
    except EmailTaken:
        # Sign-up cannot hide that an email is taken, but repeated tries count as failures.
        rate_limit.record_failed_login(email, ip)
        logger.info("Sign-up refused: email already registered")
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN) from None

    logger.info("Signed up user %s", user.id)
    return _start_session(store, user, at)


@router.post("/auth/login", response_model=AuthResponse)
def login(credentials: Credentials, request: Request, store: Store) -> AuthResponse:
    email = credentials.email
    password = credentials.password.get_secret_value()
    ip = rate_limit.get_client_ip(request)
    rate_limit.check_login_rate_limit(email, ip)

    user = store.get_user_by_email(email)
    if user is None:
        passwords.burn_dummy_verify(password)
        verified = passwords.Verification(ok=False)
    else:
        verified = passwords.verify_password(user.password_hash, password)

    if user is None or not verified.ok:
        rate_limit.record_failed_login(email, ip)
        logger.info("Log-in failed")
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            INVALID_CREDENTIALS,
            headers={"WWW-Authenticate": "Bearer"},
        )

    if verified.needs_rehash:
        store.update_password_hash(user.id, passwords.hash_password(password))
    rate_limit.clear_failed_login(email)

    at = sessions.now()
    store.delete_expired_sessions(at)
    logger.info("Logged in user %s", user.id)
    return _start_session(store, user, at)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(current: Current, store: Store) -> Response:
    store.delete_session(current.session.id)
    logger.info("Logged out user %s", current.user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=User)
def me(current: Current) -> User:
    user = current.user
    return User(id=user.id, email=user.email, created_at=user.created_at)
