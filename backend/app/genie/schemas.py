from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: UUID | None = None
    message: str = Field(min_length=1, max_length=4000)


class ResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: UUID


class Activity(BaseModel):
    name: str
    result: dict[str, Any]
    is_error: bool = False


class ChatResponse(BaseModel):
    conversation_id: UUID
    message: str
    tool_activity: list[Activity]
    confirmation_stage: str | None = None
    usage: dict[str, int] | None = None
