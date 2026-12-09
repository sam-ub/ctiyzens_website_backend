"""Blog endpoints.

Public (no sign-in):
- GET  /blog/posts                       published posts, newest first (no body)
- GET  /blog/posts/by-slug/{slug}        one published post
- POST /blog/posts/{post_id}/reads       count a read of a published post
- GET  /blog/images/{object_key}         redirect to an uploaded blog photo
- GET  /blog/files/{object_key}          redirect to an uploaded blog PDF

Signed in (every Cityzen writes; supervisors and admins review):
- GET    /blog/me/posts                  the writer's own posts
- GET    /blog/review-queue              posts waiting for review (reviewers)
- POST   /blog/images/presign            S3 upload slot for a photo
- POST   /blog/files/presign             S3 upload slot for a PDF
- POST   /blog/posts                     create a draft
- GET    /blog/posts/{post_id}           a post the viewer may see
- PATCH  /blog/posts/{post_id}           edit a draft (writer)
- DELETE /blog/posts/{post_id}           delete (writer if unpublished, or admin)
- POST   /blog/posts/{post_id}/submit    send for review (writer)
- POST   /blog/posts/{post_id}/withdraw  take back from review (writer)
- POST   /blog/posts/{post_id}/approve   publish (reviewer)
- POST   /blog/posts/{post_id}/request-changes   (reviewer, note required)
- POST   /blog/posts/{post_id}/decline           (reviewer, note optional)
- POST   /blog/posts/{post_id}/feature   set the public blog's hero post (reviewer)
"""

import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from starlette.responses import RedirectResponse

from app.core.deps import CurrentUser, DbSession
from app.models.blog import BlogCategory
from app.modules.blog import service
from app.modules.blog.schemas import (
    BlogFeature,
    BlogFilePresign,
    BlogImagePresign,
    BlogPostCardOut,
    BlogPostOut,
    BlogPostPublicOut,
    BlogPostWrite,
    BlogReviewNote,
    BlogSubmit,
)
from app.modules.media import s3
from app.modules.media.schemas import PresignUploadResponse

router = APIRouter(prefix="/blog", tags=["blog"])
logger = logging.getLogger(__name__)


def _url_for(request: Request) -> service.ImageUrlFor:
    return lambda name, key: str(request.url_for(name, object_key=key))


# ---------------------------------------------------------------- public


@router.get("/posts", response_model=list[BlogPostCardOut])
async def list_published_posts(
    db: DbSession,
    hub_id: Annotated[int | None, Query(ge=1)] = None,
    category: BlogCategory | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return await service.list_published(
        db, hub_id=hub_id, category=category, limit=limit, offset=offset
    )


@router.get("/posts/by-slug/{slug}", response_model=BlogPostPublicOut)
async def get_published_post(slug: str, db: DbSession):
    return await service.get_published(db, slug)


@router.post("/posts/{post_id}/reads", status_code=status.HTTP_204_NO_CONTENT)
async def record_read(post_id: int, db: DbSession):
    await service.record_read(db, post_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/images/{object_key:path}",
    name="get_blog_image",
    response_class=RedirectResponse,
)
def get_blog_image(object_key: str):
    """Redirect a stable blog-photo URL to a short-lived signed S3 link."""

    try:
        download_url = s3.generate_blog_image_download(object_key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Blog image not found.") from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Media downloads are not configured."
        ) from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate S3 blog-image download URL")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Media download service is unavailable."
        ) from exc
    # Signed links last an hour; let browsers reuse the hop for half that.
    return RedirectResponse(
        download_url,
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        headers={"Cache-Control": "public, max-age=1800"},
    )


@router.get(
    "/files/{object_key:path}",
    name="get_blog_file",
    response_class=RedirectResponse,
)
def get_blog_file(object_key: str):
    """Redirect a stable blog-PDF URL to a short-lived signed S3 link."""

    try:
        download_url = s3.generate_blog_file_download(object_key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Blog file not found.") from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Media downloads are not configured."
        ) from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate S3 blog-file download URL")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Media download service is unavailable."
        ) from exc
    return RedirectResponse(
        download_url,
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        headers={"Cache-Control": "public, max-age=1800"},
    )


# ---------------------------------------------------------------- dashboard


@router.get("/me/posts", response_model=list[BlogPostOut])
async def list_my_posts(db: DbSession, current_user: CurrentUser):
    return await service.list_mine(db, current_user)


@router.get("/review-queue", response_model=list[BlogPostOut])
async def list_review_queue(
    db: DbSession,
    current_user: CurrentUser,
    hub_id: Annotated[int | None, Query(ge=1)] = None,
):
    return await service.list_review_queue(db, current_user, hub_id=hub_id)


@router.post("/images/presign", response_model=PresignUploadResponse)
async def presign_blog_image(
    data: BlogImagePresign,
    request: Request,
    current_user: CurrentUser,
):
    """An S3 POST policy so the browser uploads the photo straight to S3."""

    return await service.presign_image(current_user, data, _url_for(request))


@router.post("/files/presign", response_model=PresignUploadResponse)
async def presign_blog_file(
    data: BlogFilePresign,
    request: Request,
    current_user: CurrentUser,
):
    """An S3 POST policy so a PDF linked from a post uploads straight to S3."""

    return await service.presign_file(current_user, data, _url_for(request))


@router.post("/posts", response_model=BlogPostOut, status_code=status.HTTP_201_CREATED)
async def create_post(
    data: BlogPostWrite,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.create_post(db, data, current_user, _url_for(request))


@router.get("/posts/{post_id}", response_model=BlogPostOut)
async def get_post(post_id: int, db: DbSession, current_user: CurrentUser):
    return await service.get_post(db, post_id, current_user)


@router.patch("/posts/{post_id}", response_model=BlogPostOut)
async def update_post(
    post_id: int,
    data: BlogPostWrite,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.update_post(db, post_id, data, current_user, _url_for(request))


@router.delete("/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(post_id: int, db: DbSession, current_user: CurrentUser):
    await service.delete_post(db, post_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/posts/{post_id}/submit", response_model=BlogPostOut)
async def submit_post(
    post_id: int,
    data: BlogSubmit,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.submit_post(db, post_id, data, current_user)


@router.post("/posts/{post_id}/withdraw", response_model=BlogPostOut)
async def withdraw_post(post_id: int, db: DbSession, current_user: CurrentUser):
    return await service.withdraw_post(db, post_id, current_user)


@router.post("/posts/{post_id}/approve", response_model=BlogPostOut)
async def approve_post(
    post_id: int,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.decide_post(
        db, post_id, current_user, "approve", background_tasks=background_tasks
    )


@router.post("/posts/{post_id}/request-changes", response_model=BlogPostOut)
async def request_changes(
    post_id: int,
    data: BlogReviewNote,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.decide_post(
        db, post_id, current_user, "changes", note=data.note, background_tasks=background_tasks
    )


@router.post("/posts/{post_id}/decline", response_model=BlogPostOut)
async def decline_post(
    post_id: int,
    data: BlogReviewNote,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.decide_post(
        db, post_id, current_user, "decline", note=data.note, background_tasks=background_tasks
    )


@router.post("/posts/{post_id}/feature", response_model=BlogPostOut)
async def feature_post(
    post_id: int,
    data: BlogFeature,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.set_featured(db, post_id, data.featured, current_user)
