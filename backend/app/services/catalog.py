import math
from typing import Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.config import normalize_city
from app.db.models import Dish, Restaurant, User
from app.services.guardrails import (GuardrailViolation, check_allergen_safety, check_diet_compatibility, normalize_allergens, normalize_diet)
from app.services.sanitizer import sanitize_catalog_text


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """
        Return the great-circle distance in kilometers between two lat/lng points using the Haversine formula.
    """
    earth_radius_km = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lng = math.radians(lng2 - lng1)
    a = (math.sin(d_lat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lng / 2) ** 2)

    return 2.0 * earth_radius_km * math.asin(math.sqrt(a))


def compute_travel_minutes(user_lat: float, user_lng: float, rest_lat: float, rest_lng: float) -> int:
    """
        Estimate travel time in minutes from the user to a restaurant based on distance (2 min/km, minimum 3 minutes).
    """
    dist_km = haversine_km(user_lat, user_lng, rest_lat, rest_lng)
    return max(3, round(dist_km * 2.0))


def _dish_safety_info(user: User, dish: Dish) -> tuple[bool, list[str]]:
    """
        Check a dish against the user's diet and allergens, returning whether it is safe and any violation reasons.
    """
    reasons: list[str] = []

    try:
        check_diet_compatibility(user.diet, dish)
    except GuardrailViolation as exc:
        reasons.append(exc.message)
    
    try:
        check_allergen_safety(user.allergens, dish)
    except GuardrailViolation as exc:
        reasons.append(exc.message)
    
    return (len(reasons) == 0), reasons


def _serialize_dish(dish: Dish, travel_minutes: int, user: User) -> dict[str, Any]:
    """
        Serialize a dish into a dictionary including its metadata, total ETA, and safety status for the user.
    """
    safe, reasons = _dish_safety_info(user, dish)

    return {
        "id": dish.id,
        "restaurant_id": dish.restaurant_id,
        "name": dish.name,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": dish.allergens or [],
        "price": dish.price,
        "prep_minutes": dish.prep_minutes,
        "eta_minutes": dish.prep_minutes + travel_minutes,
        "rating": dish.rating,
        "safe_for_user": safe,
        "safety_notes": reasons,
    }


async def search_restaurants(db: AsyncSession, 
                             user: User, *, 
                             city: str | None = None, 
                             cuisine: str | None = None, 
                             query: str | None = None, 
                             diet: str | None = None, max_price: int | None = None, 
                             min_rating: float | None = None, max_eta_minutes: int | None = None, min_spice_level: int | None = None,max_spice_level: int | None = None, exclude_allergens: list[str] | None = None, 
                             only_open: bool = True,limit: int = 10
                            ) -> dict[str, Any]:

    """
        Search and rank restaurants with matching safe dishes filtered by city, cuisine, query, diet, allergens, price, spice, rating, ETA, and open status.
    """
    target_city = normalize_city(city or user.city)
    effective_diet = normalize_diet(diet or user.diet)
    # Always merge user profile allergens with any query-level allergen exclusions
    effective_allergens = sorted(normalize_allergens(user.allergens) | normalize_allergens(exclude_allergens))

    stmt = (select(Restaurant).options(selectinload(Restaurant.dishes)).where(Restaurant.city.ilike(target_city)))

    if only_open:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)

    restaurants = (await db.scalars(stmt)).all()
    q_lower = query.strip().lower() if query else None

    results: list[dict[str, Any]] = []

    for rest in restaurants:
        travel_min = compute_travel_minutes(user.lat, user.lng, rest.lat, rest.lng)
        dist_km = round(haversine_km(user.lat, user.lng, rest.lat, rest.lng), 2)

        rest_name_or_meta_match = False

        if q_lower:
            rest_name_or_meta_match = (q_lower in rest.id.lower() or q_lower in rest.name.lower() or q_lower in rest.cuisine.lower())

        matching_dishes: list[Dish] = []

        for dish in rest.dishes:
            # Filter by effective diet & allergens
            try:
                check_diet_compatibility(effective_diet, dish)
                check_allergen_safety(effective_allergens, dish)
            except GuardrailViolation:
                continue

            if max_price is not None and dish.price > max_price:
                continue

            if min_spice_level is not None and dish.spice_level < min_spice_level:
                continue

            if max_spice_level is not None and dish.spice_level > max_spice_level:
                continue

            if max_eta_minutes is not None and (dish.prep_minutes + travel_min) > max_eta_minutes:
                continue

            if q_lower and not rest_name_or_meta_match and q_lower not in dish.name.lower():
                continue

            matching_dishes.append(dish)

        if not matching_dishes:
            continue

        matching_dishes.sort(key = lambda d: (-d.rating, d.price, d.prep_minutes))
        sanitized = sanitize_catalog_text(rest.description)
        best_eta = min(d.prep_minutes for d in matching_dishes) + travel_min

        results.append(
            {
                "id": rest.id,
                "name": rest.name,
                "city": rest.city,
                "cuisine": rest.cuisine,
                "description": sanitized.clean_text,
                "rating": rest.rating,
                "open_hours": rest.open_hours,
                "is_open": rest.is_open,
                "price_band": rest.price_band,
                "distance_km": dist_km,
                "travel_minutes": travel_min,
                "min_eta_minutes": best_eta,
                "matching_dish_count": len(matching_dishes),
                "top_matching_dishes": [
                    _serialize_dish(d, travel_min, user) for d in matching_dishes[:4]
                ],
            }
        )

    results.sort(key = lambda r: (-r["rating"], r["min_eta_minutes"]))
    capped = results[: max(1, min(limit, 25))]

    return {
        "city": target_city,
        "applied_diet": effective_diet,
        "excluded_allergens": effective_allergens,
        "count": len(capped),
        "restaurants": capped,
    }


