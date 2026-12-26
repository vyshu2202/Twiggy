from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Diet = Literal["veg", "nonveg", "jain", "eggetarian"]


class AddItem(BaseModel):
    dish_id: str
    quantity: int = Field(ge=1, le=100)


class UpdateItem(BaseModel):
    quantity: int = Field(ge=1, le=100)


class PreviewRequest(BaseModel):
    address_id: int = Field(gt=0)


class PlaceRequest(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=64)
    confirmed: bool
    high_value_confirmed: bool = False


class DishOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    price: Decimal
    prep_minutes: int
    rating: Decimal
    available: bool


class RestaurantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: Decimal
    lng: Decimal
    rating: Decimal
    open_hours: str
    is_open: bool
    price_band: int
    eta_minutes: int | None = None


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class CartOut(BaseModel):
    id: int
    restaurant_id: str | None
    version: int
    items: list[CartLine]
    subtotal: Decimal
    delivery_fee: Decimal | None = None
    total: Decimal | None = None
    eta_minutes: int | None = None


class PreviewOut(BaseModel):
    confirmation_id: str
    expires_at: str
    requires_high_value_confirmation: bool
    cart: CartOut
    delivery_address: str


class OrderOut(BaseModel):
    id: int
    status: str
    subtotal: Decimal
    delivery_fee: Decimal
    total: Decimal
    eta_minutes: int
    delivery_address: str
    created_at: str
    items: list[CartLine]
