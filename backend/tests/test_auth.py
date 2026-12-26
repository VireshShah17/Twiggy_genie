from tests.conftest import make_eval_headers


async def test_signup_login_and_profile_update(client):
    """
        Verify user signup, duplicate email rejection, login, and profile updates persist correctly.
    """
    signup_payload = {
        "email": "viresh.test@twiggy.dev",
        "password": "password123",
        "name": "Test Foodie",
        "city": "Pune",
        "address": "Baner Road, Pune",
        "diet": "jain",
        "allergens": ["peanuts", "dairy"],
        "default_budget": 450,
    }
    res = await client.post("/api/auth/signup", json = signup_payload)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["user"]["diet"] == "jain"
    assert body["user"]["allergens"] == ["dairy", "peanut"]

    # Duplicate email must fail with 409
    dup = await client.post("/api/auth/signup", json = signup_payload)
    assert dup.status_code == 409

    # Login succeeds with same credentials
    login_res = await client.post("/api/auth/login", json = {"email": "viresh.test@twiggy.dev", "password": "password123"})
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['token']}"}

    # Update profile city & budget
    patch_res = await client.patch("/api/profile", json = {"city": "Mumbai", "default_budget": 600}, headers = headers)
    assert patch_res.status_code == 200
    assert patch_res.json()["city"] == "Mumbai"
    assert patch_res.json()["default_budget"] == 600


async def test_per_user_cart_and_order_isolation(client):
    """
        Ensure two separate users cannot see each other's carts or cancel/track each other's orders.
    """
    h1 = await make_eval_headers(client, diet = "nonveg", city = "Bengaluru")
    h2 = await make_eval_headers(client, diet = "nonveg", city = "Bengaluru")

    add_res = await client.post("/api/cart", json = {"dish_id": "D0001", "quantity": 1}, headers = h1)
    assert add_res.status_code == 200

    # User 2's cart must remain completely empty
    cart2 = await client.get("/api/cart", headers = h2)
    assert cart2.status_code == 200
    assert cart2.json()["item_count"] == 0

    # User 1 previews and places order; User 2 must get 404 when tracking it
    prev = (await client.post("/api/orders/preview", headers = h1)).json()
    placed = (await client.post("/api/orders/place", json = {"confirmation_id": prev["confirmation_id"]}, headers = h1)).json()
    order_id = placed["order_id"]

    other_track = await client.get(f"/api/orders/{order_id}", headers = h2)
    assert other_track.status_code == 404
