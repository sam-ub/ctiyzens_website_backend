"""
Auth business logic: register, authenticate, issue/rotate tokens, password
reset. Routers stay thin and call into these functions; all DB access goes
through repository.py, not directly here.
"""
from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, UnauthorizedError
from app.core.security import (
    create_access_token,
    create_password_reset_token,
    create_refresh_token,
    decode_token,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.models.user import Role, User
from app.modules.auth import repository
from app.modules.auth.schemas import LoginResponse, RegisterRequest, TokenPair, UserOut
from app.tasks.email import send_password_reset_email, send_welcome_email


async def register(
    db: AsyncSession,
    data: RegisterRequest,
    background_tasks: BackgroundTasks | None = None,
) -> User:
    if await repository.get_by_email(db, data.email) is not None:
        raise ConflictError("An account with this email already exists.")

    if data.hub_id is not None:
        hub = await repository.get_published_hub(db, data.hub_id)
        if hub is None:
            raise NotFoundError("The selected hub is unavailable.")

    user = await repository.create_user(
        db,
        first_name=data.first_name,
        last_name=data.last_name,
        email=data.email,
        password_hash=hash_password(data.password),
        role=Role.RUNNER,
        hub_id=data.hub_id,
    )
    await db.commit()
    if background_tasks is not None:
        background_tasks.add_task(send_welcome_email, user.email, user.first_name)
    return user


async def authenticate(db: AsyncSession, email: str, password: str) -> User:
    invalid_credentials = UnauthorizedError("Incorrect email or password.")

    user = await repository.get_by_email(db, email)
    if user is None or user.password_hash is None:
        # No account, or a Google-only account with no password set.
        raise invalid_credentials

    if not verify_password(password, user.password_hash):
        raise invalid_credentials

    if not user.is_active:
        raise UnauthorizedError("This account has been deactivated.")

    if needs_rehash(user.password_hash):
        # Successful login on a legacy WordPress hash -> we now know the
        # plaintext, so migrate it to our own bcrypt immediately.
        await repository.update_password_hash(db, user, hash_password(password))

    await repository.update_last_login(db, user)
    await db.commit()
    return user


def issue_token_pair(user: User) -> TokenPair:
    subject = str(user.id)
    return TokenPair(
        access_token=create_access_token(subject),
        refresh_token=create_refresh_token(subject),
    )


def issue_login_response(user: User) -> LoginResponse:
    """Token pair plus the user's own profile (role, name, ...)."""
    return LoginResponse(
        **issue_token_pair(user).model_dump(),
        user=UserOut.model_validate(user),
    )


async def refresh(db: AsyncSession, refresh_token: str) -> TokenPair:
    invalid_token = UnauthorizedError("Invalid or expired refresh token.")

    payload = decode_token(refresh_token)
    if payload is None or payload.get("type") != "refresh":
        raise invalid_token

    user_id = payload.get("sub")
    user = await repository.get_by_id(db, int(user_id)) if user_id else None
    if user is None or not user.is_active:
        raise invalid_token

    # TODO: refresh tokens are currently stateless (not stored/revocable) —
    # a leaked one stays valid until it expires. A DB-backed rotation /
    # denylist table is the natural next hardening step, not implemented yet.
    return issue_token_pair(user)


async def request_password_reset(db: AsyncSession, background_tasks: BackgroundTasks, email: str) -> None:
    user = await repository.get_by_email(db, email)
    if user is None:
        # Deliberately silent — don't reveal whether an email is registered.
        return

    token = create_password_reset_token(str(user.id))
    background_tasks.add_task(send_password_reset_email, user.email, token)


async def reset_password(db: AsyncSession, token: str, new_password: str) -> None:
    invalid_token = UnauthorizedError("Invalid or expired reset token.")

    payload = decode_token(token)
    if payload is None or payload.get("type") != "reset":
        raise invalid_token

    user_id = payload.get("sub")
    user = await repository.get_by_id(db, int(user_id)) if user_id else None
    if user is None:
        raise invalid_token

    await repository.update_password_hash(db, user, hash_password(new_password))
    await db.commit()