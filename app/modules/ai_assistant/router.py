"""
Data agent router (the data portal's Agent tab).

Run leader and up (DATA_AGENT_ROLES):
- POST /ai/chat      one turn: the reply, cards to open, suggestions
- GET  /ai/starter   opening cards for the user's hub city
"""
from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.deps import DbSession, require_role
from app.models.user import User
from app.modules.ai_assistant import agent
from app.modules.ai_assistant.schemas import ChatReply, ChatRequest, StarterOut
from app.modules.rbac.permissions import DATA_AGENT_ROLES

router = APIRouter(prefix="/ai", tags=["ai_assistant"])

AgentUser = Annotated[User, Depends(require_role(*DATA_AGENT_ROLES))]


@router.post("/chat", response_model=ChatReply)
async def chat(data: ChatRequest, db: DbSession, user: AgentUser):
    return await agent.chat(db, user, data)


@router.get("/starter", response_model=StarterOut)
async def starter(db: DbSession, user: AgentUser):
    return await agent.starter(db, user)
