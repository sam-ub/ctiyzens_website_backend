"""
Media module router.

Endpoints (planned):
- POST /media/presign-upload    (returns S3 presigned PUT URL + object key)
- GET  /media/{key}/presign-download
- DELETE /media/{key}
"""
from fastapi import APIRouter

router = APIRouter(prefix="/media", tags=["media"])

# TODO: implement endpoints, delegating to s3.py
