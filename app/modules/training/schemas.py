"""Request and response contracts for training progress."""

import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class QuizAttemptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=0)
    total: int = Field(gt=0)

    @model_validator(mode="after")
    def score_does_not_exceed_total(self) -> "QuizAttemptCreate":
        if self.score > self.total:
            raise ValueError("score cannot exceed total")
        return self


class QuizAttemptOut(BaseModel):
    score: int
    total: int
    passed: bool
    completed_at: datetime.datetime | None


class TrainingProgressOut(BaseModel):
    completed_item_ids: list[str]
    quiz_attempts: dict[str, QuizAttemptOut]
