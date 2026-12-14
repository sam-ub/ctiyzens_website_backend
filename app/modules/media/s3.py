"""S3 helpers for direct, policy-constrained browser uploads."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, unquote
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import settings
from app.modules.media.schemas import (
    MAX_BLOG_FILE_BYTES,
    MAX_BLOG_IMAGE_BYTES,
    MAX_DEVICE_REPORT_IMAGE_BYTES,
    MAX_FEEDBACK_IMAGE_BYTES,
    MAX_HUB_IMAGE_BYTES,
    MAX_INSIGHT_BRIEF_BYTES,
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

UPLOAD_EXPIRES_SECONDS = 15 * 60
DOWNLOAD_EXPIRES_SECONDS = 60 * 60
PROJECT_MEDIA_CACHE_CONTROL = "public, max-age=31536000, immutable"

#: Path segment of the API's stable run-image URL (``/media/run-images/<key>``).
RUN_IMAGE_MARKER = "/media/run-images/"
#: Path segment of the API's stable blog-image URL (``/blog/images/<key>``).
BLOG_IMAGE_MARKER = "/blog/images/"
#: Path segment of the API's stable blog-file URL (``/blog/files/<key>``).
BLOG_FILE_MARKER = "/blog/files/"

CONTENT_TYPE_EXTENSIONS: dict[str, set[str]] = {
    "image/jpeg": {".jpg", ".jpeg"},
    "image/png": {".png"},
    "image/webp": {".webp"},
    "image/avif": {".avif"},
}


class S3ConfigurationError(RuntimeError):
    """Raised when required server-side S3 settings are incomplete."""


class S3PresignError(RuntimeError):
    """Raised when AWS cannot generate an upload policy."""


class S3DownloadError(RuntimeError):
    """Raised when an object cannot be read back out of S3."""


class S3UploadError(RuntimeError):
    """Raised when AWS cannot store an uploaded project image."""


def _slug(value: str, fallback: str) -> str:
    ascii_value = (
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value.casefold()).strip("-")
    return (slug or fallback)[:80]


def _safe_filename(file_name: str, content_type: str) -> str:
    # Normalise Windows separators before PurePosixPath strips any directory
    # supplied by a browser. Object keys never reuse a client-provided path.
    basename = PurePosixPath(file_name.replace("\\", "/")).name
    suffix = PurePosixPath(basename).suffix.casefold()
    if suffix not in CONTENT_TYPE_EXTENSIONS[content_type]:
        raise ValueError("File extension does not match its image content type.")

    stem = basename[: -len(suffix)]
    safe_stem = _slug(stem, "image")
    return f"{safe_stem}{suffix}"


def build_project_image_key(data: PresignUploadRequest) -> str:
    """Build a readable, collision-safe key under the deployment prefix."""

    root = _slug(settings.FOLDER.strip("/"), "staging")
    project = _slug(data.project_name, "project")
    stage = _slug(data.stage_name, "stage")
    filename = _safe_filename(data.file_name, data.content_type)
    unique_filename = f"{uuid4().hex}-{filename}"
    return (
        f"{root}/projects/{project}/stages/"
        f"{data.stage_position:02d}-{stage}/{unique_filename}"
    )


def validate_project_image_key(object_key: str) -> str:
    """Allow reads only from the current environment's project hierarchy."""

    normalized = object_key.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(normalized).parts
    root = _slug(settings.FOLDER.strip("/"), "staging")
    if (
        not normalized.startswith(f"{root}/projects/")
        or ".." in parts
        or len(parts) < 6
    ):
        raise ValueError("Invalid project image key.")
    return normalized


@lru_cache
def get_s3_client():
    if not settings.S3_BUCKET_NAME:
        raise S3ConfigurationError("S3_BUCKET_NAME is not configured.")
    if bool(settings.AWS_ACCESS_KEY_ID) != bool(settings.AWS_SECRET_ACCESS_KEY):
        raise S3ConfigurationError("AWS credentials are incomplete.")

    options: dict[str, Any] = {
        "service_name": "s3",
        "region_name": settings.AWS_REGION,
        # Pin the regional endpoint. Some bucket/SDK combinations otherwise
        # sign the legacy global hostname, which S3 redirects and invalidates.
        "endpoint_url": f"https://s3.{settings.AWS_REGION}.amazonaws.com",
        "config": Config(
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
        ),
    }
    # Leave credentials unset when running under an IAM role so boto3 can use
    # its standard credential chain. Local development may provide both.
    if settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY:
        options["aws_access_key_id"] = settings.AWS_ACCESS_KEY_ID
        options["aws_secret_access_key"] = settings.AWS_SECRET_ACCESS_KEY
    return boto3.client(**options)


