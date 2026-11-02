"""Request and response contracts for the data agent."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_HISTORY = 20


class ChatMessage(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=2000)
    #: Earlier turns, oldest first. The server keeps no conversation state yet.
    history: list[ChatMessage] = Field(default_factory=list, max_length=MAX_HISTORY)


class CardKind(StrEnum):
    RUN = "run"
    SESSION = "session"
    COMPARE_RUNS = "compare_runs"
    COMPARE_SESSIONS = "compare_sessions"


class ChatCard(BaseModel):
    """Something the portal can open. Every id has been checked to exist."""

    kind: CardKind
    ids: list[int]
    label: str


class ChatReply(BaseModel):
    message: str
    cards: list[ChatCard] = Field(default_factory=list)
    #: Next things the user might ask, or the options to a clarifying question.
    suggestions: list[str] = Field(default_factory=list)
    #: What the agent looked at, in order ("Looked up Ikeja"), for the UI.
    steps: list[str] = Field(default_factory=list)


class StarterCard(BaseModel):
    title: str
    #: Sent as the user's message when the card is picked.
    prompt: str


class StarterOut(BaseModel):
    city: str | None
    cards: list[StarterCard]
