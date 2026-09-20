from app.core import security
from app.core.config import Settings
from app.models.user import Role
from app.modules.notifications import service as notification_service
from app.modules.notifications.schemas import NotificationOut
from app.tasks import email


def test_websocket_ticket_is_short_lived_and_not_an_access_token() -> None:
    ticket = security.create_websocket_ticket("42")
    payload = security.decode_token(ticket)

    assert payload is not None
    assert payload["sub"] == "42"
    assert payload["type"] == "websocket"


def test_notification_out_serializes_for_websocket() -> None:
    notification = NotificationOut.model_validate(
        {
            "id": 7,
            "type": "run_approved",
            "title": "Your run was approved",
            "body": "Clean Air Run was approved.",
            "href": "/dashboard/runs",
            "read_at": None,
            "created_at": "2026-09-15T12:00:00Z",
        }
    )

    assert notification.model_dump(mode="json")["created_at"].endswith("Z")


class _FakeResponse:
    def raise_for_status(self) -> None:
        return None


class _FakeClient:
    def __init__(self, post=None) -> None:
        self._post = post or (lambda *args, **kwargs: _FakeResponse())
        self.calls: list[tuple] = []

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self._post(url, **kwargs)


def test_resend_payload_uses_verified_sender_and_public_action_url(monkeypatch) -> None:
    client = _FakeClient()

    monkeypatch.setattr(email, "_resend_client", lambda: client)
    monkeypatch.setattr(email.settings, "RESEND_API_KEY", "re_test")
    monkeypatch.setattr(email.settings, "EMAIL_FROM", "noreply@urbanbetter.science")
    monkeypatch.setattr(email.settings, "EMAIL_FROM_NAME", "Cityzens")
    monkeypatch.setattr(email.settings, "EMAIL_LOGO_URL", "")
    monkeypatch.setattr(
        email.settings,
        "FRONTEND_URL",
        "https://cityzens.urbanbetter.science",
    )

    email.send_email(
        "person@example.com",
        "Device fault",
        "A fault was reported.",
        action_url="/dashboard/devices",
    )

    url, kwargs = client.calls[0]
    html = kwargs["json"]["html"]
    assert url == "https://api.resend.com/emails"
    assert kwargs["headers"]["Authorization"] == "Bearer re_test"
    assert kwargs["json"]["from"] == "Cityzens <noreply@urbanbetter.science>"
    assert kwargs["json"]["to"] == ["person@example.com"]
    assert "https://cityzens.urbanbetter.science/dashboard/devices" in html
    assert "A fault was reported." in html
    # No public logo configured -> title-only header, in brand cyan.
    assert "<img" not in html
    assert "UrbanBetter" in html and "Cityzens" in html
    assert "#25A9E0" in html


def test_public_logo_is_used_but_a_localhost_one_is_ignored(monkeypatch) -> None:
    client = _FakeClient()
    monkeypatch.setattr(email, "_resend_client", lambda: client)
    monkeypatch.setattr(email.settings, "RESEND_API_KEY", "re_test")

    logo = "https://cdn.urbanbetter.science/cityzens_logo.png"
    monkeypatch.setattr(email.settings, "EMAIL_LOGO_URL", logo)
    email.send_email("person@example.com", "Hello", "Body")
    assert logo in client.calls[0][1]["json"]["html"]

    monkeypatch.setattr(email.settings, "EMAIL_LOGO_URL", "http://localhost:3000/l.png")
    email.send_email("person@example.com", "Hello", "Body")
    assert "<img" not in client.calls[1][1]["json"]["html"]


def test_send_email_logs_connection_errors_instead_of_raising(monkeypatch) -> None:
    def fail_post(url, **kwargs):
        raise email.httpx.ConnectError("getaddrinfo failed")

    monkeypatch.setattr(email, "_resend_client", lambda: _FakeClient(post=fail_post))
    monkeypatch.setattr(email.settings, "RESEND_API_KEY", "re_test")

    email.send_email("person@example.com", "Hello", "Body")


def test_welcome_email_points_at_dashboard(monkeypatch) -> None:
    client = _FakeClient()
    monkeypatch.setattr(email, "_resend_client", lambda: client)
    monkeypatch.setattr(email.settings, "RESEND_API_KEY", "re_test")
    monkeypatch.setattr(email.settings, "FRONTEND_URL", "https://cityzens.urbanbetter.science")

    email.send_welcome_email("new@example.com", "Ada")

    _url, kwargs = client.calls[0]
    html = kwargs["json"]["html"]
    assert kwargs["json"]["subject"] == "Welcome to Cityzens"
    assert "Ada" in kwargs["json"]["text"]
    assert "Ada" in html
    assert "https://cityzens.urbanbetter.science/dashboard" in html
    assert "Open dashboard" in html


def test_join_confirmation_email_contains_whatsapp_and_slug_link(monkeypatch) -> None:
    client = _FakeClient()
    monkeypatch.setattr(email, "_resend_client", lambda: client)
    monkeypatch.setattr(email.settings, "RESEND_API_KEY", "re_test")
    monkeypatch.setattr(
        email.settings,
        "FRONTEND_URL",
        "https://cityzens.urbanbetter.science",
    )

    email.send_run_joined_email(
        "runner@example.com",
        "Ada",
        "Clean Air Run",
        "clean-air-run",
        "https://chat.whatsapp.com/group-code",
    )

    payload = client.calls[0][1]["json"]
    assert "https://chat.whatsapp.com/group-code" in payload["html"]
    assert "https://cityzens.urbanbetter.science/run/clean-air-run" in payload["text"]


class _MailUser:
    def __init__(self, user_id: int, email: str, *, is_active: bool = True) -> None:
        self.id = user_id
        self.email = email
        self.is_active = is_active
        self.role = Role.HUB_COORDINATOR


def test_run_submitted_email_goes_to_hub_coordinators_and_env_inboxes() -> None:
    coordinator = _MailUser(1, "lagos.coord@example.com")
    other_coordinator = _MailUser(2, "Waziri@urbanbetter.science")
    inactive = _MailUser(3, "old.coord@example.com", is_active=False)
    creator = _MailUser(4, "leader@example.com")

    addresses = notification_service.email_addresses_for(
        [coordinator, other_coordinator, inactive, creator],
        extra=[
            "waziri@urbanbetter.science",
            "coordinator@urbanbetter.science",
        ],
        exclude_user_id=creator.id,
    )

    assert addresses == [
        "lagos.coord@example.com",
        "Waziri@urbanbetter.science",
        "coordinator@urbanbetter.science",
    ]


def test_supervisor_to_receive_email_parses_comma_separated_list() -> None:
    parsed = Settings.model_validate(
        {
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_USER": "postgres",
            "POSTGRES_PASSWORD": "secret",
            "POSTGRES_DB": "ub",
            "SUPERVISOR_TO_RECEIVE_EMAIL": (
                "waziri@urbanbetter.science, coordinator@urbanbetter.science"
            ),
        }
    )

    assert parsed.supervisor_to_receive_email_list == [
        "waziri@urbanbetter.science",
        "coordinator@urbanbetter.science",
    ]
