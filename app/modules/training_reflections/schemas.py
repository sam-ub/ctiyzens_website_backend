"""Request and response contracts for the Shared Reflections wheel."""

import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: The wheel's twelve statements, in order. The web page holds their wording.
STATEMENT_KEYS: tuple[str, ...] = tuple(f"s{i}" for i in range(12))
TEXT_MAX = 1500
#: A random id the browser makes once and keeps (letters, digits, dashes).
CLIENT_ID_PATTERN = r"^[A-Za-z0-9-]{16,64}$"


class ReflectionSave(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    client_id: str = Field(pattern=CLIENT_ID_PATTERN)
    scores: dict[str, int] = Field(default_factory=dict)
    stood_out: str | None = Field(default=None, max_length=TEXT_MAX)
    healthier: str | None = Field(default=None, max_length=TEXT_MAX)

    @field_validator("scores")
    @classmethod
    def _known_statements_scored_0_to_10(cls, scores: dict[str, int]) -> dict[str, int]:
        for key, value in scores.items():
            if key not in STATEMENT_KEYS:
                raise ValueError(f"Unknown statement {key!r}.")
            if not 0 <= value <= 10:
                raise ValueError("Scores go from 0 to 10.")
        return scores

    @field_validator("stood_out", "healthier")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        return value or None


class ReflectionMine(BaseModel):
    scores: dict[str, int]
    stood_out: str | None
    healthier: str | None


class ReflectionSummary(BaseModel):
    """What everyone sees: counts and scores, never the written answers."""

    count: int
    #: Statement key -> average score, for statements anyone has scored.
    averages: dict[str, float]
    #: Everyone else's scores (one dict per person), for the wheel's dots.
    others: list[dict[str, int]]
    mine: ReflectionMine | None


class ReflectionOut(BaseModel):
    """One person's full answer, for the UrbanBetter team."""

    id: int
    scores: dict[str, int]
    stood_out: str | None
    healthier: str | None
    created_at: datetime.datetime
    updated_at: datetime.datetime
