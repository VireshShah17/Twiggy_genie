from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key = True, default = lambda: str(uuid4()))
    email: Mapped[str | None] = mapped_column(String(255), unique = True, nullable = True, index = True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable = True)
    name: Mapped[str] = mapped_column(String(120), default = "Twiggy User")
    city: Mapped[str] = mapped_column(String(64), default = "Bengaluru", index = True)
    address: Mapped[str] = mapped_column(Text, default = "Bengaluru City Center")
    lat: Mapped[float] = mapped_column(Float, default = 12.968014)
    lng: Mapped[float] = mapped_column(Float, default = 77.587095)
    # Allowed: veg | jain | eggetarian | nonveg
    diet: Mapped[str] = mapped_column(String(20), default = "veg")
    allergens: Mapped[list[str]] = mapped_column(JSON, default = list)
    default_budget: Mapped[int] = mapped_column(Integer, default = 500)
    is_eval_user: Mapped[bool] = mapped_column(Boolean, default = False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), default = utcnow)


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(10), primary_key = True)  # R001..R120
    name: Mapped[str] = mapped_column(String(160), index = True)
    city: Mapped[str] = mapped_column(String(64), index = True)
    cuisine: Mapped[str] = mapped_column(String(64), index = True)
    description: Mapped[str] = mapped_column(Text, default = "")
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    rating: Mapped[float] = mapped_column(Float)
    open_hours: Mapped[str] = mapped_column(String(32))
    is_open: Mapped[bool] = mapped_column(Boolean, default = True, index = True)
    price_band: Mapped[int] = mapped_column(Integer, default = 2)

    dishes: Mapped[list["Dish"]] = relationship(back_populates = "restaurant")


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(10), primary_key = True)  # D0001..D3000
    restaurant_id: Mapped[str] = mapped_column(String(10), ForeignKey("restaurants.id"), index = True)
    name: Mapped[str] = mapped_column(String(160), index = True)
    veg_type: Mapped[str] = mapped_column(String(16), index = True)  # veg | egg | nonveg
    jain_friendly: Mapped[bool] = mapped_column(Boolean, default = False, index = True)
    spice_level: Mapped[int] = mapped_column(Integer, default = 0)  # 0..5 in dataset
    allergens: Mapped[list[str]] = mapped_column(JSON, default = list)
    price: Mapped[int] = mapped_column(Integer, index = True)
    prep_minutes: Mapped[int] = mapped_column(Integer)
    rating: Mapped[float] = mapped_column(Float)

    restaurant: Mapped["Restaurant"] = relationship(back_populates = "dishes")


class CartItem(Base):
    __tablename__ = "cart_items"

    id: Mapped[int] = mapped_column(Integer, primary_key = True, autoincrement = True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index = True)
    restaurant_id: Mapped[str] = mapped_column(String(10), ForeignKey("restaurants.id"))
    dish_id: Mapped[str] = mapped_column(String(10), ForeignKey("dishes.id"))
    quantity: Mapped[int] = mapped_column(Integer, default = 1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), default = utcnow)

    dish: Mapped["Dish"] = relationship()
    restaurant: Mapped["Restaurant"] = relationship()


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"

    id: Mapped[str] = mapped_column(String(36), primary_key = True, default = lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index = True)
    restaurant_id: Mapped[str] = mapped_column(String(10), ForeignKey("restaurants.id"))
    cart_fingerprint: Mapped[str] = mapped_column(String(64))
    total_amount: Mapped[int] = mapped_column(Integer)
    eta_minutes: Mapped[int] = mapped_column(Integer)
    requires_high_value_ack: Mapped[bool] = mapped_column(Boolean, default = False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone = True))
    used: Mapped[bool] = mapped_column(Boolean, default = False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), default = utcnow)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(24), primary_key = True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index = True)
    restaurant_id: Mapped[str] = mapped_column(String(10), ForeignKey("restaurants.id"))
    status: Mapped[str] = mapped_column(String(32), default = "PLACED")
    delivery_address: Mapped[str] = mapped_column(Text)
    total_amount: Mapped[int] = mapped_column(Integer)
    eta_minutes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), default = utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), default = utcnow)

    items: Mapped[list["OrderItem"]] = relationship(back_populates = "order", cascade = "all, delete-orphan")
    restaurant: Mapped["Restaurant"] = relationship()


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key = True, autoincrement = True)
    order_id: Mapped[str] = mapped_column(String(24), ForeignKey("orders.id"), index = True)
    dish_id: Mapped[str] = mapped_column(String(10), ForeignKey("dishes.id"))
    dish_name: Mapped[str] = mapped_column(String(160))
    unit_price: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)

    order: Mapped["Order"] = relationship(back_populates = "items")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key = True, autoincrement = True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index = True)
    session_id: Mapped[str] = mapped_column(String(64), index = True)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict | None] = mapped_column(JSON, nullable = True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), default = utcnow)
