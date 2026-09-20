"""Google OpenID Connect login with a signed return-path state."""

import datetime
import json
from urllib.parse import quote, urlencode

import httpx
from fastapi import HTTPException, status
from fastapi.responses import RedirectResponse
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.user import Role, User
from app.modules.auth import repository, service
from app.modules.auth.schemas import UserOut

_GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_TOKEN_INFO_URL = "https://oauth2.googleapis.com/tokeninfo"
_STATE_LIFETIME = datetime.timedelta(minutes=10)


def _configured() -> None:
    if not all(
        (
            settings.GOOGLE_CLIENT_ID,
            settings.GOOGLE_CLIENT_SECRET,
            settings.GOOGLE_REDIRECT_URI,
        )
    ):
        raise HTTPException(
            status.HTTP_501_NOT_IMPLEMENTED,
            "Google OAuth is not configured yet.",
        )


def _safe_next(value: str | None) -> str:
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/dashboard"
    return value


_NETWORK_ROLES_WITHOUT_HUB = {Role.ADMIN, Role.HUB_SUPERVISOR}


def _post_login_path(user: User, next_path: str) -> str:
    """Send hub-less members to choose a hub before the rest of the app."""
    destination = _safe_next(next_path)
    if user.hub_id is not None or user.role in _NETWORK_ROLES_WITHOUT_HUB:
        return destination
    if destination in {"/choose-hub", "/dashboard"}:
        return "/choose-hub"
    return f"/choose-hub?next={quote(destination, safe='/')}"


def _state_token(next_path: str) -> str:
    now = datetime.datetime.now(datetime.UTC)
    return jwt.encode(
        {
            "type": "google_oauth_state",
            "next": _safe_next(next_path),
            "iat": now,
            "exp": now + _STATE_LIFETIME,
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def _state_next(state: str) -> str:
    try:
        payload = jwt.decode(
            state,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
    except JWTError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid OAuth state.") from exc
    if payload.get("type") != "google_oauth_state":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid OAuth state.")
    return _safe_next(payload.get("next"))


async def google_login_redirect(next_path: str = "/dashboard") -> RedirectResponse:
    _configured()
    query = urlencode(
        {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "response_type": "code",
            "scope": "openid email profile",
            "state": _state_token(next_path),
            "prompt": "select_account",
        }
    )
    return RedirectResponse(f"{_GOOGLE_AUTHORIZE_URL}?{query}")


async def _google_profile(code: str) -> dict:
    async with httpx.AsyncClient(timeout=15) as client:
        token_response = await client.post(
            _GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
        )
        if token_response.is_error:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Google authorization could not be completed.",
            )
        id_token = token_response.json().get("id_token")
        if not id_token:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google did not return an ID token.")
        profile_response = await client.get(
            _GOOGLE_TOKEN_INFO_URL,
            params={"id_token": id_token},
        )
        if profile_response.is_error:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google ID token is invalid.")
    profile = profile_response.json()
    if profile.get("aud") != settings.GOOGLE_CLIENT_ID:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google ID token audience is invalid.")
    if profile.get("email_verified") not in (True, "true"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google email is not verified.")
    return profile


async def _find_or_create_user(db: AsyncSession, profile: dict) -> User:
    google_sub = str(profile.get("sub") or "")
    email = str(profile.get("email") or "").strip().casefold()
    if not google_sub or not email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google profile is incomplete.")

    user = await repository.get_by_google_sub(db, google_sub)
    if user is None:
        user = await repository.get_by_email(db, email)
        if user is not None:
            if user.google_sub and user.google_sub != google_sub:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "This email is linked to another Google account.",
                )
            await repository.link_google_account(db, user, google_sub)
        else:
            first_name = str(profile.get("given_name") or "").strip() or "Cityzens"
            last_name = str(profile.get("family_name") or "").strip() or "Member"
            user = await repository.create_user(
                db,
                first_name=first_name,
                last_name=last_name,
                email=email,
                password_hash=None,
                google_sub=google_sub,
                role=Role.RUNNER,
                is_verified=True,
            )
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been deactivated.")
    await repository.update_last_login(db, user)
    await db.commit()
    await db.refresh(user)
    return user


def _session_redirect(user: User, next_path: str) -> RedirectResponse:
    login = service.issue_login_response(user)
    target = f"{settings.FRONTEND_URL.rstrip('/')}{_post_login_path(user, next_path)}"
    response = RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)
    secure = settings.FRONTEND_URL.startswith("https://")
    cookie_options = {
        "httponly": True,
        "secure": secure,
        "samesite": "lax",
        "path": "/",
    }
    response.set_cookie(
        "cityzens-access-token",
        login.access_token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        **cookie_options,
    )
    response.set_cookie(
        "cityzens-refresh-token",
        login.refresh_token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        **cookie_options,
    )
    # Percent-encoded, not raw JSON: http.cookies would otherwise wrap the
    # value in double quotes and escape "," as \054, and the frontend reads
    # this cookie with decodeURIComponent (the same encoding its own login
    # action writes), so raw JSON comes back unparseable and the session
    # silently looks empty.
    response.set_cookie(
        "cityzens-user",
        quote(json.dumps(UserOut.model_validate(user).model_dump()), safe=""),
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        **cookie_options,
    )
    return response


async def google_callback(
    db: AsyncSession,
    code: str,
    state: str,
) -> RedirectResponse:
    _configured()
    next_path = _state_next(state)
    profile = await _google_profile(code)
    user = await _find_or_create_user(db, profile)
    return _session_redirect(user, next_path)