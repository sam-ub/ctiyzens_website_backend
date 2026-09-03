"""
Email sending, dispatched via FastAPI BackgroundTasks for now
(background_tasks.add_task(send_password_reset_email, ...)).

If AI agent jobs or media processing get heavy later, this is the first
thing to move to Celery/arq — the call sites in service.py won't need to
change, only how they're invoked.

No SMTP_HOST configured (e.g. local dev) -> logs the email instead of
sending it, so the forgot-password flow is still testable without a real
mail server.
"""
import logging
import smtplib
from email.message import EmailMessage

from app.core.config import settings

logger = logging.getLogger(__name__)


def _send(to: str, subject: str, body: str) -> None:
    if not settings.SMTP_HOST:
        logger.info("SMTP not configured — would send email to %s:\nSubject: %s\n%s", to, subject, body)
        return

    message = EmailMessage()
    message["From"] = settings.EMAIL_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
        server.starttls()
        if settings.SMTP_USER:
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.send_message(message)


def send_password_reset_email(to: str, token: str) -> None:
    # TODO: point at the real frontend reset-password URL once it exists.
    reset_link = f"https://cityzens.urbanbetter.science/reset-password?token={token}"
    _send(
        to=to,
        subject="Reset your UrbanBetter password",
        body=f"Click the link below to reset your password. This link expires in 30 minutes.\n\n{reset_link}",
    )


def send_run_invitation_email(to: str, token: str, run_name: str) -> None:
    invitation_link = (
        "https://cityzens.urbanbetter.science/runs/invitations/"
        f"{token}"
    )
    _send(
        to=to,
        subject=f"You're invited to {run_name}",
        body=(
            f"You have been invited to join {run_name}.\n\n"
            f"Accept your invitation: {invitation_link}\n\n"
            "This one-time link expires in 14 days."
        ),
    )