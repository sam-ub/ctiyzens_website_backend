"""
Alembic environment. Pulls the DB URL and target metadata from the app itself
so there's a single source of truth (app/core/config.py, app/db/base.py) —
nothing DB-related is duplicated here.

Local dev (.env POSTGRES_HOST=127.0.0.1/localhost): connects directly, no
SSL, exactly like the running app does.

RDS (.env POSTGRES_HOST=the real ubdb-2 hostname): that instance isn't
publicly accessible, so by default this connects through the SSH tunnel to
the bastion (ub-dev-new), same as UrbanBetter/generate_models.py:

    ssh -i ub-data-sshkey.pem -N -L 15432:<rds-host>:5432 ubuntu@<bastion>

RDS also requires SSL (pg_hba.conf is hostssl-only) — global-bundle.pem
(copied into this project's root) is the trusted CA. Through the tunnel we
use sslmode=verify-ca (validates the cert is genuinely AWS-signed, but
skips hostname matching, since the hostname you connect to is 127.0.0.1,
not the name embedded in the cert). Pass -x direct=1 to connect straight to
POSTGRES_HOST instead (only works from inside the VPC), which uses the
stricter sslmode=verify-full.

Usage:
    alembic revision --autogenerate -m "..."        # local, or RDS via tunnel on default localhost:15432
    alembic -x host=X -x port=Y revision ...          # override the tunnel host/port
    alembic -x direct=1 upgrade head                  # RDS straight to POSTGRES_HOST (inside VPC only)

Deliberately NOT using config.set_main_option("sqlalchemy.url", ...) —
Alembic's Config stores that value in a Python ConfigParser, which treats
"%" as the start of an interpolation sequence. Our RDS passwords are
URL-encoded (quote_plus) and routinely contain literal "%XX" sequences,
which ConfigParser then fails to parse. Building the engine directly from
a plain Python string sidesteps that whole class of escaping issues.
"""

from logging.config import fileConfig
from pathlib import Path
from urllib.parse import quote_plus

from sqlalchemy import create_engine, pool

from alembic import context
from app.core.config import settings
from app.db.base import Base

# import all model modules here so their tables register on Base.metadata
# before autogenerate compares against them.
from app.models import (  # noqa: F401
    aircast,
    feedback,
    hub,
    hub_page,
    project,
    run,
    spotteron,
    training,
    training_reflection,
    user,
)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

CA_BUNDLE_PATH = Path(__file__).parent.parent / "global-bundle.pem"

target_metadata = Base.metadata

# Owned by the PostGIS extension, not by our models. Without this,
# autogenerate proposes dropping them.
EXTENSION_TABLES = {"spatial_ref_sys"}


def include_object(object_, name, type_, reflected, compare_to) -> bool:
    return not (type_ == "table" and name in EXTENSION_TABLES)


def _build_url() -> str:
    if settings.POSTGRES_HOST in ("127.0.0.1", "localhost"):
        return settings.database_url_sync

    x_args = context.get_x_argument(as_dictionary=True)
    direct = x_args.get("direct") is not None

    user_ = quote_plus(settings.POSTGRES_USER)
    password = quote_plus(settings.POSTGRES_PASSWORD)

    if direct:
        host, port, sslmode = (
            settings.POSTGRES_HOST,
            settings.POSTGRES_PORT,
            "verify-full",
        )
    else:
        host = x_args.get("host", "127.0.0.1")
        port = x_args.get("port", "15432")
        sslmode = "verify-ca"

    if not CA_BUNDLE_PATH.exists():
        raise FileNotFoundError(
            f"Missing {CA_BUNDLE_PATH} — needed for sslmode={sslmode}"
        )

    return (
        f"postgresql+psycopg2://{user_}:{password}@{host}:{port}/{settings.POSTGRES_DB}"
        f"?sslmode={sslmode}&sslrootcert={quote_plus(str(CA_BUNDLE_PATH))}"
    )


def run_migrations_offline() -> None:
    context.configure(
        url=_build_url(),
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(_build_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