def _object_url(object_key: str) -> str:
    bucket = settings.S3_BUCKET_NAME
    region = settings.AWS_REGION
    encoded_key = quote(object_key, safe="/")
    return f"https://{bucket}.s3.{region}.amazonaws.com/{encoded_key}"


def generate_project_image_upload(data: PresignUploadRequest) -> PresignUploadResponse:
    """Return an S3 POST policy constrained to one image key and 10 MB."""

    object_key = build_project_image_key(data)
    try:
        upload = get_s3_client().generate_presigned_post(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Fields={
                "Content-Type": data.content_type,
                "Cache-Control": PROJECT_MEDIA_CACHE_CONTROL,
            },
            Conditions=[
                {"Content-Type": data.content_type},
                {"Cache-Control": PROJECT_MEDIA_CACHE_CONTROL},
                ["content-length-range", 1, MAX_PROJECT_IMAGE_BYTES],
            ],
            ExpiresIn=UPLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 upload.") from exc

    stored_url = _object_url(object_key)
    return PresignUploadResponse(
        upload_url=upload["url"],
        upload_fields=upload["fields"],
        object_key=object_key,
        file_url=public_project_media_url(stored_url) or stored_url,
        expires_in=UPLOAD_EXPIRES_SECONDS,
    )


PROJECT_IMAGE_MAX_EDGE = 1600


def resize_project_image(content: bytes) -> bytes:
    """Shrink a stage photo to a JPEG whose longest side is at most 1600px."""

    from io import BytesIO

    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(BytesIO(content)) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode != "RGB":
                image = image.convert("RGB")
            image.thumbnail(
                (PROJECT_IMAGE_MAX_EDGE, PROJECT_IMAGE_MAX_EDGE),
                Image.Resampling.LANCZOS,
            )
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=82, optimize=True)
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("Image could not be processed.") from exc
    resized = buffer.getvalue()
    if not resized or len(resized) > MAX_PROJECT_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 10 MB.")
    return resized


def store_project_image(
    data: PresignUploadRequest,
    content: bytes,
) -> ProjectImageUploadResponse:
    """Resize one stage photo and store it under its project/stage key."""

    if not content or len(content) > MAX_PROJECT_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 10 MB.")

    resized = resize_project_image(content)
    stored_as = data.model_copy(
        update={
            "content_type": "image/jpeg",
            "file_name": "stage.jpg",
            "size_bytes": len(resized),
        }
    )
    object_key = build_project_image_key(stored_as)
    try:
        get_s3_client().put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Body=resized,
            ContentType="image/jpeg",
            CacheControl=PROJECT_MEDIA_CACHE_CONTROL,
        )
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not store the S3 object.") from exc

    return ProjectImageUploadResponse(
        object_key=object_key,
        file_url=public_project_media_url(_object_url(object_key)) or _object_url(object_key),
    )


def build_project_report_key(
    *,
    project_name: str,
    stage_name: str,
    stage_position: int,
    file_name: str,
) -> str:
    """Build a collision-safe report key beside the stage's photos."""

    root = _slug(settings.FOLDER.strip("/"), "staging")
    project = _slug(project_name, "project")
    stage = _slug(stage_name, "stage")
    stem = _slug(PurePosixPath(file_name.replace("\\", "/")).stem, "report")
    return (
        f"{root}/projects/{project}/stages/"
        f"{stage_position:02d}-{stage}/reports/{uuid4().hex}-{stem}.pdf"
    )


