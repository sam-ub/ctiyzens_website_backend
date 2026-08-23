"""
Hubs module router — hub_supervisor / hub_coordinator scoped endpoints.

Endpoints (planned):
- GET/POST   /hubs
- GET/PATCH  /hubs/{hub_id}
- GET/POST   /hubs/{hub_id}/members
"""
from fastapi import APIRouter

router = APIRouter(prefix="/hubs", tags=["hubs"])

# TODO: implement endpoints, gated with app.core.deps.require_role
