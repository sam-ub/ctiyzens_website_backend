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
    MAX_DEVICE_REPORT_IMAGE_BYTES,
    MAX_FEEDBACK_IMAGE_BYTES,
    MAX_PROFILE_IMAGE_BYTES,
    MAX_PROJECT_IMAGE_BYTES,
    MAX_RUN_IMAGE_BYTES,
    DeviceReportImageUploadRequest,
    DeviceReportImageUploadResponse,
    FeedbackImageUploadRequest,
    FeedbackImageUploadResponse,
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

#: Path segment of the API's stable run-image URL (``/media/run-images/<key>``).
RUN_IMAGE_MARKER = "/media/run-images/"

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
            Fields={"Content-Type": data.content_type},
            Conditions=[
                {"Content-Type": data.content_type},
                ["content-length-range", 1, MAX_PROJECT_IMAGE_BYTES],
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


def store_project_image(
    data: PresignUploadRequest,
    content: bytes,
) -> ProjectImageUploadResponse:
    """Store one validated image under its organized project/stage key."""

    if not content or len(content) > MAX_PROJECT_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 10 MB.")

    object_key = build_project_image_key(data)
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

    return ProjectImageUploadResponse(
        object_key=object_key,
        file_url=_object_url(object_key),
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
