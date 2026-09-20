"""
Auth module router. Every endpoint just parses the request and delegates to
service.py / oauth.py — no DB access or business logic lives here.

- POST /auth/register
- POST /auth/login              (OAuth2 password flow -> access + refresh token)
- POST /auth/refresh
- POST /auth/forgot-password    (sends reset email via app.tasks.email, BackgroundTasks)
- POST /auth/reset-password
- GET  /auth/google/login       (redirect to Google consent screen)
- GET  /auth/google/callback    (exchange code, create/link user, issue tokens)
"""
from fastapi import APIRouter, BackgroundTasks, Query, status

from app.core.deps import DbSession
from app.modules.auth import oauth, service
from app.modules.auth.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenPair,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    data: RegisterRequest,
    db: DbSession,
    background_tasks: BackgroundTasks,
):
    return await service.register(db, data, background_tasks)


@router.post("/login", response_model=LoginResponse)
async def login(data: LoginRequest, db: DbSession):
    user = await service.authenticate(db, data.email, data.password)
    return service.issue_login_response(user)


@router.post("/refresh", response_model=TokenPair)
async def refresh(data: RefreshRequest, db: DbSession):
    return await service.refresh(db, data.refresh_token)


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(data: ForgotPasswordRequest, db: DbSession, background_tasks: BackgroundTasks):
    await service.request_password_reset(db, background_tasks, data.email)
    return {"detail": "If that email is registered, a reset link has been sent."}


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(data: ResetPasswordRequest, db: DbSession):
    await service.reset_password(db, data.token, data.new_password)


@router.get("/google/login")
async def google_login(
    next_path: str = Query(default="/dashboard", alias="next"),
):
    return await oauth.google_login_redirect(next_path)


@router.get("/google/callback")
async def google_callback(code: str, state: str, db: DbSession):
    return await oauth.google_callback(db, code, state)