"""Insight briefs business logic.

Uploading a brief takes two calls. ``presign`` hands out an S3 POST policy so
the browser sends the PDF straight to S3. ``create_brief`` then checks the
object is there, is not too big and starts like a PDF, and saves the row.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.models.hub import Hub
from app.models.hub_page import HubPage
from app.models.insight_brief import InsightBrief
from app.models.user import User
from app.modules.hubs.pages import slugify
from app.modules.insight_briefs.schemas import (
    InsightBriefCreate,
    InsightBriefOut,
    InsightBriefPresign,
    InsightBriefUpdate,
)
from app.modules.media import s3
from app.modules.media.schemas import MAX_INSIGHT_BRIEF_BYTES, PresignUploadResponse

logger = logging.getLogger(__name__)


class InvalidBriefError(AppError):
    status_code = 422
    detail = "The uploaded file is not a valid insight brief."


class MediaUnavailableError(AppError):
    status_code = status.HTTP_502_BAD_GATEWAY
    detail = "Media storage is unavailable. Try again shortly."


class MediaNotConfiguredError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    detail = "Media uploads are not configured."


async def _s3_call(func, *args, **kwargs):
    """Run a blocking S3 helper off the event loop and map its errors."""

    try:
        return await asyncio.to_thread(func, *args, **kwargs)
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise MediaNotConfiguredError() from exc
    except (s3.S3PresignError, s3.S3DownloadError, s3.S3UploadError) as exc:
        logger.exception("S3 call for an insight brief failed")
        raise MediaUnavailableError() from exc


def _hub_label(hub: Hub | None) -> str | None:
    if hub is None:
        return None
    return hub.hub_city or hub.hub_name


def _out(brief: InsightBrief, hub: Hub | None) -> InsightBriefOut:
    return InsightBriefOut(
        id=brief.id,
        hub_id=brief.hub_id,
        hub_name=_hub_label(hub),
        title=brief.title,
        file_name=brief.file_name,
        file_size=brief.file_size,
        created_at=brief.created_at,
    )


async def _hub_or_404(db: AsyncSession, hub_id: int) -> Hub:
    hub = await db.get(Hub, hub_id)
    if hub is None:
        raise NotFoundError("Hub not found.")
    return hub


async def _brief_or_404(db: AsyncSession, brief_id: int) -> InsightBrief:
    brief = await db.get(InsightBrief, brief_id)
    if brief is None:
        raise NotFoundError("Insight brief not found.")
    return brief


async def hub_id_for_slug(db: AsyncSession, slug: str) -> int | None:
    """The hub a website slug such as "accra" or "addis-ababa" points at.

    A hub page's own slug wins; otherwise the slug of the hub's city or name,
    the same rule hub pages use for their default slug.
    """

    wanted = slugify(slug)
    if not wanted:
        return None
    page_hub = await db.scalar(select(HubPage.hub_id).where(HubPage.slug == wanted))
    if page_hub is not None:
        return page_hub
    for hub in (await db.scalars(select(Hub).order_by(Hub.id))).all():
        if wanted in {slugify(hub.hub_city), slugify(hub.hub_name)}:
            return hub.id
    return None


async def list_briefs(
    db: AsyncSession,
    *,
    hub_id: int | None = None,
    hub_slug: str | None = None,
) -> list[InsightBriefOut]:
    """Briefs in upload order, oldest first, so Q1 comes before Q2."""

    if hub_slug is not None:
        hub_id = await hub_id_for_slug(db, hub_slug)
        if hub_id is None:
            return []
    query = (
        select(InsightBrief, Hub)
        .outerjoin(Hub, Hub.id == InsightBrief.hub_id)
        .order_by(InsightBrief.hub_id, InsightBrief.created_at, InsightBrief.id)
    )
    if hub_id is not None:
        query = query.where(InsightBrief.hub_id == hub_id)
    rows = (await db.execute(query)).all()
    return [_out(brief, hub) for brief, hub in rows]


async def presign(db: AsyncSession, data: InsightBriefPresign) -> PresignUploadResponse:
    await _hub_or_404(db, data.hub_id)
    return await _s3_call(s3.generate_insight_brief_upload, data.hub_id, data.file_name)


async def create_brief(
    db: AsyncSession,
    data: InsightBriefCreate,
    uploader: User,
) -> InsightBriefOut:
    hub = await _hub_or_404(db, data.hub_id)
    try:
        key = s3.validate_insight_brief_key(data.object_key, data.hub_id)
    except ValueError as exc:
        raise InvalidBriefError("Upload the PDF for this hub before saving it.") from exc

    found = await _s3_call(s3.inspect_insight_brief, key)
    if found is None:
        raise InvalidBriefError("The uploaded PDF could not be found. Upload it again.")
    size, start = found
    if not start.startswith(s3.PDF_MAGIC) or not 0 < size <= MAX_INSIGHT_BRIEF_BYTES:
        await _delete_object(key)
        raise InvalidBriefError("The uploaded file is not a PDF.")

    brief = InsightBrief(
        hub_id=data.hub_id,
        title=data.title,
        file_key=key,
        file_name=data.file_name,
        file_size=size,
        uploaded_by_id=uploader.id,
    )
    try:
        db.add(brief)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await db.refresh(brief)
    return _out(brief, hub)


async def update_brief(
    db: AsyncSession,
    brief_id: int,
    data: InsightBriefUpdate,
) -> InsightBriefOut:
    brief = await _brief_or_404(db, brief_id)
    try:
        brief.title = data.title
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await db.refresh(brief)
    return _out(brief, await db.get(Hub, brief.hub_id))


async def delete_brief(db: AsyncSession, brief_id: int) -> None:
    brief = await _brief_or_404(db, brief_id)
    key = brief.file_key
    try:
        await db.delete(brief)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await _delete_object(key)


async def _delete_object(key: str) -> None:
    """Best-effort clean-up: a leftover PDF is not worth failing the request."""

    try:
        await _s3_call(s3.delete_insight_brief, key)
    except AppError:
        logger.warning("Could not delete insight brief object %s", key)


async def file_url(
    db: AsyncSession,
    brief_id: int,
    *,
    download: bool,
) -> str:
    brief = await _brief_or_404(db, brief_id)
    return await _s3_call(
        s3.generate_insight_brief_download,
        brief.file_key,
        brief.title,
        attachment=download,
    )