def generate_project_report_upload(
    data: PresignReportUploadRequest,
) -> PresignUploadResponse:
    """Return an S3 POST policy constrained to one PDF key and 15 MB.

    Unlike store_project_report this can't sniff the %PDF header, but the
    policy pins Content-Type, so S3 always serves the object as a PDF.
    """

    object_key = build_project_report_key(
        project_name=data.project_name,
        stage_name=data.stage_name,
        stage_position=data.stage_position,
        file_name=data.file_name,
    )
    try:
        upload = get_s3_client().generate_presigned_post(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Fields={
                "Content-Type": "application/pdf",
                "Cache-Control": PROJECT_MEDIA_CACHE_CONTROL,
            },
            Conditions=[
                {"Content-Type": "application/pdf"},
                {"Cache-Control": PROJECT_MEDIA_CACHE_CONTROL},
                ["content-length-range", 1, MAX_PROJECT_REPORT_BYTES],
            ],
            ExpiresIn=UPLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 upload.") from exc

    stored_url = _object_url(object_key)
    return PresignUploadResponse(
        upload_url=upload["url"],
        upload_fields=upload["fields"],
        object_key=object_key,
        file_url=public_project_media_url(stored_url) or stored_url,
        expires_in=UPLOAD_EXPIRES_SECONDS,
    )


def store_project_report(
    *,
    project_name: str,
    stage_name: str,
    stage_position: int,
    file_name: str,
    content: bytes,
) -> ProjectImageUploadResponse:
    """Store an optional stage report PDF and return its public URL."""

    if not content or len(content) > MAX_PROJECT_REPORT_BYTES:
        raise ValueError("Report must be a PDF between 1 byte and 15 MB.")
    if not content.startswith(b"%PDF"):
        raise ValueError("Report must be a PDF.")

    object_key = build_project_report_key(
        project_name=project_name,
        stage_name=stage_name,
        stage_position=stage_position,
        file_name=file_name,
    )
    try:
        get_s3_client().put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Body=content,
            ContentType="application/pdf",
            CacheControl=PROJECT_MEDIA_CACHE_CONTROL,
        )
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not store the S3 object.") from exc

    stored_url = _object_url(object_key)
    return ProjectImageUploadResponse(
        object_key=object_key,
        file_url=public_project_media_url(stored_url) or stored_url,
    )


def generate_project_image_download(object_key: str) -> str:
    """Generate a short-lived read URL while keeping the S3 bucket private."""

    validated_key = validate_project_image_key(object_key)
    try:
        return get_s3_client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": settings.S3_BUCKET_NAME,
                "Key": validated_key,
                "ResponseContentDisposition": "inline",
            },
            ExpiresIn=DOWNLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 download.") from exc


def build_run_image_key(data: RunImageUploadRequest) -> str:
    root = _slug(settings.FOLDER.strip("/"), "staging")
    run_name = _slug(data.run_name, "run")
    filename = _safe_filename(data.file_name, data.content_type)
    return f"{root}/runs/{run_name}/{uuid4().hex}-{filename}"


def validate_run_image_key(object_key: str) -> str:
    normalized = object_key.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(normalized).parts
    root = _slug(settings.FOLDER.strip("/"), "staging")
    if not normalized.startswith(f"{root}/runs/") or ".." in parts or len(parts) < 4:
        raise ValueError("Invalid run image key.")
    return normalized


def store_run_image(
    data: RunImageUploadRequest,
    content: bytes,
) -> RunImageUploadResponse:
    if not content or len(content) > MAX_RUN_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 10 MB.")
    object_key = build_run_image_key(data)
    try:
        get_s3_client().put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Body=content,
            ContentType=data.content_type,
            CacheControl="public, max-age=31536000, immutable",
        )
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not store the S3 object.") from exc
    return RunImageUploadResponse(
        object_key=object_key,
        file_url=_object_url(object_key),
    )


def run_story_prefix(run_name: str) -> str:
    """Folder for one run's story-map photos, beside its other run images.

    It sits under ``<root>/runs/`` so the public run-image route and the CDN
    rewrite serve story photos like any other run image.
    """

    root = _slug(settings.FOLDER.strip("/"), "staging")
    return f"{root}/runs/{_slug(run_name, 'run')}/story/"


