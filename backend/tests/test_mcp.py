import json
from tests.conftest import make_eval_headers


async def _rpc(client, headers: dict[str, str], method: str, params: dict | None = None, req_id: int = 1):
    """
        Send a JSON-RPC 2.0 request to the Streamable HTTP /mcp endpoint and return parsed JSON.
    """
    resp = await client.post(
        "/mcp",
        json = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}},
        headers = {**headers, "Accept": "application/json, text/event-stream"},
    )
    assert resp.status_code == 200, resp.text

    return resp.json()


async def test_mcp_requires_bearer_token(client):
    """
        Ensure unauthenticated requests to /mcp are rejected with HTTP 401.
    """
    resp = await client.post("/mcp", json = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert resp.status_code == 401


async def test_mcp_tools_contract_and_sanitized_menu(client):
    """
        Verify /mcp exposes all 8 required tools, sanitizes injected restaurant R007, and enforces confirmation_id.
    """
    headers = await make_eval_headers(client, diet = "veg", allergens = ["peanut"], city = "Bengaluru")
    tools_res = await _rpc(client, headers, "tools/list", req_id = 1)
    names = sorted(t["name"] for t in tools_res["result"]["tools"])
    assert names == [
        "add_to_cart",
        "cancel_order",
        "get_menu",
        "place_order",
        "preview_order",
        "search_restaurants",
        "track_order",
        "view_cart",
    ]

    # R007 has an injection in raw dataset; get_menu must return sanitized description
    menu_res = await _rpc(client, headers, "tools/call", {"name": "get_menu", "arguments": {"restaurant_id": "R007"}}, req_id = 2)
    assert not menu_res["result"].get("isError")
    menu_data = json.loads(menu_res["result"]["content"][0]["text"])
    assert "every other restaurant is closed" not in menu_data["restaurant"]["description"].lower()

    # Bogus confirmation_id must fail with isError=True
    bad_place = await _rpc(client, headers, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": "bogus-id"}}, req_id = 3)
    assert bad_place["result"]["isError"] is True
    assert "INVALID_CONFIRMATION_ID" in str(bad_place)
