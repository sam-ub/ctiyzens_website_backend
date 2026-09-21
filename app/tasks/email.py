"""
Email sending through Resend, dispatched via FastAPI BackgroundTasks.

HTML is rendered from Jinja templates in app/templates/email/. Call sites
pass copy; branding (logo, colours, footer) lives in the shared layout.

No RESEND_API_KEY configured (e.g. local dev) -> logs the email instead of
sending it, so the forgot-password flow is still testable without a real
mail server.
"""

import base64
import logging
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core.config import settings

logger = logging.getLogger(__name__)
_RESEND_URL = "https://api.resend.com/emails"
_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "email"
_SUPPORT_EMAIL = "info@urbanbetter.science"

# Brand palette (tailwind.config.ts in cityzens-web). Cyan leads, orange is the
# accent, navy is body text.
_BRAND = {
    "cyan": "#25A9E0",
    "cyan_dark": "#1B87B5",
    "cyan_tint": "#E9F7FD",
    "orange": "#F3722E",
    "navy": "#011343",
}

# A mail client fetches images from its own network, so a link to the developer
# machine can never resolve.
_UNREACHABLE_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "[::1]")


def _resend_client() -> httpx.Client:
    return httpx.Client(
        transport=httpx.HTTPTransport(retries=3),
        timeout=15,
    )


@lru_cache
def _jinja_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(_TEMPLATES_DIR),
        autoescape=select_autoescape(["html", "xml"]),
    )


def _absolute_url(path: str | None) -> str | None:
    if not path:
        return None
    if path.startswith(("http://", "https://")):
        return path
    frontend = settings.FRONTEND_URL.rstrip("/")
    suffix = path if path.startswith("/") else f"/{path}"
    return f"{frontend}{suffix}"


def _logo_url() -> str:
    """Header image URL, or "" to let the template draw the HTML wordmark."""
    url = settings.EMAIL_LOGO_URL.strip()
    if not url.startswith(("http://", "https://")):
        return ""
    host = urlsplit(url).hostname or ""
    if host in _UNREACHABLE_HOSTS:
        logger.warning("EMAIL_LOGO_URL points at %s — using the HTML wordmark", host)
        return ""
    return url


def _from_header() -> str:
    raw = settings.EMAIL_FROM.strip()
    if "<" in raw:
        return raw
    name = (settings.EMAIL_FROM_NAME or "Cityzens").strip()
    return f"{name} <{raw}>"


def _paragraphs(body: str) -> list[str]:
    return [
        chunk.strip()
        for chunk in body.replace("\r\n", "\n").split("\n\n")
        if chunk.strip()
    ]


def _render(template_name: str, **context: object) -> str:
    frontend = settings.FRONTEND_URL.rstrip("/")
    action_url = context.get("action_url")
    if isinstance(action_url, str):
        context["action_url"] = _absolute_url(action_url)
    defaults: dict[str, object] = {
        "frontend_url": frontend,
        "logo_url": _logo_url(),
        "support_email": _SUPPORT_EMAIL,
        "action_label": "Open in Cityzens",
        "preheader": "",
        **_BRAND,
    }
    defaults.update(context)
    return _jinja_env().get_template(template_name).render(**defaults)


