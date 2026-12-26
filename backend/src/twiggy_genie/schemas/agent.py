from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AgentChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID | None = None
    client_message_id: UUID
    message: str = Field(min_length=1, max_length=4000)

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        normalized = value.strip()

        if not normalized:
            raise ValueError("Message cannot be empty.")

        return normalized


class AgentChatResponse(BaseModel):
    conversation_id: UUID
    client_message_id: UUID
    turn_index: int
    reply: str
    status: str
    pending_confirmation: bool
