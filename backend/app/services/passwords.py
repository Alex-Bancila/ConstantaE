"""Password hashing with Argon2id (owner: David). See docs/accounts.md.

Uses argon2-cffi with its defaults. A password is never logged or returned: callers pass
the plain value straight in from a SecretStr and get back only a hash or a yes/no.
"""

from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()

# Verified against when the email is unknown, so a log-in for an email without an account
# takes as long as one with a wrong password and does not reveal which emails exist.
DUMMY_HASH = _hasher.hash("constantae-dummy-password")


@dataclass(frozen=True)
class Verification:
    ok: bool
    needs_rehash: bool = False


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> Verification:
    """Check a password against its hash. Never raises for a wrong or broken hash."""
    try:
        _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return Verification(ok=False)
    return Verification(ok=True, needs_rehash=_hasher.check_needs_rehash(password_hash))


def burn_dummy_verify(password: str) -> None:
    """Spend the same time as a real check, for an email that has no account."""
    verify_password(DUMMY_HASH, password)
