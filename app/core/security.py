"""
Password hashing/verification and JWT helpers. Used by app.core.deps and
app.modules.auth — no route or service should touch jose/bcrypt/passlib
directly.

Password verification has to handle three formats, because user_profiles
was seeded from a live WordPress export:
  - "$wp$2y$..."      WordPress 6.8+: HMAC-SHA384 pre-hash, then bcrypt.
                       Not plain bcrypt — verifying it directly against the
                       bcrypt hash without the pre-hash step would always
                       fail.
  - "$P$..." / "$H$..." older WordPress phpass format.
  - anything else      our own hashes — plain bcrypt, used for all new
                       registrations and for anyone migrated off WordPress
                       hashing (see needs_rehash()).

Our own bcrypt hashing/verifying calls the `bcrypt` library directly rather
than going through passlib's CryptContext. passlib (unmaintained since
2020) runs an internal self-test the first time its bcrypt handler is used
that itself crashes against bcrypt>=4.0's stricter 72-byte handling —
unrelated to any real password, but fatal on every first hash/verify call.
Only phpass (a separate, unaffected passlib handler) still goes through
passlib.
"""

import base64
import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from jose import JWTError, jwt
from passlib.hash import phpass

from app.core.config import settings

# bcrypt hard-fails above 72 bytes (pre-4.0 it silently truncated instead).
# Pydantic schemas already cap password length well under this, but this
# is a defensive backstop for any other caller.
_BCRYPT_MAX_BYTES = 72


def _bcrypt_bytes(password: str) -> bytes:
    return password.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def hash_password(password: str) -> str:
    """Hash a new password with plain bcrypt. Never used to (re)produce a
    WordPress-style hash — new registrations and rehashes-on-login both go
    through here."""
    return bcrypt.hashpw(_bcrypt_bytes(password), bcrypt.gensalt()).decode("utf-8")


def _wp_pre_hash(plain_password: str) -> bytes:
    """Base64-encoded HMAC-SHA384 of the password, keyed with 'wp-sha384'."""
    digest = hmac.new(
        b"wp-sha384", plain_password.encode("utf-8"), hashlib.sha384
    ).digest()
    return base64.b64encode(digest)


def _verify_wp_password(plain_password: str, wp_hash: str) -> bool:
    """
    Verify against WordPress 6.8+ format: $wp$2y$...
    (HMAC-SHA-384 pre-hash, then bcrypt)
    """
    if not wp_hash.startswith("$wp"):
        raise ValueError("Not a $wp format hash")

    actual_bcrypt_hash = wp_hash[len("$wp") :]  # strip the $wp prefix -> $2y$...

    # WordPress trims the password when hashing but not when checking, so a
    # stored hash may correspond to the trimmed form.
    for candidate in (plain_password, plain_password.strip()):
        if bcrypt.checkpw(_wp_pre_hash(candidate), actual_bcrypt_hash.encode("utf-8")):
            return True

    return False


def _verify_phpass_password(plain_password: str, wp_hash: str) -> bool:
    """Verify against old phpass format: $P$... / $H$..."""
    return phpass.verify(plain_password, wp_hash)


def verify_password(plain_password: str, stored_hash: str) -> bool:
    """
    Verify a plaintext password against whatever format is actually stored
    on the user — dispatches by prefix so callers never need to know which
    format a given user has.
    """
    if stored_hash.startswith("$wp"):
        return _verify_wp_password(plain_password, stored_hash)
    if stored_hash.startswith("$P$") or stored_hash.startswith("$H$"):
        return _verify_phpass_password(plain_password, stored_hash)
    return bcrypt.checkpw(_bcrypt_bytes(plain_password), stored_hash.encode("utf-8"))


def needs_rehash(stored_hash: str) -> bool:
    """True for anything still in a WordPress format — the auth service
    should re-hash these to plain bcrypt right after a successful verify."""
    return (
        stored_hash.startswith("$wp")
        or stored_hash.startswith("$P$")
        or stored_hash.startswith("$H$")
    )


def create_access_token(
    subject: str, extra_claims: dict[str, Any] | None = None
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload = {"sub": subject, "exp": expire, "type": "access", **(extra_claims or {})}
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def create_refresh_token(subject: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    )
    payload = {"sub": subject, "exp": expire, "type": "refresh"}
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def create_password_reset_token(subject: str) -> str:
    # Deliberately short-lived and its own "type" so it can't be reused as
    # an access/refresh token even if it leaked.
    expire = datetime.now(timezone.utc) + timedelta(minutes=30)
    payload = {"sub": subject, "exp": expire, "type": "reset"}
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def create_websocket_ticket(subject: str) -> str:
    """Mint a one-minute ticket so browser code never receives the access token."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=1)
    payload = {"sub": subject, "exp": expire, "type": "websocket"}
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def decode_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
    except JWTError:
        return None
