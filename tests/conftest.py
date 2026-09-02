"""Shared test configuration.

Database-backed fixtures still need a dedicated Postgres test strategy. The
defaults below allow schema, model, and service-unit tests to import the app
without reading developer credentials or opening a database connection.
"""

import os

os.environ.setdefault("POSTGRES_HOST", "localhost")
os.environ.setdefault("POSTGRES_PORT", "5432")
os.environ.setdefault("POSTGRES_USER", "cityzens_test")
os.environ.setdefault("POSTGRES_PASSWORD", "cityzens_test")
os.environ.setdefault("POSTGRES_DB", "cityzens_test")
os.environ.setdefault("JWT_SECRET_KEY", "test-only-secret")
os.environ["ENVIRONMENT"] = "test"
os.environ["DEBUG"] = "false"
os.environ["SQL_ECHO"] = "false"
