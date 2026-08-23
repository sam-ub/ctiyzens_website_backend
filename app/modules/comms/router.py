"""
Comms module router — comms role scoped endpoints (announcements, notifications).

Endpoints (planned):
- GET/POST /comms/announcements
- POST     /comms/notify        (push/email to a hub, role, or run cohort)
"""
from fastapi import APIRouter

router = APIRouter(prefix="/comms", tags=["comms"])

# TODO: implement endpoints, gated with app.core.deps.require_role