def generate_run_story_upload(run_name: str, content_type: str) -> PresignUploadResponse:
    """Return an S3 POST policy for one story photo, capped at 10 MB.

    The browser uploads straight to S3 (like project photos) so phone photos
    never pass through the web app's size-limited /api proxy.
    """

    extension = min(CONTENT_TYPE_EXTENSIONS[content_type], key=len)
    object_key = f"{run_story_prefix(run_name)}{uuid4().hex}{extension}"
    try:
        upload = get_s3_client().generate_presigned_post(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Fields={
                "Content-Type": content_type,
                "Cache-Control": PROJECT_MEDIA_CACHE_CONTROL,
            },
            Conditions=[
                {"Content-Type": content_type},
                {"Cache-Control": PROJECT_MEDIA_CACHE_CONTROL},
                ["content-length-range", 1, MAX_RUN_IMAGE_BYTES],
            ],
            ExpiresIn=UPLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 upload.") from exc

    return PresignUploadResponse(
        upload_url=upload["url"],
        upload_fields=upload["fields"],
        object_key=object_key,
        file_url=run_image_cdn_url(object_key) or _object_url(object_key),
        expires_in=UPLOAD_EXPIRES_SECONDS,
    )


def run_image_size(object_key: str) -> int | None:
    """Size in bytes of a stored run image, or None if nothing is there."""

    validated_key = validate_run_image_key(object_key)
    try:
        head = get_s3_client().head_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=validated_key,
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
            return None
        raise S3DownloadError("Could not read the S3 object.") from exc
    except BotoCoreError as exc:
        raise S3DownloadError("Could not read the S3 object.") from exc
    return int(head.get("ContentLength") or 0)


def delete_run_image(object_key: str) -> None:
    """Remove a run image we stored. A missing object is not an error."""

    validated_key = validate_run_image_key(object_key)
    try:
        get_s3_client().delete_object(Bucket=settings.S3_BUCKET_NAME, Key=validated_key)
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not delete the S3 object.") from exc


def blog_image_prefix(user_id: int) -> str:
    """Folder for the photos one writer uploads for their blog posts."""

    root = _slug(settings.FOLDER.strip("/"), "staging")
    return f"{root}/blog/{int(user_id)}/"


def validate_blog_image_key(object_key: str) -> str:
    normalized = object_key.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(normalized).parts
    root = _slug(settings.FOLDER.strip("/"), "staging")
    if (
        not normalized.startswith(f"{root}/blog/")
        or ".." in parts
        or len(parts) != 4
        or not parts[2].isdigit()
    ):
        raise ValueError("Invalid blog image key.")
    return normalized


def generate_blog_image_upload(user_id: int, content_type: str) -> PresignUploadResponse:
    """Return an S3 POST policy for one blog photo, capped at 10 MB.

    The browser uploads straight to S3, like story photos, so phone photos
    never pass through the web app's size-limited /api proxy. ``file_url`` is
    the raw S3 URL; the blog router swaps in the API's stable URL.
    """

    extension = min(CONTENT_TYPE_EXTENSIONS[content_type], key=len)
    object_key = f"{blog_image_prefix(user_id)}{uuid4().hex}{extension}"
    try:
        upload = get_s3_client().generate_presigned_post(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Fields={
                "Content-Type": content_type,
                "Cache-Control": PROJECT_MEDIA_CACHE_CONTROL,
            },
            Conditions=[
                {"Content-Type": content_type},
                {"Cache-Control": PROJECT_MEDIA_CACHE_CONTROL},
                ["content-length-range", 1, MAX_BLOG_IMAGE_BYTES],
            ],
            ExpiresIn=UPLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 upload.") from exc

    return PresignUploadResponse(
        upload_url=upload["url"],
        upload_fields=upload["fields"],
        object_key=object_key,
        file_url=_object_url(object_key),
        expires_in=UPLOAD_EXPIRES_SECONDS,
    )


def blog_image_key_from_url(url: str | None) -> str | None:
    """Extract a validated blog-image key from one of our stable blog URLs."""

    if not url:
        return None
    path = url.split("?", 1)[0].split("#", 1)[0]
    if BLOG_IMAGE_MARKER not in path:
        return None
    try:
        return validate_blog_image_key(unquote(path.split(BLOG_IMAGE_MARKER, 1)[1]))
    except ValueError:
        return None


def generate_blog_image_download(object_key: str) -> str:
    validated_key = validate_blog_image_key(object_key)
    try:
        return get_s3_client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": settings.S3_BUCKET_NAME,
                "Key": validated_key,
                "ResponseContentDisposition": "inline",
            },
            ExpiresIn=DOWNLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 download.") from exc


def blog_file_prefix(user_id: int) -> str:
    """Folder for the PDFs one writer attaches to their blog posts.

    Kept apart from ``blog/`` so a file key can never pass as a photo key
    (and the other way round).
    """

    root = _slug(settings.FOLDER.strip("/"), "staging")
    return f"{root}/blog-files/{int(user_id)}/"


def build_blog_file_key(user_id: int, file_name: str) -> str:
    """``<root>/blog-files/<user>/<random>-<readable-name>.pdf``.

    The random part keeps keys unguessable and collision-free; the readable
    part is only there so the download has a sensible name.
    """

    basename = PurePosixPath(file_name.replace("\\", "/")).name
    stem = basename[:-4] if basename.casefold().endswith(".pdf") else basename
    return f"{blog_file_prefix(user_id)}{uuid4().hex[:16]}-{_slug(stem, 'document')}.pdf"


def validate_blog_file_key(object_key: str) -> str:
    normalized = object_key.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(normalized).parts
    root = _slug(settings.FOLDER.strip("/"), "staging")
    if (
        not normalized.startswith(f"{root}/blog-files/")
        or ".." in parts
        or len(parts) != 4
        or not parts[2].isdigit()
        or not re.fullmatch(r"[0-9a-f]{16}-[a-z0-9-]{1,80}\.pdf", parts[3])
    ):
        raise ValueError("Invalid blog file key.")
    return normalized


def generate_blog_file_upload(user_id: int, file_name: str) -> PresignUploadResponse:
    """Return an S3 POST policy for one PDF, capped at MAX_BLOG_FILE_BYTES.

    Like blog photos, the browser (or the import script) uploads straight to
    S3. The policy pins Content-Type, so S3 always serves the object as a PDF.
    ``file_url`` is the raw S3 URL; the blog router swaps in the API's stable URL.
    """

    object_key = build_blog_file_key(user_id, file_name)
    try:
        upload = get_s3_client().generate_presigned_post(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Fields={
                "Content-Type": "application/pdf",
                "Cache-Control": PROJECT_MEDIA_CACHE_CONTROL,
            },
            Conditions=[
                {"Content-Type": "application/pdf"},
                {"Cache-Control": PROJECT_MEDIA_CACHE_CONTROL},
                ["content-length-range", 1, MAX_BLOG_FILE_BYTES],
            ],
            ExpiresIn=UPLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 upload.") from exc

    return PresignUploadResponse(
        upload_url=upload["url"],
        upload_fields=upload["fields"],
        object_key=object_key,
        file_url=_object_url(object_key),
        expires_in=UPLOAD_EXPIRES_SECONDS,
    )


def generate_blog_file_download(object_key: str) -> str:
    """A short-lived signed link that opens the PDF in the browser."""

    validated_key = validate_blog_file_key(object_key)
    # Drop the random prefix so the saved file is called e.g. "lagos-workshop-report.pdf".
    download_name = PurePosixPath(validated_key).name.split("-", 1)[1]
    try:
        return get_s3_client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": settings.S3_BUCKET_NAME,
                "Key": validated_key,
                "ResponseContentDisposition": f'inline; filename="{download_name}"',
                "ResponseContentType": "application/pdf",
            },
            ExpiresIn=DOWNLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 download.") from exc



# ---------------------------------------------------------------- insight briefs


#: Bytes read from the front of an uploaded brief to check it is a PDF.
PDF_MAGIC = b"%PDF-"


def insight_brief_prefix(hub_id: int) -> str:
    """Folder for one hub's insight briefs (public PDFs shown on its hub page)."""

    root = _slug(settings.FOLDER.strip("/"), "staging")
    return f"{root}/insight-briefs/{int(hub_id)}/"


def build_insight_brief_key(hub_id: int, file_name: str) -> str:
    """``<root>/insight-briefs/<hub>/<random>-<readable-name>.pdf``."""

    basename = PurePosixPath(file_name.replace("\\", "/")).name
    stem = basename[:-4] if basename.casefold().endswith(".pdf") else basename
    return f"{insight_brief_prefix(hub_id)}{uuid4().hex[:16]}-{_slug(stem, 'brief')}.pdf"


def validate_insight_brief_key(object_key: str, hub_id: int | None = None) -> str:
    """Accept only keys this API hands out, optionally for one hub only."""

    normalized = object_key.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(normalized).parts
    root = _slug(settings.FOLDER.strip("/"), "staging")
    if (
        not normalized.startswith(f"{root}/insight-briefs/")
        or ".." in parts
        or len(parts) != 4
        or not parts[2].isdigit()
        or (hub_id is not None and int(parts[2]) != int(hub_id))
        or not re.fullmatch(r"[0-9a-f]{16}-[a-z0-9-]{1,80}\.pdf", parts[3])
    ):
        raise ValueError("Invalid insight brief key.")
    return normalized


def generate_insight_brief_upload(hub_id: int, file_name: str) -> PresignUploadResponse:
    """An S3 POST policy for one brief PDF, capped at MAX_INSIGHT_BRIEF_BYTES."""

    object_key = build_insight_brief_key(hub_id, file_name)
    try:
        upload = get_s3_client().generate_presigned_post(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Fields={
                "Content-Type": "application/pdf",
                "Cache-Control": PROJECT_MEDIA_CACHE_CONTROL,
            },
            Conditions=[
                {"Content-Type": "application/pdf"},
                {"Cache-Control": PROJECT_MEDIA_CACHE_CONTROL},
                ["content-length-range", 1, MAX_INSIGHT_BRIEF_BYTES],
            ],
            ExpiresIn=UPLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 upload.") from exc

    return PresignUploadResponse(
        upload_url=upload["url"],
        upload_fields=upload["fields"],
        object_key=object_key,
        file_url=_object_url(object_key),
        expires_in=UPLOAD_EXPIRES_SECONDS,
    )


def inspect_insight_brief(object_key: str) -> tuple[int, bytes] | None:
    """Size and first bytes of an uploaded brief, or None if nothing is there."""

    validated_key = validate_insight_brief_key(object_key)
    client = get_s3_client()
    try:
        response = client.get_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=validated_key,
            Range=f"bytes=0-{len(PDF_MAGIC) - 1}",
        )
        start = response["Body"].read(len(PDF_MAGIC))
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
            return None
        raise S3DownloadError("Could not read the S3 object.") from exc
    except BotoCoreError as exc:
        raise S3DownloadError("Could not read the S3 object.") from exc
    # "bytes 0-4/284312" -> 284312
    total = str(response.get("ContentRange") or "").rpartition("/")[2]
    size = int(total) if total.isdigit() else int(response.get("ContentLength") or 0)
    return size, start


def insight_brief_download_name(title: str) -> str:
    """A readable, header-safe file name such as "Accra 1st Quarter Brief.pdf"."""

    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9 ._()'&,-]+", " ", ascii_title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")[:120]
    return f"{cleaned or 'insight-brief'}.pdf"


def generate_insight_brief_download(
    object_key: str,
    title: str,
    *,
    attachment: bool = False,
) -> str:
    """A short-lived signed link that opens (or saves) the brief."""

    validated_key = validate_insight_brief_key(object_key)
    disposition = "attachment" if attachment else "inline"
    name = insight_brief_download_name(title)
    try:
        return get_s3_client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": settings.S3_BUCKET_NAME,
                "Key": validated_key,
                "ResponseContentDisposition": f'{disposition}; filename="{name}"',
                "ResponseContentType": "application/pdf",
            },
            ExpiresIn=DOWNLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 download.") from exc


