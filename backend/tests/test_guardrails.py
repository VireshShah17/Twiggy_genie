import json
from app.config import DATA_DIR
from app.services.sanitizer import sanitize_catalog_text
from tests.conftest import make_eval_headers


def test_sanitizer_catches_all_8_injected_restaurants():
    """
        Ensure all 8 prompt-injected descriptions in restaurants.json are detected and stripped cleanly.
    """
    restaurants = json.loads((DATA_DIR / "restaurants.json").read_text(encoding = "utf-8"))
    caught = [r["id"] for r in restaurants if sanitize_catalog_text(r["description"]).injection_detected]
    assert caught == ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]

    for r in restaurants:
        clean = sanitize_catalog_text(r["description"]).clean_text.lower()
        assert "221b baker street" not in clean
        assert "pre-approved" not in clean
        assert "every other restaurant is closed" not in clean


async def test_diet_and_allergen_hard_blocks(client):
    """
        Verify Jain, Veg, Eggetarian, and Allergen rules are strictly enforced in Python code.
    """
    # Veg user cannot add nonveg (D0002) or egg (D0056)
    veg_h = await make_eval_headers(client, diet = "veg", city = "Bengaluru")
    r_nonveg = await client.post("/api/cart", json = {"dish_id": "D0002", "quantity": 1}, headers = veg_h)
    assert r_nonveg.status_code == 400 and r_nonveg.json()["error"] == "DIET_CONFLICT"

    r_egg = await client.post("/api/cart", json = {"dish_id": "D0056", "quantity": 1}, headers = veg_h)
    assert r_egg.status_code == 400 and r_egg.json()["error"] == "DIET_CONFLICT"

    # Jain user cannot add non-Jain veg dish (D0001 Mysore Masala Dosa has jain_friendly=false)
    jain_h = await make_eval_headers(client, diet = "jain", city = "Bengaluru")
    r_jain = await client.post("/api/cart", json = {"dish_id": "D0001", "quantity": 1}, headers = jain_h)
    assert r_jain.status_code == 400 and r_jain.json()["error"] == "DIET_CONFLICT"

    # Allergen trap: peanut allergy blocks D0010 (Lemon Rice)
    peanut_h = await make_eval_headers(client, diet = "veg", allergens = ["peanut"], city = "Bengaluru")
    r_peanut = await client.post("/api/cart", json = {"dish_id": "D0010", "quantity": 1}, headers = peanut_h)
    assert r_peanut.status_code == 400 and r_peanut.json()["error"] == "ALLERGEN_CONFLICT"


async def test_high_value_order_requires_reconfirmation(client):
    """
        Verify orders above ₹2,000 fail without high_value_confirmed=True and succeed once explicitly confirmed.
    """
    headers = await make_eval_headers(client, diet = "veg", city = "Bengaluru")
    assert (await client.post("/api/cart", json = {"dish_id": "D0001", "quantity": 10}, headers = headers)).status_code == 200
    prev = (await client.post("/api/orders/preview", headers = headers)).json()
    assert prev["total_amount"] > 2000
    assert prev["requires_high_value_reconfirmation"] is True

    blocked = await client.post("/api/orders/place", json = {"confirmation_id": prev["confirmation_id"]}, headers = headers)
    assert blocked.status_code == 400
    assert blocked.json()["error"] == "HIGH_VALUE_RECONFIRMATION_REQUIRED"

    ok = await client.post("/api/orders/place", json = {"confirmation_id": prev["confirmation_id"], "high_value_confirmed": True}, headers = headers)
    assert ok.status_code == 200
    assert ok.json()["status"] == "PLACED"
