"""
Runs module router — run_leader / run_tracker / runner scoped endpoints.

Endpoints (planned):
- GET/POST   /runs
- GET/PATCH  /runs/{run_id}
- POST       /runs/{run_id}/join         (runner)
- POST       /runs/{run_id}/track        (run_tracker — log distance/attendance)
"""
from fastapi import APIRouter

router = APIRouter(prefix="/runs", tags=["runs"])

# TODO: implement endpoints, gated with app.core.deps.require_role
