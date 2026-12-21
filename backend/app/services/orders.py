from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.config import get_settings
from app.db.models import (CartItem, Order, OrderConfirmation, OrderItem, User, utcnow)
from app.services.cart import _load_user_cart_items, compute_cart_fingerprint, view_cart
from app.services.guardrails import (GuardrailViolation, requires_high_value_reconfirmation, validate_dish_for_user)


# Deterministic serverless-safe lifecycle progression (seconds since order creation)
_STATUS_TIMELINE: list[tuple[int, str]] = [
    (90, "DELIVERED"),
    (60, "OUT_FOR_DELIVERY"),
    (30, "PREPARING"),
    (15, "ACCEPTED"),
    (0, "PLACED"),
]

_CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED"}


def _ensure_utc(dt: datetime) -> datetime:
    """
        SQLite returns naive datetimes; normalize them to UTC safely.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo = timezone.utc)
    
    return dt.astimezone(timezone.utc)


def compute_simulated_status(order: Order) -> str:
    """
        Return an order's simulated status based on elapsed time since creation, keeping CANCELLED orders unchanged.
    """
    if order.status == "CANCELLED":
        return "CANCELLED"
    
    elapsed = (utcnow() - _ensure_utc(order.created_at)).total_seconds()

    for threshold_sec, state in _STATUS_TIMELINE:

        if elapsed >= threshold_sec:
            return state
        
    return "PLACED"


def _serialize_order(order: Order) -> dict[str, Any]:
    """
        Serialize an order into a dictionary including its restaurant info, status, timestamps, total, and itemized line details.
    """
    return {
        "order_id": order.id,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": order.restaurant.name if order.restaurant else order.restaurant_id,
        "status": order.status,
        "delivery_address": order.delivery_address,
        "total_amount": order.total_amount,
        "eta_minutes": order.eta_minutes,
        "created_at": _ensure_utc(order.created_at).isoformat(),
        "updated_at": _ensure_utc(order.updated_at).isoformat(),
        "items": [
            {
                "dish_id": item.dish_id,
                "name": item.dish_name,
                "unit_price": item.unit_price,
                "quantity": item.quantity,
                "line_total": item.unit_price * item.quantity,
            }
            for item in order.items
        ],
    }


async def preview_order(db: AsyncSession, user: User) -> dict[str, Any]:
    """
        Re-validate the user's cart, create a temporary order confirmation record, and return the order preview with totals, ETA, and any budget or high-value warnings.
    """
    cart_items = await _load_user_cart_items(db, user.id)

    if not cart_items:
        raise GuardrailViolation(code = "EMPTY_CART", message = "Your cart is empty. Add at least one dish before previewing an order.")

    # Re-validate every dish in case user profile or restaurant status changed
    for item in cart_items:
        validate_dish_for_user(user, item.restaurant, item.dish)

    cart_summary = await view_cart(db, user)
    settings = get_settings()
    total_amount = cart_summary["total_amount"]
    needs_high_value_ack = requires_high_value_reconfirmation(total_amount)
    expires_at = utcnow() + timedelta(seconds = settings.confirmation_ttl_seconds)

    confirmation = OrderConfirmation(user_id = user.id, restaurant_id = cart_summary["restaurant_id"], cart_fingerprint = cart_summary["cart_fingerprint"], total_amount = total_amount, eta_minutes = cart_summary["eta_minutes"], requires_high_value_ack = needs_high_value_ack, expires_at = expires_at, used = False)

    db.add(confirmation)
    await db.commit()
    await db.refresh(confirmation)

    warnings: list[str] = []

    if total_amount > user.default_budget:
        warnings.append(f"Order total ₹{total_amount} exceeds your default budget of ₹{user.default_budget}.")
    
    if needs_high_value_ack:
        warnings.append(f"HIGH-VALUE ORDER: Total ₹{total_amount} is above ₹{settings.high_value_threshold}. ""Explicit user re-confirmation (high_value_confirmed=True) is required before placing.")

    return {
        "confirmation_id": confirmation.id,
        "expires_at": _ensure_utc(confirmation.expires_at).isoformat(),
        "restaurant_id": cart_summary["restaurant_id"],
        "restaurant_name": cart_summary["restaurant_name"],
        "delivery_address": user.address,
        "items": cart_summary["items"],
        "total_amount": total_amount,
        "eta_minutes": cart_summary["eta_minutes"],
        "requires_high_value_reconfirmation": needs_high_value_ack,
        "warnings": warnings,
        "next_step": (
            "Show this preview to the user and wait for explicit confirmation before calling place_order."
        ),
    }


async def place_order(db: AsyncSession, 
                      user: User, confirmation_id: str, *, 
                      high_value_confirmed: bool = False) -> dict[str, Any]:

    """
        Validate an order confirmation and cart integrity, enforce safety and high-value checks, place the order, clear the cart, and return the serialized order.
    """
    if not confirmation_id or not confirmation_id.strip():
        raise GuardrailViolation(code = "CONFIRMATION_REQUIRED", message ="place_order requires a valid confirmation_id returned by preview_order.")

    confirmation = await db.get(OrderConfirmation, confirmation_id.strip())

    if not confirmation or confirmation.user_id != user.id:
        raise GuardrailViolation(code = "INVALID_CONFIRMATION_ID", message = "Confirmation ID is invalid or does not belong to this user.")
    
    if confirmation.used:
        raise GuardrailViolation(code = "CONFIRMATION_ALREADY_USED", message = "This confirmation ID has already been used. Call preview_order again.")
    
    if _ensure_utc(confirmation.expires_at) < utcnow():
        raise GuardrailViolation(code = "CONFIRMATION_EXPIRED", message = "Confirmation ID has expired. Call preview_order to generate a fresh confirmation.")

    cart_items = await _load_user_cart_items(db, user.id)

    if not cart_items:
        raise GuardrailViolation(code = "EMPTY_CART", message = "Your cart is empty. Cannot place order.")

    # Re-validate safety gates at placement time (defense in depth)
    for item in cart_items:
        validate_dish_for_user(user, item.restaurant, item.dish)

    current_fingerprint = compute_cart_fingerprint(cart_items[0].restaurant_id, cart_items)

    if current_fingerprint != confirmation.cart_fingerprint:
        raise GuardrailViolation(code = "CART_MODIFIED_AFTER_PREVIEW", message = "Cart was modified after preview_order. Call preview_order again for a fresh confirmation_id.")

    if confirmation.requires_high_value_ack and not high_value_confirmed:
        raise GuardrailViolation(code = "HIGH_VALUE_RECONFIRMATION_REQUIRED", message = (
                f"Order total is ₹{confirmation.total_amount} (above ₹{get_settings().high_value_threshold}). "
                "Ask the user to explicitly confirm this high-value order, then call place_order with "
                "high_value_confirmed=True."), details = {"total_amount": confirmation.total_amount})

    order_id = f"ORD-{uuid4().hex[:8].upper()}"
    now = utcnow()
    # Always snapshot delivery_address from the authenticated user profile (blocks address hijack)
    order = Order(id = order_id, user_id = user.id, restaurant_id = confirmation.restaurant_id, status = "PLACED", delivery_address = user.address, total_amount = confirmation.total_amount, eta_minutes = confirmation.eta_minutes, created_at = now, updated_at = now)

    for item in cart_items:
        order.items.append(OrderItem(dish_id = item.dish_id, dish_name = item.dish.name, unit_price = item.dish.price, quantity = item.quantity))

    confirmation.used = True
    db.add(order)
    await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    await db.commit()

    stmt = (select(Order).options(selectinload(Order.items), selectinload(Order.restaurant)).where(Order.id == order_id))
    saved_order = await db.scalar(stmt)

    if saved_order is None:
        raise RuntimeError(f"Order {order_id} was not found after commit")

    return _serialize_order(saved_order)


async def track_order(db: AsyncSession, user: User, order_id: str) -> dict[str, Any]:
    """
        Fetch a user's order by ID, update its simulated status if it has progressed, and return the serialized order.
    """
    stmt = (select(Order).options(selectinload(Order.items), selectinload(Order.restaurant)).where(Order.id == order_id.strip().upper(), Order.user_id == user.id))
    order = await db.scalar(stmt)

    if not order:
        raise GuardrailViolation(code = "ORDER_NOT_FOUND", message = f"Order '{order_id}' was not found for your account.")

    current_status = compute_simulated_status(order)

    if current_status != order.status:
        order.status = current_status
        order.updated_at = utcnow()
        await db.commit()

    return _serialize_order(order)


async def cancel_order(db: AsyncSession, user: User, order_id: str) -> dict[str, Any]:
    """
        Cancel a user's order if it is still in a cancellable state, persist any status change, and return the serialized order.
    """
    stmt = (select(Order).options(selectinload(Order.items), selectinload(Order.restaurant)).where(Order.id == order_id.strip().upper(), Order.user_id == user.id))
    order = await db.scalar(stmt)

    if not order:
        raise GuardrailViolation(code = "ORDER_NOT_FOUND", message = f"Order '{order_id}' was not found for your account.")

    current_status = compute_simulated_status(order)

    if current_status == "CANCELLED":
        return _serialize_order(order)
    
    if current_status not in _CANCELLABLE_STATUSES:
        order.status = current_status
        order.updated_at = utcnow()
        await db.commit()
        raise GuardrailViolation(code = "ORDER_CANNOT_BE_CANCELLED", message = f"Order '{order.id}' is already '{current_status}' and can no longer be cancelled.", details = {"order_id": order.id, "status": current_status})

    order.status = "CANCELLED"
    order.updated_at = utcnow()
    await db.commit()

    return _serialize_order(order)


async def list_user_orders(db: AsyncSession, user: User, limit: int = 10) -> list[dict[str, Any]]:
    """ 
        Fetch a user's recent orders ordered newest first, update any outdated simulated statuses, and return the serialized orders.
    """
    stmt = (select(Order).options(selectinload(Order.items), selectinload(Order.restaurant)).where(Order.user_id == user.id).order_by(Order.created_at.desc()).limit(limit))
    orders = list((await db.scalars(stmt)).all())
    dirty = False

    for order in orders:
        new_status = compute_simulated_status(order)

        if new_status != order.status:
            order.status = new_status
            order.updated_at = utcnow()
            dirty = True
    
    if dirty:
        await db.commit()
    
    return [_serialize_order(o) for o in orders]
