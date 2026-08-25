"""
Logging setup. Called once from main.py on startup.
"""
import logging

from app.core.config import settings


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.DEBUG if settings.DEBUG else logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )

    # When SQL_ECHO is on, SQLAlchemy attaches its own handler directly to
    # this logger *and* the record still propagates up to the root handler
    # above — without this it prints every query twice, in two different
    # formats.
    logging.getLogger("sqlalchemy.engine").propagate = False

    # Which DB, and whether the connection is encrypted, up front — a
    # plaintext connection to RDS fails with an opaque "no pg_hba.conf entry
    # ... no encryption" only once the first query runs, so surface it here
    # instead. Never log the password.
    logging.getLogger(__name__).info(
        "DB: host=%s port=%s db=%s sslmode=%s",
        settings.POSTGRES_HOST,
        settings.POSTGRES_PORT,
        settings.POSTGRES_DB,
        settings.effective_sslmode,
    )
