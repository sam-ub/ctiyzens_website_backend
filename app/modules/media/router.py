"""Authenticated media upload endpoints."""

import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse

from app.core.deps import CurrentUser, require_role
from app.models.user import Role, User
from app.modules.hubs import pages as hub_pages
from app.modules.media import s3
from app.modules.media.schemas import (
    MAX_DEVICE_REPORT_IMAGE_BYTES,
    MAX_FEEDBACK_IMAGE_BYTES,
    MAX_HUB_IMAGE_BYTES,
    MAX_PARTNER_LOGO_BYTES,
    MAX_PROFILE_IMAGE_BYTES,
    MAX_PROJECT_IMAGE_BYTES,
    MAX_PROJECT_REPORT_BYTES,
    MAX_RUN_IMAGE_BYTES,
    DeviceReportImageUploadRequest,
    DeviceReportImageUploadResponse,
    FeedbackImageUploadRequest,
    FeedbackImageUploadResponse,
    PresignReportUploadRequest,
    PresignUploadRequest,
    PresignUploadResponse,
    ProfileImageUploadRequest,
    ProfileImageUploadResponse,
    ProjectImageUploadResponse,
    RunImageUploadRequest,
    RunImageUploadResponse,
)
from app.modules.rbac.permissions import (
    DEVICE_STAFF_ROLES,
    PROJECT_CREATOR_ROLES,
    RUN_CREATOR_ROLES,
)

router = APIRouter(prefix="/media", tags=["media"])
logger = logging.getLogger(__name__)

ProjectMediaUploader = Annotated[
    User,
    Depends(require_role(*PROJECT_CREATOR_ROLES)),
]
RunMediaUploader = Annotated[
    User,
    Depends(require_role(*RUN_CREATOR_ROLES)),
]
DeviceReportMediaUploader = Annotated[
    User,
    Depends(require_role(*DEVICE_STAFF_ROLES)),
]


@router.post("/presign-upload", response_model=PresignUploadResponse)
def presign_project_image_upload(
    data: PresignUploadRequest,
    _uploader: ProjectMediaUploader,
):
    try:
        return s3.generate_project_image_upload(data)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate S3 project-image upload policy")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.post("/presign-report-upload", response_model=PresignUploadResponse)
def presign_project_report_upload(
    data: PresignReportUploadRequest,
    _uploader: ProjectMediaUploader,
):
    try:
        return s3.generate_project_report_upload(data)
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate S3 project-report upload policy")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.post("/project-images", response_model=ProjectImageUploadResponse)
async def upload_project_image(
    _uploader: ProjectMediaUploader,
    file: Annotated[UploadFile, File()],
    project_name: Annotated[str, Form(min_length=1, max_length=255)],
    stage_name: Annotated[str, Form(min_length=1, max_length=255)],
    stage_position: Annotated[int, Form(ge=1, le=100)],
):
    """Accept an authenticated browser upload and store it in S3.

    The backend relay is intentional: the configured bucket does not expose
    browser POST CORS, and bucket-wide CORS must not be overwritten blindly.
    """

    content = await file.read(MAX_PROJECT_IMAGE_BYTES + 1)
    await file.close()
    try:
        upload = PresignUploadRequest(
            file_name=file.filename or "image",
            content_type=file.content_type or "",
            size_bytes=len(content),
            project_name=project_name,
            stage_name=stage_name,
            stage_position=stage_position,
        )
        stored = await run_in_threadpool(s3.store_project_image, upload, content)
        return stored
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Choose a valid JPG, PNG, WebP or AVIF image up to 10 MB.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3UploadError as exc:
        logger.exception("Could not store project image in S3")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.post("/partner-logos", response_model=ProjectImageUploadResponse)
async def upload_partner_logo(
    _admin: Annotated[User, Depends(require_role(Role.ADMIN))],
    file: Annotated[UploadFile, File()],
):
    """Resize a partner logo and store it for the partner catalog."""

    content = await file.read(MAX_PARTNER_LOGO_BYTES + 1)
    await file.close()
    try:
        return await run_in_threadpool(
            s3.store_partner_logo,
            file.filename or "logo",
            content,
        )
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Choose a JPG, PNG, WebP or AVIF logo up to 5 MB.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3UploadError as exc:
        logger.exception("Could not store partner logo in S3")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.post("/hub-images", response_model=ProjectImageUploadResponse)
