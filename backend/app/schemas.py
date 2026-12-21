from typing import Any
from pydantic import BaseModel, Field


class SignupRequest(BaseModel):
    email: str = Field(..., min_length = 3, max_length = 255)
    password: str = Field(..., min_length = 6, max_length = 128)
    name: str = Field(default = "Twiggy User", min_length = 1, max_length = 120)
    city: str = Field(default = "Bengaluru")
    address: str | None = None
    diet: str = Field(default = "veg")
    allergens: list[str] = Field(default_factory = list)
    default_budget: int = Field(default = 500, ge = 50, le = 50000)


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileUpdateRequest(BaseModel):
    name: str | None = Field(default = None, min_length = 1, max_length = 120)
    city: str | None = None
    address: str | None = None
    diet: str | None = None
    allergens: list[str] | None = None
    default_budget: int | None = Field(default = None, ge = 50, le = 50000)


class EvalTokenRequest(BaseModel):
    diet: str = Field(default = "veg")
    allergens: list[str] = Field(default_factory = list)
    city: str = Field(default = "Bengaluru")
    budget: int = Field(default = 500, ge = 50, le = 50000)
    address: str | None = None
    name: str | None = None


class UserProfileResponse(BaseModel):
    id: str
    email: str | None
    name: str
    city: str
    address: str
    lat: float
    lng: float
    diet: str
    allergens: list[str]
    default_budget: int


class AuthResponse(BaseModel):
    token: str
    user: UserProfileResponse


class EvalTokenResponse(BaseModel):
    token: str
    user_id: str
    profile: UserProfileResponse


class AddToCartRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default = 1, ge = 0, le = 50)
    replace_quantity: bool = False
    clear_cart_first: bool = False


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    high_value_confirmed: bool = False


class ErrorResponse(BaseModel):
    error: str
    message: str
    details: dict[str, Any] = Field(default_factory = dict)
