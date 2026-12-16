"""Daily housekeeping job that removes expired sessions (owner: Marius)."""

import logging
import threading
from datetime import datetime

from app import db
from app.config import get_settings
from app.services import sessions
from app.services.accounts import AccountStore, PostgresAccountStore

logger = logging.getLogger(__name__)


def cleanup_expired_sessions(
    store: AccountStore | None = None,
    at: datetime | None = None,
) -> int:
    """Deletes sessions whose expiry timestamp is at or before ``at``."""
    cutoff = at or sessions.now()
    if store is not None:
        deleted = store.delete_expired_sessions(cutoff)
        logger.info("Removed %d expired session(s)", deleted)
        return deleted

    if not get_settings().database_url:
        logger.debug("Skipping expired session cleanup: DATABASE_URL is not set")
        return 0

    connection = db.connect()
    try:
        deleted = PostgresAccountStore(connection).delete_expired_sessions(cutoff)
    finally:
        connection.close()
    logger.info("Removed %d expired session(s)", deleted)
    return deleted


def start_daily_session_cleanup(
    interval_seconds: int | None = None,
    stop_event: threading.Event | None = None,
) -> threading.Thread:
    """Starts a daemon thread that cleans up expired sessions once per interval."""
    raw_interval = (
        interval_seconds
        if interval_seconds is not None
        else get_settings().session_cleanup_interval_seconds
    )
    interval = max(1, raw_interval)
    stop = stop_event or threading.Event()

    def _run() -> None:
        while True:
            try:
                cleanup_expired_sessions()
            except Exception:
                logger.exception("Expired session cleanup failed")
            if stop.wait(interval):
                return

    thread = threading.Thread(target=_run, name="session-cleanup", daemon=True)
    thread.start()
    return thread


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    deleted = cleanup_expired_sessions()
    print(f"Removed {deleted} expired session(s).")


if __name__ == "__main__":
    main()
