"""Request and response contracts for the data agent."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_HISTORY = 20
MAX_LIST_ITEMS = 30


class ListItemKind(StrEnum):
    RUN = "run"
    SESSION = "session"


class ChatListItem(BaseModel):
    """One row of a numbered list in a reply. Its number is its position + 1."""

    kind: ListItemKind
    id: int
    #: "16 Nov 2025 · November Lagos City Marathon Route Run 2025"
    label: str = Field(min_length=1, max_length=200)
    #: "106.5 µg/m³ (approximate) · 1 participant"
    detail: str | None = Field(default=None, max_length=200)


class ChatMessage(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)
    #: The numbered list an assistant turn showed, sent back so the model can
    #: tell what "compare 1 to 4" means.
    items: list[ChatListItem] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)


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
    #: A numbered list (runs or sessions), every id checked to exist.
    items: list[ChatListItem] = Field(default_factory=list)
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