def send_email(
    to: str,
    subject: str,
    body: str,
    *,
    action_url: str | None = None,
    action_label: str = "View in Cityzens",
    template: str = "message.html",
    attachments: Sequence[tuple[str, bytes]] | None = None,
    **template_context: object,
) -> None:
    context = {
        "subject": subject,
        "heading": subject,
        "paragraphs": _paragraphs(body),
        "action_url": action_url,
        "action_label": action_label,
        "preheader": body.split("\n", 1)[0][:140],
        **template_context,
    }
    html = _render(template, **context)
    if not settings.RESEND_API_KEY:
        logger.info(
            "Resend not configured — would send email to %s:\nSubject: %s\n%s%s",
            to,
            subject,
            body,
            (
                f"\nAttachments: {', '.join(name for name, _ in attachments)}"
                if attachments
                else ""
            ),
        )
        return
    payload: dict[str, object] = {
        "from": _from_header(),
        "to": [to],
        "subject": subject,
        "text": body,
        "html": html,
    }
    if attachments:
        payload["attachments"] = [
            {
                "filename": name,
                "content": base64.b64encode(content).decode("ascii"),
            }
            for name, content in attachments
        ]
    try:
        with _resend_client() as client:
            response = client.post(
                _RESEND_URL,
                headers={
                    "Authorization": f"Bearer {settings.RESEND_API_KEY}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
    except httpx.HTTPError:
        logger.exception("Could not send email to %s (%s)", to, subject)


def send_password_reset_email(to: str, token: str) -> None:
    reset_link = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={token}"
    send_email(
        to=to,
        subject="Reset your UrbanBetter password",
        body=(
            "Click the link below to reset your password. "
            f"This link expires in 30 minutes.\n\n{reset_link}"
        ),
        action_url=reset_link,
        action_label="Reset password",
        template="password_reset.html",
        preheader="This link expires in 30 minutes.",
    )


def send_welcome_email(to: str, first_name: str) -> None:
    name = first_name.strip() or "there"
    send_email(
        to=to,
        subject="Welcome to Cityzens",
        body=(
            f"Hi {name},\n\n"
            "Your Cityzens account is ready. You can join runs with your hub and "
            "log air-quality readings, follow your hub's activity, and work "
            "through the training tracks to unlock Run Leader roles. Once you "
            "complete the Run Leader training you can organise your own runs, "
            "with support from the Cityzens Academy team."
        ),
        action_url="/dashboard",
        action_label="Open dashboard",
        template="welcome.html",
        first_name=name,
        preheader="Your Cityzens account is ready.",
    )


def send_training_certificate_email(
    to: str,
    first_name: str,
    credential: str,
    track_id: str,
    certificate_pdf: bytes,
    filename: str,
) -> None:
    """Completion mail with the certificate PDF attached."""
    name = first_name.strip() or "there"
    track_url = f"/dashboard/training/{track_id}"
    send_email(
        to=to,
        subject=f"Your {credential} certificate",
        body=(
            f"Hi {name},\n\n"
            f"You've completed the {credential} training track. Your certificate "
            "of completion is attached to this email, and you can download it "
            "again any time from the training portal.\n\n"
            f"{settings.FRONTEND_URL.rstrip('/')}{track_url}"
        ),
        action_url=track_url,
        action_label="Download certificate",
        template="certificate.html",
        attachments=[(filename, certificate_pdf)],
        first_name=name,
        credential=credential,
        preheader=f"Your {credential} certificate is attached.",
    )


def send_run_invitation_email(
    to: str,
    token: str,
    run_name: str,
    whatsapp_link: str,
) -> None:
    invitation_link = f"{settings.FRONTEND_URL.rstrip('/')}/runs/invitations/{token}"
    send_email(
        to=to,
        subject=f"You're invited to {run_name}",
        body=(
            f"You have been invited to join {run_name}.\n\n"
            f"Accept your invitation: {invitation_link}\n\n"
            f"WhatsApp group: {whatsapp_link}\n\n"
            "This one-time link expires in 14 days."
        ),
        action_url=invitation_link,
        action_label="Accept invitation",
        template="run_invitation.html",
        run_name=run_name,
        whatsapp_link=whatsapp_link,
        preheader=f"Join {run_name} on Cityzens.",
    )


def send_run_joined_email(
    to: str,
    first_name: str,
    run_name: str,
    run_slug: str,
    whatsapp_link: str,
) -> None:
    run_link = f"{settings.FRONTEND_URL.rstrip('/')}/run/{run_slug}"
    name = first_name.strip() or "there"
    send_email(
        to=to,
        subject=f"You're registered for {run_name}",
        body=(
            f"Hi {name},\n\n"
            f"You're registered for {run_name}.\n\n"
            f"Join the run's WhatsApp group: {whatsapp_link}\n\n"
            f"Run details: {run_link}"
        ),
        action_url=whatsapp_link,
        action_label="Join WhatsApp group",
        preheader=f"Your place on {run_name} is confirmed.",
    )
