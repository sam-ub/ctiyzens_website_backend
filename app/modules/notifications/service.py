"""Notification persistence, recipient selection, email, and live fanout."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

from fastapi import BackgroundTasks
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.notification import Notification
from app.models.user import Role, User
from app.modules.notifications.realtime import connections
from app.modules.notifications.schemas import NotificationOut
from app.tasks.email import send_email

logger = logging.getLogger(__name__)


def _out(notification: Notification) -> NotificationOut:
    return NotificationOut.model_validate(notification)


async def list_notifications(
    db: AsyncSession,
    user_id: int,
    *,
    limit: int,
    offset: int,
) -> list[NotificationOut]:
    rows = (
        await db.scalars(
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return [_out(row) for row in rows]


async def unread_count(db: AsyncSession, user_id: int) -> int:
    return int(
        await db.scalar(
            select(func.count(Notification.id)).where(
                Notification.user_id == user_id,
                Notification.read_at.is_(None),
            )
        )
        or 0
    )


async def mark_read(
    db: AsyncSession,
    user_id: int,
    notification_id: int,
) -> NotificationOut:
    notification = await db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == user_id,
        )
    )
    if notification is None:
        raise NotFoundError("Notification was not found.")
    if notification.read_at is None:
        notification.read_at = datetime.now(UTC)
        await db.commit()
    return _out(notification)


async def mark_all_read(db: AsyncSession, user_id: int) -> None:
    await db.execute(
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    await db.commit()


async def users_with_roles(
    db: AsyncSession,
    roles: set[Role],
    *,
    hub_id: int | None = None,
) -> list[User]:
    query = select(User).where(User.is_active.is_(True), User.role.in_(roles))
    if hub_id is not None:
        query = query.where(User.hub_id == hub_id)
    return list((await db.scalars(query)).all())


def email_addresses_for(
    users: Sequence[User],
    *,
    extra: Sequence[str] = (),
    exclude_user_id: int | None = None,
) -> list[str]:
    """Deduped email list: active users first, then extra addresses."""
    seen: set[str] = set()
    addresses: list[str] = []
    for user in users:
        if user.id == exclude_user_id or not user.is_active:
            continue
        key = user.email.casefold()
        if key in seen:
            continue
        seen.add(key)
        addresses.append(user.email)
    for raw in extra:
        address = raw.strip()
        key = address.casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        addresses.append(address)
    return addresses


async def deliver(
    db: AsyncSession,
    users: list[User],
    *,
    notification_type: str,
    title: str,
    body: str,
    href: str,
    background_tasks: BackgroundTasks | None,
    exclude_user_id: int | None = None,
    queue_email: bool = True,
    email_users: Sequence[User] | None = None,
    extra_email_addresses: Sequence[str] | None = None,
) -> None:
    """Persist one row per recipient, then fan out and queue Resend email.

    This is intentionally called after the domain transaction commits. A
    notification failure is logged and does not make a completed run/device
    action appear to have failed.

    In-app notifications always go to ``users``. Email defaults to the same
    set; pass ``email_users`` / ``extra_email_addresses`` to send mail to a
    different inbox list without changing the in-app audience.
    """
    recipients = {
        user.id: user for user in users if user.id != exclude_user_id and user.is_active
    }
    if recipients:
        notifications = [
            Notification(
                user_id=user.id,
                type=notification_type,
                title=title,
                body=body,
                href=href,
            )
            for user in recipients.values()
        ]
        try:
            db.add_all(notifications)
            await db.commit()
            for notification in notifications:
                await db.refresh(notification)
        except Exception:
            await db.rollback()
            logger.exception("Could not persist %s notifications", notification_type)
            return

        for notification in notifications:
            await connections.publish(
                notification.user_id,
                {
                    "event": "notification",
                    "notification": _out(notification).model_dump(mode="json"),
                },
            )

    if background_tasks is None or not queue_email:
        return
    mail_users = email_users if email_users is not None else list(recipients.values())
    for address in email_addresses_for(
        mail_users,
        extra=extra_email_addresses or (),
        exclude_user_id=exclude_user_id,
    ):
        background_tasks.add_task(
            send_email,
            address,
            title,
            body,
            action_url=href,
        )
