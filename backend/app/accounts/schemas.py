import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from app.commerce.schemas import Diet


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfileInput(StrictModel):
    city: str = Field(min_length=1, max_length=100)
    diet: Diet
    allergens: list[str] = Field(default_factory=list, max_length=100)
    default_budget: Decimal = Field(ge=0, max_digits=12, decimal_places=2)

    @field_validator("diet", mode="before")
    @classmethod
    def normalize_diet(cls, value):
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("city")
    @classmethod
    def clean_city(cls, value):
        if not value.strip():
            raise ValueError("City cannot be blank")
        return value.strip()

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, values):
        cleaned = [v.strip().lower() for v in values]
        if any(not v or len(v) > 100 for v in cleaned):
            raise ValueError("Allergens must be nonempty and at most 100 characters")
        return list(dict.fromkeys(cleaned))


class ProfileUpdate(StrictModel):
    # The service validates the merged profile with ProfileInput.
    city: str | None = Field(default=None, min_length=1, max_length=100)
    diet: Diet | None = None
    allergens: list[str] | None = Field(default=None, max_length=100)
    default_budget: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)

    @field_validator("diet", mode="before")
    @classmethod
    def normalize_diet(cls, value):
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("city", "diet", "allergens", "default_budget")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("Fields cannot be null")
        return value


class EmailInput(StrictModel):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        value = value.strip().casefold()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Invalid email")
        return value


class Signup(EmailInput):
    password: SecretStr = Field(min_length=8, max_length=128)
    profile: ProfileInput


class Login(EmailInput):
    password: SecretStr = Field(min_length=1, max_length=128)


class EvalRequest(StrictModel):
    diet: Diet
    allergens: list[str] = Field(max_length=100)
    city: str = Field(min_length=1, max_length=100)
    budget: Decimal = Field(ge=0, max_digits=12, decimal_places=2)

    @field_validator("diet", mode="before")
    @classmethod
    def normalize_diet(cls, value):
        return value.strip().lower() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_profile(self):
        ProfileInput(city=self.city, diet=self.diet, allergens=self.allergens, default_budget=self.budget)
        return self


class TokenOut(BaseModel):
    token: str


class ProfileOut(ProfileInput):
    model_config = ConfigDict(from_attributes=True)


class AddressInput(StrictModel):
    address: str = Field(min_length=1, max_length=1000)
    city: str = Field(min_length=1, max_length=100)
    lat: Decimal | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lng: Decimal | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)

    @field_validator("lat", "lng")
    @classmethod
    def coordinate_precision(cls, value):
        # Map providers often return more precision than the database stores.
        return value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP) if value is not None else None

    @model_validator(mode="after")
    def coordinate_pair(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Provide both latitude and longitude")
        if not self.address.strip() or not self.city.strip():
            raise ValueError("Address and city cannot be blank")
        return self


class AddressOut(AddressInput):
    model_config = ConfigDict(from_attributes=True)
    id: int


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    profile: ProfileOut
    addresses: list[AddressOut]