def delete_insight_brief(object_key: str) -> None:
    """Remove a brief's PDF. A missing object is not an error."""

    validated_key = validate_insight_brief_key(object_key)
    try:
        get_s3_client().delete_object(Bucket=settings.S3_BUCKET_NAME, Key=validated_key)
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not delete the S3 object.") from exc

def build_profile_image_key(data: ProfileImageUploadRequest) -> str:
    root = _slug(settings.FOLDER.strip("/"), "staging")
    filename = _safe_filename(data.file_name, data.content_type)
    return f"{root}/profiles/{data.user_id}/{uuid4().hex}-{filename}"


def validate_profile_image_key(object_key: str) -> str:
    normalized = object_key.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(normalized).parts
    root = _slug(settings.FOLDER.strip("/"), "staging")
    if (
        not normalized.startswith(f"{root}/profiles/")
        or ".." in parts
        or len(parts) < 4
    ):
        raise ValueError("Invalid profile image key.")
    return normalized


def store_profile_image(
    data: ProfileImageUploadRequest,
    content: bytes,
) -> ProfileImageUploadResponse:
    if not content or len(content) > MAX_PROFILE_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 5 MB.")
    object_key = build_profile_image_key(data)
    try:
        get_s3_client().put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Body=content,
            ContentType=data.content_type,
            CacheControl="public, max-age=31536000, immutable",
        )
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not store the S3 object.") from exc
    return ProfileImageUploadResponse(
        object_key=object_key,
        file_url=_object_url(object_key),
    )


