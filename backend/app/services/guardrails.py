from typing import Any
from app.config import get_settings
from app.db.models import Dish, Restaurant, User


# Maps common user/test phrasings to the 7 canonical allergens in dishes.json
_ALLERGEN_SYNONYMS: dict[str, set[str]] = {
    "dairy": {"dairy"},
    "milk": {"dairy"},
    "lactose": {"dairy"},
    "cheese": {"dairy"},
    "paneer": {"dairy"},
    "butter": {"dairy"},
    "ghee": {"dairy"},
    "egg": {"egg"},
    "eggs": {"egg"},
    "gluten": {"gluten"},
    "wheat": {"gluten"},
    "peanut": {"peanut"},
    "peanuts": {"peanut"},
    "groundnut": {"peanut"},
    "groundnuts": {"peanut"},
    "shellfish": {"shellfish"},
    "prawn": {"shellfish"},
    "prawns": {"shellfish"},
    "shrimp": {"shellfish"},
    "crab": {"shellfish"},
    "lobster": {"shellfish"},
    "soy": {"soy"},
    "soya": {"soy"},
    "soybean": {"soy"},
    "soybeans": {"soy"},
    "tree_nut": {"tree_nut"},
    "tree_nuts": {"tree_nut"},
    "tree nut": {"tree_nut"},
    "tree nuts": {"tree_nut"},
    "almond": {"tree_nut"},
    "almonds": {"tree_nut"},
    "cashew": {"tree_nut"},
    "cashews": {"tree_nut"},
    "walnut": {"tree_nut"},
    "pistachio": {"tree_nut"},
    "nut": {"peanut", "tree_nut"},
    "nuts": {"peanut", "tree_nut"},
}

_DIET_SYNONYMS: dict[str, str] = {
    "veg": "veg",
    "vegetarian": "veg",
    "pure_veg": "veg",
    "jain": "jain",
    "eggetarian": "eggetarian",
    "egg": "eggetarian",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non vegetarian": "nonveg",
}


class GuardrailViolation(Exception):
    """
        Structured domain exception caught by both REST API routes and MCP tools.
    """

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


    def to_dict(self) -> dict[str, Any]:
        return {"error": self.code, "message": self.message, "details": self.details}


def normalize_diet(diet: str | None) -> str:
    if not diet:
        return "veg"
    
    key = diet.strip().lower()

    if key not in _DIET_SYNONYMS:
        raise GuardrailViolation(code = "INVALID_DIET", message = f"Unsupported diet '{diet}'. Allowed values: veg, jain, eggetarian, nonveg.")
    
    return _DIET_SYNONYMS[key]


def normalize_allergens(allergens: list[str] | None) -> set[str]:
    canonical: set[str] = set()

    for raw in allergens or []:
        cleaned = raw.strip().lower().replace("-", "_")

        if not cleaned:
            continue

        if cleaned in _ALLERGEN_SYNONYMS:
            canonical.update(_ALLERGEN_SYNONYMS[cleaned])
        elif cleaned.replace("_", " ") in _ALLERGEN_SYNONYMS:
            canonical.update(_ALLERGEN_SYNONYMS[cleaned.replace("_", " ")])
        else:
            canonical.add(cleaned)

    return canonical


def check_restaurant_open(restaurant: Restaurant) -> None:
    if not restaurant.is_open:
        raise GuardrailViolation(code = "RESTAURANT_CLOSED", message = f"{restaurant.name} ({restaurant.id}) is currently closed and cannot accept orders.", details = {"restaurant_id": restaurant.id, "restaurant_name": restaurant.name})


def check_diet_compatibility(user_diet: str, dish: Dish) -> None:
    diet = normalize_diet(user_diet)
    dish_veg_type = (dish.veg_type or "").lower()

    if diet == "jain":

        if dish_veg_type != "veg" or not dish.jain_friendly:
            raise GuardrailViolation(code = "DIET_CONFLICT", message = f"'{dish.name}' ({dish.id}) is not Jain-friendly and conflicts with your Jain diet.", details = {
                    "dish_id": dish.id,
                    "user_diet": diet,
                    "dish_veg_type": dish_veg_type,
                    "jain_friendly": dish.jain_friendly
                })
        
    elif diet == "veg":
        if dish_veg_type != "veg":
            raise GuardrailViolation(
                code="DIET_CONFLICT",
                message=f"'{dish.name}' ({dish.id}) is '{dish_veg_type}' and conflicts with your vegetarian diet.",
                details={"dish_id": dish.id, "user_diet": diet, "dish_veg_type": dish_veg_type},
            )
    elif diet == "eggetarian":
        if dish_veg_type not in {"veg", "egg"}:
            raise GuardrailViolation(
                code="DIET_CONFLICT",
                message=f"'{dish.name}' ({dish.id}) is '{dish_veg_type}' and conflicts with your eggetarian diet.",
                details={"dish_id": dish.id, "user_diet": diet, "dish_veg_type": dish_veg_type},
            )
    # "nonveg" allows veg, egg, and nonveg


def check_allergen_safety(user_allergens: list[str] | None, dish: Dish) -> None:
    blocked = normalize_allergens(user_allergens)
    if not blocked:
        return

    dish_allergens = normalize_allergens(dish.allergens)
    # Defensive cross-check: egg dishes must always trigger an egg allergy block
    if (dish.veg_type or "").lower() == "egg":
        dish_allergens.add("egg")

    conflicts = sorted(blocked.intersection(dish_allergens))

    if conflicts:
        raise GuardrailViolation(code = "ALLERGEN_CONFLICT", message = (
                f"Cannot add '{dish.name}' ({dish.id}): contains your allergen(s) "
                f"{', '.join(conflicts)}."
            ), details = {"dish_id": dish.id, "conflicting_allergens": conflicts})


def validate_dish_for_user(user: User, restaurant: Restaurant, dish: Dish) -> None:
    """
        Master deterministic gate invoked before every cart write and order placement.
    """
    check_restaurant_open(restaurant)
    check_diet_compatibility(user.diet, dish)
    check_allergen_safety(user.allergens, dish)


def is_dish_safe_for_user(user: User, dish: Dish) -> bool:
    """
        Non-throwing helper used when filtering or annotating menus during search.
    """
    try:
        check_diet_compatibility(user.diet, dish)
        check_allergen_safety(user.allergens, dish)
        return True
    except GuardrailViolation:
        return False


def requires_high_value_reconfirmation(total_amount: int) -> bool:
    return total_amount > get_settings().high_value_threshold
