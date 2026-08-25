"""
Async engine + session factory. get_db() is the FastAPI dependency every
router uses to get a scoped AsyncSession.
"""
import ssl
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import CA_BUNDLE_PATH, settings


def _build_connect_args() -> dict:
    """asyncpg (unlike psycopg2) makes a plain, unencrypted connection by
    default — RDS's pg_hba.conf is SSL-only, so this has to be explicit.
    See Settings.effective_sslmode for how the mode is chosen."""
    sslmode = settings.effective_sslmode
    if sslmode == "disable":
        return {}

    if not CA_BUNDLE_PATH.exists():
        raise RuntimeError(f"sslmode={sslmode!r} but {CA_BUNDLE_PATH} is missing")

    ctx = ssl.create_default_context(cafile=str(CA_BUNDLE_PATH))
    if sslmode == "verify-ca":
        # Validates the cert is genuinely AWS-signed, but skips hostname
        # matching — needed through the SSH tunnel, where you connect to
        # 127.0.0.1, not the hostname embedded in the cert.
        ctx.check_hostname = False
    elif sslmode != "verify-full":
        raise RuntimeError(f"Unsupported POSTGRES_SSLMODE: {sslmode!r}")

    return {"ssl": ctx}


engine = create_async_engine(
    settings.database_url,
    echo=settings.SQL_ECHO,
    pool_pre_ping=True,
    connect_args=_build_connect_args(),
)

AsyncSessionLocal = async_sessionmaker(bind=engine, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session