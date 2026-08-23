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