async def upload_hub_image(
    current_user: CurrentUser,
    file: Annotated[UploadFile, File()],
    hub_id: Annotated[int, Form(gt=0)],
    kind: Annotated[str, Form(pattern="^(photo|logo)$")] = "photo",
):
    """Store a photo or partner logo for a hub's public page.

    Only people who can edit that hub's page may upload to it.
    """

    if not hub_pages.can_edit(current_user, hub_id):
        await file.close()
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only this hub's coordinators can add images to its page.",
        )
    content = await file.read(MAX_HUB_IMAGE_BYTES + 1)
    await file.close()
    try:
        return await run_in_threadpool(
            s3.store_hub_image,
            hub_id,
            file.filename or "image",
            content,
            logo=kind == "logo",
        )
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Choose a JPG, PNG, WebP or AVIF image up to 10 MB.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3UploadError as exc:
        logger.exception("Could not store hub image in S3")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.post("/project-reports", response_model=ProjectImageUploadResponse)
async def upload_project_report(
    _uploader: ProjectMediaUploader,
    file: Annotated[UploadFile, File()],
    project_name: Annotated[str, Form(min_length=1, max_length=255)],
    stage_name: Annotated[str, Form(min_length=1, max_length=255)],
    stage_position: Annotated[int, Form(ge=1, le=100)],
):
    """Store an optional PDF report for one project stage."""

    content = await file.read(MAX_PROJECT_REPORT_BYTES + 1)
    await file.close()
    try:
        return await run_in_threadpool(
            s3.store_project_report,
            project_name=project_name,
            stage_name=stage_name,
            stage_position=stage_position,
            file_name=file.filename or "report.pdf",
            content=content,
        )
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Choose a PDF report up to 15 MB.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3UploadError as exc:
        logger.exception("Could not store project report in S3")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.get(
    "/project-images/{object_key:path}",
    name="get_project_image",
    response_class=RedirectResponse,
)
def get_project_image(object_key: str):
    """Redirect a stable project-image URL to a signed private S3 object."""

    try:
        download_url = s3.generate_project_image_download(object_key)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Project image not found."
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media downloads are not configured.",
        ) from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate S3 project-image download URL")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media download service is unavailable.",
        ) from exc

    return RedirectResponse(
        download_url,
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/run-images", response_model=RunImageUploadResponse)
async def upload_run_image(
    request: Request,
    _uploader: RunMediaUploader,
    file: Annotated[UploadFile, File()],
    run_name: Annotated[str, Form(min_length=1, max_length=255)],
):
    content = await file.read(MAX_RUN_IMAGE_BYTES + 1)
    await file.close()
    try:
        upload = RunImageUploadRequest(
            file_name=file.filename or "image",
            content_type=file.content_type or "",
            size_bytes=len(content),
            run_name=run_name,
        )
        stored = await run_in_threadpool(s3.store_run_image, upload, content)
        stable_url = request.url_for("get_run_image", object_key=stored.object_key)
        return stored.model_copy(update={"file_url": str(stable_url)})
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Choose a valid JPG, PNG, WebP or AVIF image up to 10 MB.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3UploadError as exc:
        logger.exception("Could not store run image in S3")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.get(
    "/run-images/{object_key:path}",
    name="get_run_image",
    response_class=RedirectResponse,
)
def get_run_image(object_key: str):
    try:
        cdn_url = s3.run_image_cdn_url(object_key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run image not found.") from exc
    if cdn_url:
        # Run images are public and immutable; let browsers cache the hop too.
        return RedirectResponse(
            cdn_url,
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Cache-Control": "public, max-age=86400"},
        )
    try:
        download_url = s3.generate_run_image_download(object_key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run image not found.") from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media downloads are not configured.",
        ) from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate S3 run-image download URL")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media download service is unavailable.",
        ) from exc
    return RedirectResponse(
        download_url,
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/profile-images", response_model=ProfileImageUploadResponse)
async def upload_profile_image(
    request: Request,
    current_user: CurrentUser,
    file: Annotated[UploadFile, File()],
):
    content = await file.read(MAX_PROFILE_IMAGE_BYTES + 1)
    await file.close()
    try:
        upload = ProfileImageUploadRequest(
            file_name=file.filename or "image",
            content_type=file.content_type or "",
            size_bytes=len(content),
            user_id=current_user.id,
        )
        stored = await run_in_threadpool(s3.store_profile_image, upload, content)
        stable_url = request.url_for(
            "get_profile_image", object_key=stored.object_key
        )
        return stored.model_copy(update={"file_url": str(stable_url)})
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Choose a valid JPG, PNG, WebP or AVIF image up to 5 MB.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3UploadError as exc:
        logger.exception("Could not store profile image in S3")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.get(
    "/profile-images/{object_key:path}",
    name="get_profile_image",
    response_class=RedirectResponse,
)
def get_profile_image(object_key: str):
    try:
        download_url = s3.generate_profile_image_download(object_key)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Profile image not found."
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media downloads are not configured.",
        ) from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate profile-image download URL")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media download service is unavailable.",
        ) from exc
    return RedirectResponse(
        download_url,
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        headers={"Cache-Control": "private, no-store"},
    )


