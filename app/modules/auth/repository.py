"""
Data-access layer for auth — every direct User query lives here so
service.py stays about business logic, not SQL/ORM details, and router.py
never touches the DB at all.
"""
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.hub import Hub
from app.models.user import User

PUBLISHED_HUB_STATUSES = ("publish", "published", "approved")


async def get_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(func.lower(User.email) == email.strip().lower()))
    return result.scalar_one_or_none()


async def get_by_id(db: AsyncSession, user_id: int) -> User | None:
    return await db.get(User, user_id)


async def get_by_google_sub(db: AsyncSession, google_sub: str) -> User | None:
    result = await db.execute(select(User).where(User.google_sub == google_sub))
    return result.scalar_one_or_none()


async def link_google_account(db: AsyncSession, user: User, google_sub: str) -> None:
    user.google_sub = google_sub
    user.is_verified = True
    await db.flush()


async def get_published_hub(db: AsyncSession, hub_id: int) -> Hub | None:
    result = await db.execute(
        select(Hub).where(
            Hub.id == hub_id,
            Hub.cct_status.in_(PUBLISHED_HUB_STATUSES),
        )
    )
    return result.scalar_one_or_none()


async def create_user(db: AsyncSession, **fields) -> User:
    user = User(**fields)
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user


async def update_password_hash(db: AsyncSession, user: User, password_hash: str) -> None:
    user.password_hash = password_hash
    await db.flush()


async def update_last_login(db: AsyncSession, user: User) -> None:
    user.last_login_at = datetime.now(UTC)
    await db.flush()