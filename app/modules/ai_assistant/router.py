"""
AI assistant module router.

Endpoints (planned):
- POST /ai/chat              (streaming response)
- GET  /ai/conversations
- GET  /ai/conversations/{id}
"""
from fastapi import APIRouter

router = APIRouter(prefix="/ai", tags=["ai_assistant"])

# TODO: implement endpoints, delegating to agent.py