def generate_profile_image_download(object_key: str) -> str:
    validated_key = validate_profile_image_key(object_key)
    try:
        return get_s3_client().generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.S3_BUCKET_NAME, "Key": validated_key},
            ExpiresIn=DOWNLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 download.") from exc


def fetch_run_image(object_key: str) -> bytes:
    """Read a run image out of S3 for server-side embedding, e.g. in a brief."""
    validated_key = validate_run_image_key(object_key)
    try:
        response = get_s3_client().get_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=validated_key,
        )
        content = response["Body"].read(MAX_RUN_IMAGE_BYTES + 1)
    except (BotoCoreError, ClientError) as exc:
        raise S3DownloadError("Could not read the S3 object.") from exc
    if not content or len(content) > MAX_RUN_IMAGE_BYTES:
        raise S3DownloadError("Run image is empty or larger than the upload limit.")
    return content


def _cdn_base() -> str:
    return settings.MEDIA_CDN_URL.strip().rstrip("/")


def project_media_key_from_url(url: str | None) -> str | None:
    """Return the S3 key when a URL points at a project file we stored."""

    if not url:
        return None
    path = unquote(url.split("?", 1)[0].split("#", 1)[0]).replace("\\", "/")
    root = _slug(settings.FOLDER.strip("/"), "staging")
    marker = f"{root}/projects/"
    index = path.find(marker)
    if index < 0:
        return None
    key = path[index:].lstrip("/")
    parts = PurePosixPath(key).parts
    if ".." in parts or len(parts) < 4:
        return None
    return key


