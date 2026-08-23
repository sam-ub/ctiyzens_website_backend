"""
Google OAuth flow (authlib), using GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET /
GOOGLE_REDIRECT_URI from app.core.config.settings.

Not implemented yet — GOOGLE_CLIENT_ID/SECRET are still blank in .env, so
there's nothing to test this against. Router endpoints delegate here
already so wiring up the real flow later doesn't touch router.py.
"""
from fastapi import HTTPException, status
from fastapi.responses import RedirectResponse

from app.core.config import settings


async def google_login_redirect() -> RedirectResponse:
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Google OAuth is not configured yet.")
    # TODO: build the Google consent-screen URL (authlib) and redirect to it.
    raise NotImplementedError


async def google_callback(code: str):
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Google OAuth is not configured yet.")
    # TODO: exchange `code` for tokens, verify the ID token, find-or-create
    # the User by google_sub/email, then return an app TokenPair via
    # app.modules.auth.service.issue_token_pair.
    raise NotImplementedError