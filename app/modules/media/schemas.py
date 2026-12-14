"""Request and response contracts for secure S3 media uploads."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_PROJECT_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PROJECT_REPORT_BYTES = 15 * 1024 * 1024
MAX_PARTNER_LOGO_BYTES = 5 * 1024 * 1024
MAX_RUN_IMAGE_BYTES = 10 * 1024 * 1024
MAX_DEVICE_REPORT_IMAGE_BYTES = 10 * 1024 * 1024
MAX_FEEDBACK_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PROFILE_IMAGE_BYTES = 5 * 1024 * 1024
MAX_BLOG_IMAGE_BYTES = 10 * 1024 * 1024
#: Reports and other PDFs attached to blog posts (the largest migrated report is ~24 MB).
MAX_BLOG_FILE_BYTES = 30 * 1024 * 1024
#: Hub insight briefs (the current ones are 0.2–2.6 MB).
MAX_INSIGHT_BRIEF_BYTES = 30 * 1024 * 1024
MAX_HUB_IMAGE_BYTES = 10 * 1024 * 1024

ProjectImageContentType = Literal[
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/avif",
]


class PresignUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_name: str = Field(min_length=1, max_length=255)
    content_type: ProjectImageContentType
    size_bytes: int = Field(ge=1, le=MAX_PROJECT_IMAGE_BYTES)
    project_name: str = Field(min_length=1, max_length=255)
    stage_name: str = Field(min_length=1, max_length=255)
    stage_position: int = Field(ge=1, le=100)


class PresignReportUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_name: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1, le=MAX_PROJECT_REPORT_BYTES)
    project_name: str = Field(min_length=1, max_length=255)
    stage_name: str = Field(min_length=1, max_length=255)
    stage_position: int = Field(ge=1, le=100)


class PresignUploadResponse(BaseModel):
    upload_method: Literal["POST"] = "POST"
    upload_url: str
    upload_fields: dict[str, str]
    object_key: str
    file_url: str
    expires_in: int


class ProjectImageUploadResponse(BaseModel):
    object_key: str
    file_url: str


class RunImageUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_name: str = Field(min_length=1, max_length=255)
    content_type: ProjectImageContentType
    size_bytes: int = Field(ge=1, le=MAX_RUN_IMAGE_BYTES)
    run_name: str = Field(min_length=1, max_length=255)


class RunImageUploadResponse(BaseModel):
    object_key: str
    file_url: str


class ProfileImageUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_name: str = Field(min_length=1, max_length=255)
    content_type: ProjectImageContentType
    size_bytes: int = Field(ge=1, le=MAX_PROFILE_IMAGE_BYTES)
    user_id: int = Field(gt=0)


class ProfileImageUploadResponse(BaseModel):
    object_key: str
    file_url: str


class DeviceReportImageUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_name: str = Field(min_length=1, max_length=255)
    content_type: ProjectImageContentType
    size_bytes: int = Field(ge=1, le=MAX_DEVICE_REPORT_IMAGE_BYTES)
    sensor_package_name: str = Field(min_length=1, max_length=255)


class DeviceReportImageUploadResponse(BaseModel):
    object_key: str
    file_url: str


class FeedbackImageUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_name: str = Field(min_length=1, max_length=255)
    content_type: ProjectImageContentType
    size_bytes: int = Field(ge=1, le=MAX_FEEDBACK_IMAGE_BYTES)
    title: str = Field(min_length=1, max_length=255)


class FeedbackImageUploadResponse(BaseModel):
    object_key: str
    file_url: str
