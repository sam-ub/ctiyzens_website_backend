import json
from unittest.mock import AsyncMock
from urllib.parse import unquote

import pytest

from app.core.exceptions import NotFoundError
from app.models.user import Role
from app.modules.auth import oauth, service
from app.modules.auth.schemas import RegisterRequest


@pytest.mark.asyncio
async def test_register_assigns_selected_published_hub(monkeypatch) -> None:
    db = AsyncMock()
    data = RegisterRequest(
        first_name="Ada",
        last_name="Lovelace",
        email="ada@example.com",
        password="secure-password",
        hub_id=7,
    )
    user = object()

    monkeypatch.setattr(service.repository, "get_by_email", AsyncMock(return_value=None))
    monkeypatch.setattr(
        service.repository,
        "get_published_hub",
        AsyncMock(return_value=object()),
    )
    create_user = AsyncMock(return_value=user)
    monkeypatch.setattr(service.repository, "create_user", create_user)
    monkeypatch.setattr(service, "hash_password", lambda _password: "hashed")

    assert await service.register(db, data) is user
    create_user.assert_awaited_once_with(
        db,
        first_name="Ada",
        last_name="Lovelace",
        email="ada@example.com",
        password_hash="hashed",
        role=Role.RUNNER,
        hub_id=7,
    )
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_register_rejects_unpublished_or_missing_hub(monkeypatch) -> None:
    db = AsyncMock()
    data = RegisterRequest(
        first_name="Ada",
        last_name="Lovelace",
        email="ada@example.com",
        password="secure-password",
        hub_id=999,
    )

    monkeypatch.setattr(service.repository, "get_by_email", AsyncMock(return_value=None))
    monkeypatch.setattr(
        service.repository,
        "get_published_hub",
        AsyncMock(return_value=None),
    )
    create_user = AsyncMock()
    monkeypatch.setattr(service.repository, "create_user", create_user)

    with pytest.raises(NotFoundError, match="selected hub is unavailable"):
        await service.register(db, data)

    create_user.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_google_oauth_state_preserves_only_local_return_paths() -> None:
    state = oauth._state_token("/run/clean-air-run")

    assert oauth._state_next(state) == "/run/clean-air-run"
    assert oauth._safe_next("//attacker.example") == "/dashboard"
    assert oauth._safe_next(r"\attacker.example") == "/dashboard"


def test_google_login_sends_hubless_members_to_choose_hub() -> None:
    class Actor:
        def __init__(self, hub_id, role):
            self.hub_id = hub_id
            self.role = role

    assert oauth._post_login_path(Actor(3, Role.RUNNER), "/run/clean-air") == "/run/clean-air"
    assert oauth._post_login_path(Actor(None, Role.ADMIN), "/dashboard") == "/dashboard"
    assert oauth._post_login_path(Actor(None, Role.HUB_SUPERVISOR), "/dashboard") == "/dashboard"
    assert oauth._post_login_path(Actor(None, Role.RUNNER), "/dashboard") == "/choose-hub"
    assert (
        oauth._post_login_path(Actor(None, Role.RUNNER), "/run/clean-air")
        == "/choose-hub?next=/run/clean-air"
    )


def test_google_session_user_cookie_survives_cookie_encoding(monkeypatch) -> None:
    class Actor:
        id = 12
        first_name = "Ada"
        last_name = "Lovelace"
        email = "ada@example.com"
        role = Role.RUNNER
        hub_id = 3
        whatsapp_number = None
        runner = True
        run_tracker = False
        run_leader = False
        is_active = True
        is_verified = True

    monkeypatch.setattr(
        oauth.service,
        "issue_login_response",
        lambda _user: type("Login", (), {"access_token": "a.b.c", "refresh_token": "d.e.f"})(),
    )

    response = oauth._session_redirect(Actor(), "/dashboard")
    cookies = [
        value.decode()
        for key, value in response.raw_headers
        if key == b"set-cookie"
    ]
    user_cookie = next(c for c in cookies if c.startswith("cityzens-user="))
    raw_value = user_cookie.split(";", 1)[0].removeprefix("cityzens-user=")

    # No quoted/escaped form: the frontend only runs decodeURIComponent.
    assert '"' not in raw_value
    assert json.loads(unquote(raw_value))["email"] == "ada@example.com"
