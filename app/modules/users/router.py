"""
Users module router.

Endpoints (planned):
- GET  /users/me
- PATCH /users/me
- GET  /users              (admin — list/search users)
- PATCH /users/{user_id}/role   (admin — assign role, see app.modules.rbac)
"""
from fastapi import APIRouter

router = APIRouter(prefix="/users", tags=["users"])

# TODO: implement endpoints
