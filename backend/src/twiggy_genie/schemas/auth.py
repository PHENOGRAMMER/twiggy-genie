
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

VALID_ALLERGENS = {
    "dairy",
    "egg",
    "gluten",
    "peanut",
    "shellfish",
    "soy",
    "tree_nut",
}

CITY_NAMES = {
    "bengaluru": "Bengaluru",
    "mumbai": "Mumbai",
    "delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai",
    "pune": "Pune",
}


class AddressInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(default="Home", min_length=1, max_length=32)
    address_line: str = Field(min_length=5, max_length=1000)
    city: str
    state: str = Field(min_length=2, max_length=64)
    postal_code: str = Field(min_length=4, max_length=12)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str) -> str:
        city = CITY_NAMES.get(value.strip().casefold())

        if city is None:
            raise ValueError("Unsupported city.")

        return city


class ProfileFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: Diet

    allergens: list[str] = Field(default_factory=list)

    city: str

    # All API budgets are expressed in rupees.
    budget: int = Field(gt=0, le=100000)

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, values: list[str]) -> list[str]:
        normalized = {value.strip().lower() for value in values}

        if "" in normalized:
            raise ValueError("Allergen cannot be empty.")

        invalid = normalized - VALID_ALLERGENS

        if invalid:
            raise ValueError(
                f"Unsupported allergens: {sorted(invalid)}"
            )

        return sorted(normalized)

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str) -> str:
        city = CITY_NAMES.get(value.strip().casefold())

        if city is None:
            raise ValueError("Unsupported city.")

        return city


class SignupRequest(ProfileFields):
    email: str
    password: str = Field(min_length=12, max_length=128)
    address: AddressInput | None = None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()

        if len(email) > 320 or not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            email,
        ):
            raise ValueError("Enter a valid email address.")

        return email


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()

        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ValueError("Enter a valid email address.")

        return email


class EvaluationTokenRequest(ProfileFields):
    """Exact profile contract required by the challenge."""

    pass


class EvaluationTokenResponse(BaseModel):
    token: str


class UserSummary(BaseModel):
    id: str
    email: str | None
    is_evaluation_user: bool
    diet: Diet
    allergens: list[str]
    city: str
    budget: int


class AuthResponse(BaseModel):
    token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: str
    user: UserSummary


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: Diet | None = None
    allergens: list[str] | None = None
    city: str | None = None
    budget: int | None = Field(default=None, gt=0, le=100000)

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(
        cls,
        values: list[str] | None,
    ) -> list[str] | None:

        if values is None:
            return None

        normalized = {value.strip().lower() for value in values}

        if "" in normalized:
            raise ValueError("Allergen cannot be empty.")

        invalid = normalized - VALID_ALLERGENS

        if invalid:
            raise ValueError(
                f"Unsupported allergens: {sorted(invalid)}"
            )

        return sorted(normalized)

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str | None) -> str | None:
        if value is None:
            return None

        city = CITY_NAMES.get(value.strip().casefold())

        if city is None:
            raise ValueError("Unsupported city.")

        return city
