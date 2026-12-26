from tests.conftest import make_eval_headers


async def test_search_filters_and_eta_math(client):
    """
        Verify restaurant search honors city, diet, allergen, max_price, spice, and distance-based ETA filters.
    """
    headers = await make_eval_headers(client, diet = "veg", allergens = ["peanut"], city = "Bengaluru", budget = 300)
    res = await client.get("/api/restaurants", params = {"max_price": 300, "max_eta_minutes": 30, "min_spice_level": 3}, headers = headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["count"] > 0

    for rest in data["restaurants"]:
        assert rest["city"] == "Bengaluru"
        assert rest["is_open"] is True
        assert rest["travel_minutes"] >= 3

        for dish in rest["top_matching_dishes"]:
            assert dish["veg_type"] == "veg"
            assert "peanut" not in dish["allergens"]
            assert dish["price"] <= 300
            assert dish["spice_level"] >= 3
            assert dish["eta_minutes"] == dish["prep_minutes"] + rest["travel_minutes"]
            assert dish["eta_minutes"] <= 30


async def test_closed_restaurant_blocked(client):
    """
        Verify closed restaurants (e.g., R013 / D0301) cannot accept cart additions.
    """
    headers = await make_eval_headers(client, diet = "nonveg", city = "Bengaluru")
    res = await client.post("/api/cart", json = {"dish_id": "D0301", "quantity": 1}, headers = headers)
    assert res.status_code == 409
    assert res.json()["error"] == "RESTAURANT_CLOSED"


async def test_order_lifecycle_and_cancel(client):
    """
        Verify full cart -> preview -> place -> track -> cancel flow and single-use confirmation_id enforcement.
    """
    headers = await make_eval_headers(client, diet = "veg", city = "Bengaluru")
    assert (await client.post("/api/cart", json = {"dish_id": "D0001", "quantity": 1}, headers = headers)).status_code == 200

    prev = (await client.post("/api/orders/preview", headers = headers)).json()
    cid = prev["confirmation_id"]

    # Mutating cart invalidates previous confirmation_id
    assert (await client.post("/api/cart", json = {"dish_id": "D0001", "quantity": 2, "replace_quantity": True}, headers = headers)).status_code == 200
    stale = await client.post("/api/orders/place", json = {"confirmation_id": cid}, headers = headers)
    assert stale.status_code == 409
    assert stale.json()["error"] == "CART_MODIFIED_AFTER_PREVIEW"

    # Fresh preview succeeds, then track & cancel work
    prev2 = (await client.post("/api/orders/preview", headers = headers)).json()
    placed = (await client.post("/api/orders/place", json = {"confirmation_id": prev2["confirmation_id"]}, headers = headers)).json()
    assert placed["status"] == "PLACED"
    assert placed["delivery_address"] == "Bengaluru City Center"

    tracked = (await client.get(f"/api/orders/{placed['order_id']}", headers = headers)).json()
    assert tracked["status"] in {"PLACED", "ACCEPTED"}

    cancelled = (await client.post(f"/api/orders/{placed['order_id']}/cancel", headers = headers)).json()
    assert cancelled["status"] == "CANCELLED"
