"""Hub insight briefs: PDFs shown on a hub's public page.

Public:
- GET /insight-briefs?hub=<slug>|hub_id=<id>   briefs, oldest first
- GET /insight-briefs/{brief_id}/file           redirect to the PDF (``?download=true`` saves it)

Admins:
- POST   /insight-briefs/presign        S3 upload slot for a PDF
- POST   /insight-briefs                save an uploaded PDF as a brief
- PATCH  /insight-briefs/{brief_id}     rename
- DELETE /insight-briefs/{brief_id}     remove the brief and its PDF
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from starlette.responses import RedirectResponse

from app.core.deps import DbSession, require_role
from app.models.user import Role, User
from app.modules.insight_briefs import service
from app.modules.insight_briefs.schemas import (
    InsightBriefCreate,
    InsightBriefOut,
    InsightBriefPresign,
    InsightBriefUpdate,
)
from app.modules.media.schemas import PresignUploadResponse

router = APIRouter(prefix="/insight-briefs", tags=["insight-briefs"])

BriefAdmin = Annotated[User, Depends(require_role(Role.ADMIN))]


@router.get("", response_model=list[InsightBriefOut])
async def list_briefs(
    db: DbSession,
    hub: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
    hub_id: Annotated[int | None, Query(ge=1)] = None,
):
    return await service.list_briefs(db, hub_id=hub_id, hub_slug=hub)


@router.get("/{brief_id}/file", response_class=RedirectResponse)
async def get_brief_file(
    brief_id: int,
    db: DbSession,
    download: bool = False,
):
    """Redirect to a short-lived signed S3 link for the PDF."""

    url = await service.file_url(db, brief_id, download=download)
    return RedirectResponse(
        url,
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        # The signed link expires, so the redirect itself must not be kept long.
        headers={"Cache-Control": "public, max-age=1800"},
    )


@router.post("/presign", response_model=PresignUploadResponse)
async def presign_brief(data: InsightBriefPresign, db: DbSession, _admin: BriefAdmin):
    return await service.presign(db, data)


@router.post("", response_model=InsightBriefOut, status_code=status.HTTP_201_CREATED)
async def create_brief(data: InsightBriefCreate, db: DbSession, admin: BriefAdmin):
    return await service.create_brief(db, data, admin)


@router.patch("/{brief_id}", response_model=InsightBriefOut)
async def update_brief(
    brief_id: int,
    data: InsightBriefUpdate,
    db: DbSession,
    _admin: BriefAdmin,
):
    return await service.update_brief(db, brief_id, data)


@router.delete("/{brief_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_brief(brief_id: int, db: DbSession, _admin: BriefAdmin):
    await service.delete_brief(db, brief_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