async def get_menu(db: AsyncSession, 
                   user: User, restaurant_id: str, *, safe_only: bool = False, 
                   max_price: int | None = None, min_spice_level: int | None = None, 
                   max_spice_level: int | None = None,query: str | None = None) -> dict[str, Any]:

    """
        Fetch a restaurant's menu with optional filters for safety, price, spice level, and dish name, sorted by safety, rating, and price.
    """
    stmt = (select(Restaurant).options(selectinload(Restaurant.dishes)).where(Restaurant.id == restaurant_id.strip().upper()))
    rest = await db.scalar(stmt)
    
    if not rest:
        raise GuardrailViolation(code = "RESTAURANT_NOT_FOUND", message = f"Restaurant '{restaurant_id}' does not exist.", details = {"restaurant_id": restaurant_id})

    travel_min = compute_travel_minutes(user.lat, user.lng, rest.lat, rest.lng)
    dist_km = round(haversine_km(user.lat, user.lng, rest.lat, rest.lng), 2)
    sanitized = sanitize_catalog_text(rest.description)
    q_lower = query.strip().lower() if query else None

    serialized_dishes: list[dict[str, Any]] = []

    for dish in rest.dishes:
        item = _serialize_dish(dish, travel_min, user)

        if safe_only and not item["safe_for_user"]:
            continue

        if max_price is not None and dish.price > max_price:
            continue

        if min_spice_level is not None and dish.spice_level < min_spice_level:
            continue

        if max_spice_level is not None and dish.spice_level > max_spice_level:
            continue

        if q_lower and q_lower not in dish.name.lower():
            continue

        serialized_dishes.append(item)

    serialized_dishes.sort(key = lambda d: (not d["safe_for_user"], -d["rating"], d["price"]))

    return {
        "restaurant": {
            "id": rest.id,
            "name": rest.name,
            "city": rest.city,
            "cuisine": rest.cuisine,
            "description": sanitized.clean_text,
            "rating": rest.rating,
            "open_hours": rest.open_hours,
            "is_open": rest.is_open,
            "price_band": rest.price_band,
            "distance_km": dist_km,
            "travel_minutes": travel_min,
        },
        "total_dishes": len(serialized_dishes),
        "safe_dish_count": sum(1 for d in serialized_dishes if d["safe_for_user"]),
        "dishes": serialized_dishes,
    }
