from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
)


class CartItemAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(min_length=1, max_length=16)
    quantity: Annotated[StrictInt, Field(ge=1, le=99)] = 1

    @field_validator("dish_id")
    @classmethod
    def normalize_dish_id(cls, value: str) -> str:
        normalized = value.strip()

        if not normalized:
            raise ValueError("Dish ID cannot be empty.")

        return normalized


class CartQuantityUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: Annotated[StrictInt, Field(ge=1, le=99)]


class OrderPlacementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: UUID
    high_value_acknowledged: StrictBool = False