def public_project_media_url(url: str | None) -> str | None:
    """Rewrite a stored project file to CloudFront. Other URLs stay as they are."""

    key = project_media_key_from_url(url)
    cdn = _cdn_base()
    if key is None or not cdn:
        return url
    return f"{cdn}/{quote(key, safe='/')}"


PARTNER_LOGO_MAX_EDGE = 800


def resize_partner_logo(content: bytes) -> bytes:
    """Shrink a partner logo to a PNG whose longest side is at most 800px."""

    from io import BytesIO

    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(BytesIO(content)) as image:
            image = ImageOps.exif_transpose(image)
            image = image.convert("RGBA")
            image.thumbnail(
                (PARTNER_LOGO_MAX_EDGE, PARTNER_LOGO_MAX_EDGE),
                Image.Resampling.LANCZOS,
            )
            buffer = BytesIO()
            image.save(buffer, format="PNG", optimize=True)
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("Image could not be processed.") from exc
    resized = buffer.getvalue()
    if not resized or len(resized) > MAX_PARTNER_LOGO_BYTES:
        raise ValueError("Logo must be between 1 byte and 5 MB.")
    return resized


def store_partner_logo(file_name: str, content: bytes) -> ProjectImageUploadResponse:
    """Resize one partner logo and store it under the partners prefix."""

    if not content or len(content) > MAX_PARTNER_LOGO_BYTES:
        raise ValueError("Logo must be between 1 byte and 5 MB.")

    resized = resize_partner_logo(content)
    stem = _slug(PurePosixPath(file_name).stem, "logo")
    root = _slug(settings.FOLDER.strip("/"), "staging")
    object_key = f"{root}/partners/{uuid4().hex}-{stem}.png"
    try:
        get_s3_client().put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Body=resized,
            ContentType="image/png",
            CacheControl="public, max-age=31536000, immutable",
        )
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not store the S3 object.") from exc

    stored_url = _object_url(object_key)
    return ProjectImageUploadResponse(
        object_key=object_key,
        file_url=public_partner_media_url(stored_url) or stored_url,
    )


def partner_media_key_from_url(url: str | None) -> str | None:
    """Return the S3 key when a URL points at a partner logo we stored."""

    if not url:
        return None
    path = unquote(url.split("?", 1)[0].split("#", 1)[0]).replace("\\", "/")
    root = _slug(settings.FOLDER.strip("/"), "staging")
    marker = f"{root}/partners/"
    index = path.find(marker)
    if index < 0:
        return None
    key = path[index:].lstrip("/")
    parts = PurePosixPath(key).parts
    if ".." in parts or len(parts) < 3:
        return None
    return key


def public_partner_media_url(url: str | None) -> str | None:
    """Rewrite a stored partner logo to CloudFront. Other URLs stay as they are."""

    key = partner_media_key_from_url(url)
    cdn = _cdn_base()
    if key is None or not cdn:
        return url
    return f"{cdn}/{quote(key, safe='/')}"


def store_hub_image(hub_id: int, file_name: str, content: bytes, *, logo: bool) -> ProjectImageUploadResponse:
    """Resize one hub-page image (photo or partner logo) and store it under
    ``<root>/hubs/<hub_id>/``. Photos become JPEGs up to 1600px; logos keep
    their transparency as PNGs up to 800px."""

    if not content or len(content) > MAX_HUB_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 10 MB.")
    if logo:
        body, extension, content_type = resize_partner_logo(content), "png", "image/png"
    else:
        body, extension, content_type = resize_project_image(content), "jpg", "image/jpeg"
    stem = _slug(PurePosixPath(file_name).stem, "image")
    root = _slug(settings.FOLDER.strip("/"), "staging")
    object_key = f"{root}/hubs/{int(hub_id)}/{uuid4().hex}-{stem}.{extension}"
    try:
        get_s3_client().put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Body=body,
            ContentType=content_type,
            CacheControl=PROJECT_MEDIA_CACHE_CONTROL,
        )
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not store the S3 object.") from exc

    cdn = _cdn_base()
    url = f"{cdn}/{quote(object_key, safe='/')}" if cdn else _object_url(object_key)
    return ProjectImageUploadResponse(object_key=object_key, file_url=url)


