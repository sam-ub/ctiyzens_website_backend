"""
Shared FastAPI dependencies: DB session, current user, role guards.
Routers depend on these rather than re-implementing auth checks per module.
"""
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token
from app.db.session import get_db
from app.models.user import Role, User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
oauth2_optional_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)

DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(db: DbSession, token: Annotated[str, Depends(oauth2_scheme)]) -> User:
    credentials_error = HTTPException(status.HTTP_401_UNAUTHORIZED, "Could not validate credentials")

    payload = decode_token(token)
    if payload is None or payload.get("type") != "access":
        raise credentials_error

    user_id = payload.get("sub")
    if user_id is None:
        raise credentials_error

    user = await db.get(User, int(user_id))
    if user is None or not user.is_active:
        raise credentials_error

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_optional_current_user(
    db: DbSession,
    token: Annotated[str | None, Depends(oauth2_optional_scheme)],
) -> User | None:
    """Return the signed-in user when a valid bearer token is present.

    Public endpoints use this to add personalized fields without requiring
    authentication or failing anonymous requests.
    """
    if token is None:
        return None
    payload = decode_token(token)
    if payload is None or payload.get("type") != "access":
        return None
    user_id = payload.get("sub")
    if user_id is None:
        return None
    user = await db.get(User, int(user_id))
    return user if user is not None and user.is_active else None


OptionalCurrentUser = Annotated[User | None, Depends(get_optional_current_user)]


def require_role(*allowed_roles: Role):
    """
    Usage: @router.get(..., dependencies=[Depends(require_role(Role.ADMIN, Role.COMMS))])
    """

    async def checker(current_user: CurrentUser) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
        return current_user

    return checker