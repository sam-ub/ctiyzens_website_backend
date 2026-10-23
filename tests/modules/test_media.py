import re

import pytest
from pydantic import ValidationError

from app.modules.media import s3
from app.modules.media.schemas import (
    MAX_PROJECT_IMAGE_BYTES,
    MAX_PROJECT_REPORT_BYTES,
    PresignReportUploadRequest,
    PresignUploadRequest,
)


def upload_request(**changes) -> PresignUploadRequest:
    payload = {
        "file_name": "Community Planning.JPG",
        "content_type": "image/jpeg",
        "size_bytes": 2_048_000,
        "project_name": "Lagos Clean-Air Neighbourhoods",
        "stage_name": "Community Mobilisation",
        "stage_position": 2,
    }
    payload.update(changes)
    return PresignUploadRequest.model_validate(payload)


def test_project_image_key_has_readable_staging_hierarchy(monkeypatch) -> None:
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")

    key = s3.build_project_image_key(upload_request())

    assert key.startswith(
        "staging/projects/lagos-clean-air-neighbourhoods/"
        "stages/02-community-mobilisation/"
    )
    assert re.search(r"/[0-9a-f]{32}-community-planning\.jpg$", key)
    assert ".." not in key


def test_project_image_contract_rejects_unsupported_or_oversized_files() -> None:
    with pytest.raises(ValidationError):
        upload_request(content_type="application/pdf")

    with pytest.raises(ValidationError):
        upload_request(size_bytes=MAX_PROJECT_IMAGE_BYTES + 1)


def test_project_image_key_rejects_mismatched_extension() -> None:
    with pytest.raises(ValueError, match="extension does not match"):
        s3.build_project_image_key(upload_request(file_name="not-an-image.exe"))


def test_presigned_post_enforces_content_type_and_size(monkeypatch) -> None:
    captured = {}

    class FakeS3Client:
        def generate_presigned_post(self, **kwargs):
            captured.update(kwargs)
            return {
                "url": "https://uploads.example.test",
                "fields": {"key": kwargs["Key"], "policy": "signed-policy"},
            }

    monkeypatch.setattr(s3, "get_s3_client", lambda: FakeS3Client())
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(s3.settings, "S3_BUCKET_NAME", "cityzens-test")
    monkeypatch.setattr(s3.settings, "AWS_REGION", "eu-west-1")
    monkeypatch.setattr(s3.settings, "MEDIA_CDN_URL", "")

    result = s3.generate_project_image_upload(upload_request())

    assert captured["Bucket"] == "cityzens-test"
    assert captured["Fields"] == {
        "Content-Type": "image/jpeg",
        "Cache-Control": s3.PROJECT_MEDIA_CACHE_CONTROL,
    }
    assert ["content-length-range", 1, MAX_PROJECT_IMAGE_BYTES] in captured[
        "Conditions"
    ]
    assert result.upload_method == "POST"
    assert result.upload_fields["policy"] == "signed-policy"
    assert result.object_key.startswith("staging/projects/")
    assert result.file_url.startswith(
        "https://cityzens-test.s3.eu-west-1.amazonaws.com/staging/projects/"
    )


def test_report_presigned_post_enforces_pdf_and_size(monkeypatch) -> None:
    captured = {}

    class FakeS3Client:
        def generate_presigned_post(self, **kwargs):
            captured.update(kwargs)
            return {
                "url": "https://uploads.example.test",
                "fields": {"key": kwargs["Key"], "policy": "signed-policy"},
            }

    monkeypatch.setattr(s3, "get_s3_client", lambda: FakeS3Client())
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(s3.settings, "S3_BUCKET_NAME", "cityzens-test")
    monkeypatch.setattr(s3.settings, "AWS_REGION", "eu-west-1")
    monkeypatch.setattr(s3.settings, "MEDIA_CDN_URL", "")

    result = s3.generate_project_report_upload(
        PresignReportUploadRequest(
            file_name="Final Report.PDF",
            size_bytes=8_000_000,
            project_name="Lagos Clean-Air Neighbourhoods",
            stage_name="Community Mobilisation",
            stage_position=2,
        )
    )

    assert captured["Fields"]["Content-Type"] == "application/pdf"
    assert {"Content-Type": "application/pdf"} in captured["Conditions"]
    assert ["content-length-range", 1, MAX_PROJECT_REPORT_BYTES] in captured[
        "Conditions"
    ]
    assert re.search(
        r"^staging/projects/lagos-clean-air-neighbourhoods/stages/"
        r"02-community-mobilisation/reports/[0-9a-f]{32}-final-report\.pdf$",
        result.object_key,
    )

    with pytest.raises(ValidationError):
        PresignReportUploadRequest(
            file_name="huge.pdf",
            size_bytes=MAX_PROJECT_REPORT_BYTES + 1,
            project_name="p",
            stage_name="s",
            stage_position=1,
        )


def _jpeg_bytes() -> bytes:
    from io import BytesIO

    from PIL import Image

    image = Image.new("RGB", (2000, 40), color=(220, 40, 20))
    buffer = BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


