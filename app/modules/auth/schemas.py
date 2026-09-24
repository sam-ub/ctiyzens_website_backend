"""
Pydantic request/response schemas for the auth module.
"""
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    """Account details plus the user's optional nearest published hub."""

    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    hub_id: int | None = Field(default=None, gt=0)
    # bcrypt only uses the first 72 bytes of a password — capped here so
    # nothing past that point is silently ignored. (Bytes, not characters:
    # multi-byte UTF-8 passwords could still exceed 72 bytes under 72
    # chars; app.core.security truncates defensively either way.)
    password: str = Field(min_length=8, max_length=72)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    first_name: str
    last_name: str
    email: str
    role: str
    hub_id: int | None
    whatsapp_number: str | None
    sex: str = "unknown"
    user_location_country: str | None = None
    short_bio: str | None = None
    profile_photo_url: str | None = None
    runner: bool
    run_tracker: bool
    run_leader: bool
    is_active: bool
    is_verified: bool


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class LoginResponse(TokenPair):
    """Tokens plus who just logged in — the client needs the role to decide
    what to render, and the name to display, without a second round-trip.

    /auth/refresh deliberately keeps returning a bare TokenPair: by then the
    client already knows who the user is and only needs fresh tokens.
    """

    user: UserOut


class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=72)