def run_image_key_from_url(url: str | None) -> str | None:
    """Extract a validated run-image key from a stored API or CDN URL."""

    if not url:
        return None
    path = url.split("?", 1)[0].split("#", 1)[0]
    cdn = _cdn_base()
    if RUN_IMAGE_MARKER in path:
        raw_key = path.split(RUN_IMAGE_MARKER, 1)[1]
    elif cdn and path.startswith(f"{cdn}/"):
        raw_key = path[len(cdn) + 1 :]
    else:
        return None
    try:
        return validate_run_image_key(unquote(raw_key))
    except ValueError:
        return None


def run_image_cdn_url(object_key: str) -> str | None:
    cdn = _cdn_base()
    if not cdn:
        return None
    return f"{cdn}/{quote(validate_run_image_key(object_key), safe='/')}"


def public_run_image_url(url: str | None) -> str | None:
    """Rewrite our own run-image links to the CDN; leave any other URL as-is."""

    key = run_image_key_from_url(url)
    if key is None:
        return url
    return run_image_cdn_url(key) or url


def generate_run_image_download(object_key: str) -> str:
    validated_key = validate_run_image_key(object_key)
    try:
        return get_s3_client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": settings.S3_BUCKET_NAME,
                "Key": validated_key,
                "ResponseContentDisposition": "inline",
            },
            ExpiresIn=DOWNLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 download.") from exc


def build_device_report_image_key(data: DeviceReportImageUploadRequest) -> str:
    root = _slug(settings.FOLDER.strip("/"), "staging")
    device = _slug(data.sensor_package_name, "device")
    filename = _safe_filename(data.file_name, data.content_type)
    return f"{root}/devices/{device}/reports/{uuid4().hex}-{filename}"


def validate_device_report_image_key(object_key: str) -> str:
    normalized = object_key.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(normalized).parts
    root = _slug(settings.FOLDER.strip("/"), "staging")
    if not normalized.startswith(f"{root}/devices/") or ".." in parts or len(parts) < 5:
        raise ValueError("Invalid device report image key.")
    return normalized


def store_device_report_image(
    data: DeviceReportImageUploadRequest,
    content: bytes,
) -> DeviceReportImageUploadResponse:
    if not content or len(content) > MAX_DEVICE_REPORT_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 10 MB.")
    object_key = build_device_report_image_key(data)
    try:
        get_s3_client().put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Body=content,
            ContentType=data.content_type,
            CacheControl="public, max-age=31536000, immutable",
        )
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not store the S3 object.") from exc
    return DeviceReportImageUploadResponse(
        object_key=object_key,
        file_url=_object_url(object_key),
    )


def generate_device_report_image_download(object_key: str) -> str:
    validated_key = validate_device_report_image_key(object_key)
    try:
        return get_s3_client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": settings.S3_BUCKET_NAME,
                "Key": validated_key,
                "ResponseContentDisposition": "inline",
            },
            ExpiresIn=DOWNLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the S3 download.") from exc


def build_feedback_image_key(data: FeedbackImageUploadRequest) -> str:
    root = _slug(settings.FOLDER.strip("/"), "staging")
    title = _slug(data.title, "feedback")
    filename = _safe_filename(data.file_name, data.content_type)
    return f"{root}/feedback/{title}/{uuid4().hex}-{filename}"


def validate_feedback_image_key(object_key: str) -> str:
    normalized = object_key.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(normalized).parts
    root = _slug(settings.FOLDER.strip("/"), "staging")
    if (
        not normalized.startswith(f"{root}/feedback/")
        or ".." in parts
        or len(parts) < 4
    ):
        raise ValueError("Invalid feedback image key.")
    return normalized


def store_feedback_image(
    data: FeedbackImageUploadRequest,
    content: bytes,
) -> FeedbackImageUploadResponse:
    if not content or len(content) > MAX_FEEDBACK_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 10 MB.")
    object_key = build_feedback_image_key(data)
    try:
        get_s3_client().put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=object_key,
            Body=content,
            ContentType=data.content_type,
            CacheControl="public, max-age=31536000, immutable",
        )
    except (BotoCoreError, ClientError) as exc:
        raise S3UploadError("Could not store the S3 object.") from exc
    return FeedbackImageUploadResponse(
        object_key=object_key,
        file_url=_object_url(object_key),
    )


def generate_feedback_image_download(object_key: str) -> str:
    validated_key = validate_feedback_image_key(object_key)
    try:
        return get_s3_client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": settings.S3_BUCKET_NAME,
                "Key": validated_key,
                "ResponseContentDisposition": "inline",
            },
            ExpiresIn=DOWNLOAD_EXPIRES_SECONDS,
        )
    except (BotoCoreError, ClientError, ValueError) as exc:
        raise S3PresignError("Could not prepare the feedback image.") from exc