def test_server_upload_stores_resized_jpeg(monkeypatch) -> None:
    captured = {}

    class FakeS3Client:
        def put_object(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(s3, "get_s3_client", lambda: FakeS3Client())
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(s3.settings, "S3_BUCKET_NAME", "cityzens-test")
    monkeypatch.setattr(s3.settings, "AWS_REGION", "eu-west-1")
    monkeypatch.setattr(s3.settings, "MEDIA_CDN_URL", "https://cdn.example.test")

    original = _jpeg_bytes()
    result = s3.store_project_image(upload_request(size_bytes=len(original)), original)

    assert captured["Bucket"] == "cityzens-test"
    assert captured["Key"].startswith("staging/projects/")
    assert captured["Key"].endswith(".jpg")
    from io import BytesIO

    from PIL import Image

    assert captured["Body"].startswith(b"\xff\xd8")
    assert Image.open(BytesIO(captured["Body"])).size[0] <= 1600
    assert captured["ContentType"] == "image/jpeg"
    assert captured["CacheControl"] == "public, max-age=31536000, immutable"
    assert result.object_key == captured["Key"]
    assert result.file_url.startswith("https://cdn.example.test/staging/projects/")


def test_partner_logo_is_resized_and_served_from_cloudfront(monkeypatch) -> None:
    captured = {}

    class FakeS3Client:
        def put_object(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(s3, "get_s3_client", lambda: FakeS3Client())
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(s3.settings, "S3_BUCKET_NAME", "cityzens-test")
    monkeypatch.setattr(s3.settings, "AWS_REGION", "eu-west-1")
    monkeypatch.setattr(s3.settings, "MEDIA_CDN_URL", "https://cdn.example.test")

    result = s3.store_partner_logo("City Partner.PNG", _jpeg_bytes())

    from io import BytesIO

    from PIL import Image

    stored = Image.open(BytesIO(captured["Body"]))
    assert captured["ContentType"] == "image/png"
    assert captured["Key"].startswith("staging/partners/")
    assert captured["Key"].endswith("-city-partner.png")
    assert max(stored.size) <= 800
    assert result.file_url.startswith("https://cdn.example.test/staging/partners/")
    assert s3.public_partner_media_url(result.file_url) == result.file_url


def test_server_upload_rejects_empty_content() -> None:
    with pytest.raises(ValueError, match="between 1 byte and 10 MB"):
        s3.store_project_image(upload_request(size_bytes=1), b"")


RUN_KEY = "staging/runs/lagos-run/0123456789abcdef0123456789abcdef-flyer.jpg"


def test_run_image_urls_are_rewritten_to_cdn(monkeypatch) -> None:
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(s3.settings, "MEDIA_CDN_URL", "https://cdn.example.test/")
    api_url = f"https://api.example.test/media/run-images/{RUN_KEY}"
    cdn_url = f"https://cdn.example.test/{RUN_KEY}"

    assert s3.public_run_image_url(api_url) == cdn_url
    # Parsing works from either form, so brief covers keep resolving.
    assert s3.run_image_key_from_url(api_url) == RUN_KEY
    assert s3.run_image_key_from_url(cdn_url) == RUN_KEY
    # Organiser-supplied external links are left untouched.
    assert s3.public_run_image_url("https://img.example.org/x.jpg") == (
        "https://img.example.org/x.jpg"
    )
    assert s3.public_run_image_url(None) is None


def test_cdn_never_exposes_other_prefixes(monkeypatch) -> None:
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(s3.settings, "MEDIA_CDN_URL", "https://cdn.example.test")
    private = "https://api.example.test/media/run-images/staging/profiles/1/a.jpg"

    assert s3.public_run_image_url(private) == private
    with pytest.raises(ValueError, match="Invalid run image key"):
        s3.run_image_cdn_url("staging/runs/../profiles/1/a.jpg")


def test_run_image_urls_unchanged_without_cdn(monkeypatch) -> None:
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(s3.settings, "MEDIA_CDN_URL", "")
    api_url = f"https://api.example.test/media/run-images/{RUN_KEY}"

    assert s3.public_run_image_url(api_url) == api_url
    assert s3.run_image_cdn_url(RUN_KEY) is None


def test_download_signing_is_limited_to_project_hierarchy(monkeypatch) -> None:
    captured = {}

    class FakeS3Client:
        def generate_presigned_url(self, operation, **kwargs):
            captured["operation"] = operation
            captured.update(kwargs)
            return "https://signed.example.test/project-image"

    monkeypatch.setattr(s3, "get_s3_client", lambda: FakeS3Client())
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(s3.settings, "S3_BUCKET_NAME", "cityzens-test")
    key = (
        "staging/projects/clean-air/stages/01-planning/"
        "0123456789abcdef0123456789abcdef-evidence.jpg"
    )

    url = s3.generate_project_image_download(key)

    assert url == "https://signed.example.test/project-image"
    assert captured["operation"] == "get_object"
    assert captured["Params"]["Key"] == key
    assert captured["Params"]["ResponseContentDisposition"] == "inline"

    with pytest.raises(ValueError, match="Invalid project image key"):
        s3.generate_project_image_download("staging/private/secret.txt")

    with pytest.raises(ValueError, match="Invalid project image key"):
        s3.generate_project_image_download(
            "staging/projects/example/stages/01-stage/../../private.txt"
        )