@router.post(
    "/device-report-images",
    response_model=DeviceReportImageUploadResponse,
)
async def upload_device_report_image(
    request: Request,
    _uploader: DeviceReportMediaUploader,
    file: Annotated[UploadFile, File()],
    sensor_package_name: Annotated[str, Form(min_length=1, max_length=255)],
):
    content = await file.read(MAX_DEVICE_REPORT_IMAGE_BYTES + 1)
    await file.close()
    try:
        upload = DeviceReportImageUploadRequest(
            file_name=file.filename or "image",
            content_type=file.content_type or "",
            size_bytes=len(content),
            sensor_package_name=sensor_package_name,
        )
        stored = await run_in_threadpool(
            s3.store_device_report_image,
            upload,
            content,
        )
        stable_url = request.url_for(
            "get_device_report_image",
            object_key=stored.object_key,
        )
        return stored.model_copy(update={"file_url": str(stable_url)})
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Choose a valid JPG, PNG, WebP or AVIF image up to 10 MB.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3UploadError as exc:
        logger.exception("Could not store device report image in S3")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.get(
    "/device-report-images/{object_key:path}",
    name="get_device_report_image",
    response_class=RedirectResponse,
)
def get_device_report_image(object_key: str):
    try:
        download_url = s3.generate_device_report_image_download(object_key)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Device report image not found.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media downloads are not configured.",
        ) from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate device report image URL")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media download service is unavailable.",
        ) from exc
    return RedirectResponse(
        download_url,
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/feedback-images", response_model=FeedbackImageUploadResponse)
async def upload_feedback_image(
    request: Request,
    _uploader: CurrentUser,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form(min_length=1, max_length=255)],
):
    content = await file.read(MAX_FEEDBACK_IMAGE_BYTES + 1)
    await file.close()
    try:
        upload = FeedbackImageUploadRequest(
            file_name=file.filename or "image",
            content_type=file.content_type or "",
            size_bytes=len(content),
            title=title,
        )
        stored = await run_in_threadpool(s3.store_feedback_image, upload, content)
        stable_url = request.url_for(
            "get_feedback_image",
            object_key=stored.object_key,
        )
        return stored.model_copy(update={"file_url": str(stable_url)})
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Choose a valid JPG, PNG, WebP or AVIF image up to 10 MB.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media uploads are not configured.",
        ) from exc
    except s3.S3UploadError as exc:
        logger.exception("Could not store feedback image in S3")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media upload service is unavailable.",
        ) from exc


@router.get(
    "/feedback-images/{object_key:path}",
    name="get_feedback_image",
    response_class=RedirectResponse,
)
def get_feedback_image(object_key: str):
    try:
        download_url = s3.generate_feedback_image_download(object_key)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Feedback image not found.",
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Media downloads are not configured.",
        ) from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate feedback image URL")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Media download service is unavailable.",
        ) from exc
    return RedirectResponse(
        download_url,
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        headers={"Cache-Control": "private, no-store"},
    )
