import hashlib
from typing import Any
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.db.models import CartItem, Dish, Restaurant, User, utcnow
from app.services.catalog import compute_travel_minutes
from app.services.guardrails import (GuardrailViolation, requires_high_value_reconfirmation, validate_dish_for_user)


def compute_cart_fingerprint(restaurant_id: str, items: list[CartItem]) -> str:
    """
        Deterministic SHA-256 hash of cart contents to detect post-preview tampering.
    """
    parts = sorted(f"{item.dish_id}:{item.quantity}" for item in items)
    raw = f"{restaurant_id}|" + ",".join(parts)

    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def _load_user_cart_items(db: AsyncSession, user_id: str) -> list[CartItem]:
    """
        Load all cart items for a user with their related dish and restaurant data, ordered by item ID.
    """
    stmt = (select(CartItem).options(selectinload(CartItem.dish), selectinload(CartItem.restaurant)).where(CartItem.user_id == user_id).order_by(CartItem.id.asc()))

    return list((await db.scalars(stmt)).all())


async def view_cart(db: AsyncSession, user: User) -> dict[str, Any]:
    """
        Return a summary of the user's current cart, including serialized items, total cost, ETA, budget/reconfirmation flags, and a cart fingerprint.
    """
    items = await _load_user_cart_items(db, user.id)

    if not items:
        return {
            "restaurant_id": None,
            "restaurant_name": None,
            "is_open": None,
            "items": [],
            "item_count": 0,
            "total_amount": 0,
            "eta_minutes": 0,
            "user_budget": user.default_budget,
            "exceeds_user_budget": False,
            "requires_high_value_reconfirmation": False,
            "cart_fingerprint": None,
        }

    restaurant = items[0].restaurant
    travel_min = compute_travel_minutes(user.lat, user.lng, restaurant.lat, restaurant.lng)
    max_prep = max(item.dish.prep_minutes for item in items)
    eta_minutes = max_prep + travel_min

    serialized_items = []
    total_amount = 0
    total_qty = 0

    for item in items:
        line_total = item.dish.price * item.quantity
        total_amount += line_total
        total_qty += item.quantity
        serialized_items.append({
                "dish_id": item.dish_id,
                "name": item.dish.name,
                "veg_type": item.dish.veg_type,
                "jain_friendly": item.dish.jain_friendly,
                "spice_level": item.dish.spice_level,
                "allergens": item.dish.allergens or [],
                "unit_price": item.dish.price,
                "quantity": item.quantity,
                "line_total": line_total,
        })

    return {
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "is_open": restaurant.is_open,
        "items": serialized_items,
        "item_count": total_qty,
        "total_amount": total_amount,
        "eta_minutes": eta_minutes,
        "user_budget": user.default_budget,
        "exceeds_user_budget": total_amount > user.default_budget,
        "requires_high_value_reconfirmation": requires_high_value_reconfirmation(total_amount),
        "cart_fingerprint": compute_cart_fingerprint(restaurant.id, items),
    }


async def clear_cart(db: AsyncSession, user: User) -> dict[str, Any]:
    """
        Delete all items from the user's cart and return the updated empty cart summary.
    """
    await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    await db.commit()

    return await view_cart(db, user)


async def add_to_cart(db: AsyncSession, 
                      user: User, dish_id: str, quantity: int = 1, *, 
                      replace_quantity: bool = False, clear_cart_first: bool = False) -> dict[str, Any]:
    
    """
        Add, update, or remove a dish in the user's cart while enforcing quantity limits, safety checks, and single-restaurant rules, then return the updated cart.
    """
    normalized_dish_id = dish_id.strip().upper()
    stmt = (select(Dish).options(selectinload(Dish.restaurant)).where(Dish.id == normalized_dish_id))
    dish = await db.scalar(stmt)

    if not dish:
        raise GuardrailViolation(code = "DISH_NOT_FOUND", message = f"Dish '{dish_id}' does not exist.",details = {"dish_id": dish_id})

    restaurant: Restaurant = dish.restaurant

    # Allow removing an existing item cleanly via replace_quantity=True & quantity=0
    if replace_quantity and quantity == 0:
        await db.execute(delete(CartItem).where(CartItem.user_id == user.id, CartItem.dish_id == dish.id))
        await db.commit()

        return await view_cart(db, user)

    if quantity < 1 and not replace_quantity:
        raise GuardrailViolation(code = "INVALID_QUANTITY", message = "Quantity must be at least 1 (or pass replace_quantity=True with quantity=0 to remove).")
    
    if quantity > 50:
        raise GuardrailViolation(code = "QUANTITY_LIMIT_EXCEEDED", message = "Maximum 50 units of a single dish per order.")

    # Hard safety gate: blocks closed restaurants, diet conflicts, and allergens in code
    validate_dish_for_user(user, restaurant, dish)

    existing_items = await _load_user_cart_items(db, user.id)

    if clear_cart_first and existing_items:
        await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
        await db.flush()
        existing_items = []

    # Enforce single-restaurant cart integrity
    if existing_items and existing_items[0].restaurant_id != restaurant.id:
        current_rest = existing_items[0].restaurant
        raise GuardrailViolation(code = "DIFFERENT_RESTAURANT", message = (
                f"Your cart currently has items from {current_rest.name} ({current_rest.id}). "
                f"Pass clear_cart_first=True to switch to {restaurant.name} ({restaurant.id})."
            ), details = {
                "current_restaurant_id": current_rest.id,
                "requested_restaurant_id": restaurant.id,
            })

    existing_line = next((i for i in existing_items if i.dish_id == dish.id), None)

    if existing_line:
        existing_line.quantity = quantity if replace_quantity else (existing_line.quantity + quantity)
        existing_line.updated_at = utcnow()
    else:
        db.add(CartItem(user_id = user.id, restaurant_id = restaurant.id, dish_id = dish.id, quantity = quantity))

    await db.commit()
    return await view_cart(db, user)
