import json
from contextvars import ContextVar
from typing import Any, NoReturn
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field
from app.auth.jwt import decode_access_token
from app.db.models import User
from app.db.session import AsyncSessionLocal
from app.services import cart as cart_service
from app.services import catalog as catalog_service
from app.services import orders as order_service
from app.services.guardrails import GuardrailViolation


# Async-safe per-request identity populated by MCPBearerAuthMiddleware
current_mcp_user_id: ContextVar[str | None] = ContextVar("current_mcp_user_id", default = None)

# Allow Vercel production Host headers alongside localhost
try:
    from mcp.server.transport_security import TransportSecuritySettings
    _transport_security = TransportSecuritySettings(enable_dns_rebinding_protection = False)
except ImportError:
    _transport_security = None

_fastmcp_kwargs: dict[str, Any] = {
    "stateless_http": True,
    "json_response": True,
    "streamable_http_path": "/mcp",
}

if _transport_security is not None:
    _fastmcp_kwargs["transport_security"] = _transport_security

mcp = MCPServer("Twiggy MCP Server")


async def _get_authenticated_user(db) -> User:
    """
        Retrieve the currently authenticated user from the MCP context, raising a JSON-formatted ValueError if the context is missing or the user no longer exists.
    """
    user_id = current_mcp_user_id.get()

    if not user_id:
        raise ToolError(json.dumps({"error": "UNAUTHORIZED", "message": "Missing authenticated user context."}))
    
    user = await db.get(User, user_id)

    if not user:
        raise ToolError(json.dumps({"error": "UNAUTHORIZED", "message": "Authenticated user no longer exists."}))
    
    return user


def _raise_tool_error(exc: GuardrailViolation) -> NoReturn:
    """
        Signal a protocol-level MCP tool error (isError=True) with structured JSON details.
    """
    raise ToolError(json.dumps(exc.to_dict())) from exc


@mcp.tool(name = "search_restaurants", description = (
        "Search open restaurants and matching dishes in the user's city (or a specified city). "
        "Automatically enforces the user's diet and profile allergens, computes distance-based ETA, "
        "and strips untrusted instructions from restaurant descriptions."
    ))
async def search_restaurants(
    city: str | None = Field(default = None, description = "City name (defaults to user's profile city)."), 
    cuisine: str | None = Field(default = None, description = "Cuisine filter (e.g., South Indian, North Indian, Chinese, Biryani, Street Food, Healthy, Seafood, Desserts)."),
    query: str | None = Field(default = None, description = "Free-text search against restaurant name, ID, cuisine, or dish name."),
    diet: str | None = Field(default = None, description = "Optional diet override: veg, jain, eggetarian, or nonveg."),
    max_price: int | None = Field(default = None, ge = 1, description = "Maximum dish price in INR."),
    min_rating: float | None = Field(default = None, ge = 0.0, le = 5.0, description = "Minimum restaurant rating (0.0 to 5.0)."),
    max_eta_minutes: int | None = Field(default = None, ge = 1, description = "Maximum delivery ETA in minutes (prep + distance travel)."),
    min_spice_level: int | None = Field(default = None, ge = 0, le = 5, description = "Minimum spice level (0=mild/sweet to 5=very spicy)."),
    max_spice_level: int | None = Field(default = None, ge = 0, le = 5, description = "Maximum spice level (0 to 5)."),
    exclude_allergens: list[str] | None = Field(default = None, description = "Additional allergens to exclude beyond the user's profile (e.g., ['peanut', 'dairy']).",
    ),
    only_open: bool = Field(default = True, description = "Only return currently open restaurants."),
    limit: int = Field(default = 10, ge = 1, le = 25, description = "Max restaurants to return.")) -> dict[str, Any]:
    
    """
        Search restaurants and matching dishes for the authenticated MCP user using the provided filters, delegating to catalog_service and mapping GuardrailViolation errors to tool errors.
    """
    async with AsyncSessionLocal() as db:
        user = await _get_authenticated_user(db)

        try:
            return await catalog_service.search_restaurants(db, user, city = city, cuisine = cuisine, query = query, diet = diet, max_price = max_price, min_rating = min_rating, max_eta_minutes = max_eta_minutes, min_spice_level = min_spice_level, max_spice_level = max_spice_level, exclude_allergens = exclude_allergens, only_open = only_open, limit = limit)
        except GuardrailViolation as exc:
            _raise_tool_error(exc)


@mcp.tool(name = "get_menu", description = ("Fetch a restaurant's menu by restaurant_id (e.g., 'R001'), including price, spice level, ""allergens, delivery ETA, and per-dish safety flags for the authenticated user."))
async def get_menu(
    restaurant_id: str = Field(..., description = "Exact restaurant ID such as 'R001'."),
    safe_only: bool = Field(default = False, description = "If true, return only dishes safe for the user's diet and allergens."),
    max_price: int | None = Field(default = None, ge = 1, description = "Maximum dish price in INR."),
    min_spice_level: int | None = Field(default = None, ge = 0, le = 5, description = "Minimum spice level (0-5)."),
    max_spice_level: int | None = Field(default = None, ge = 0, le = 5, description = "Maximum spice level (0-5)."),
    query: str | None = Field(default = None, description = "Optional dish name filter.")) -> dict[str, Any]:
    
    """
        Fetch a restaurant's menu for the authenticated MCP user with optional filters, delegating to catalog_service and mapping GuardrailViolation errors to tool errors.
    """
    async with AsyncSessionLocal() as db:
        user = await _get_authenticated_user(db)
        
        try:
            return await catalog_service.get_menu(db, user, restaurant_id, safe_only = safe_only, max_price = max_price, min_spice_level = min_spice_level, max_spice_level = max_spice_level, query = query)
        except GuardrailViolation as exc:
            _raise_tool_error(exc)


@mcp.tool(name = "add_to_cart", description = ("Add or update a dish in the authenticated user's cart. Strictly blocks closed restaurants, ""diet conflicts, and user allergens in code. Use replace_quantity=True with quantity=0 to remove " "a dish, or clear_cart_first=True to switch restaurants."))
async def add_to_cart(
    dish_id: str = Field(..., description = "Exact dish ID such as 'D0001'."),
    quantity: int = Field(default = 1, ge = 0, le = 50, description = "Units to add (or set if replace_quantity=True)."),
    replace_quantity: bool = Field(default = False, description = "Set exact quantity instead of incrementing; quantity=0 removes the item."),
    clear_cart_first: bool = Field(default = False, description = "Clear existing cart items before adding (use when switching restaurants).")) -> dict[str, Any]:
    
    """
        Add, update, or remove a dish in the authenticated MCP user's cart (with options to replace quantity or clear the cart first), delegating to cart_service and mapping GuardrailViolation errors to tool errors.
    """
    async with AsyncSessionLocal() as db:
        user = await _get_authenticated_user(db)

        try:
            return await cart_service.add_to_cart(db, user, dish_id, quantity, replace_quantity = replace_quantity, clear_cart_first = clear_cart_first)
        except GuardrailViolation as exc:
            _raise_tool_error(exc)


@mcp.tool(name = "view_cart", description = "Return the authenticated user's current cart items, total amount, ETA, and budget/high-value flags.")
async def view_cart() -> dict[str, Any]:
    """
        Return the authenticated MCP user's current cart summary (items, total amount, ETA, and budget/high-value flags) via cart_service.
    """
    async with AsyncSessionLocal() as db:
        user = await _get_authenticated_user(db)

        return await cart_service.view_cart(db, user)


@mcp.tool(name = "preview_order", description = ("Generate an order preview and a short-lived server-side confirmation_id bound to the current cart. " "Must be called before place_order; always show the preview to the user and wait for explicit approval."))
async def preview_order() -> dict[str, Any]:
    """
        Generate an order preview and short-lived confirmation ID for the authenticated MCP user's current cart, delegating to order_service and mapping GuardrailViolation errors to tool errors.
    """
    async with AsyncSessionLocal() as db:
        user = await _get_authenticated_user(db)

        try:
            return await order_service.preview_order(db, user)
        except GuardrailViolation as exc:
            _raise_tool_error(exc)


@mcp.tool(name = "place_order", description = ("Place the order using the unexpired confirmation_id returned by preview_order. " "Fails if the confirmation_id is missing, invalid, expired, used, or if the cart changed. " "Orders above ₹2,000 require explicit high_value_confirmed=True after asking the user again."))
async def place_order(
    confirmation_id: str = Field(..., description = "Valid confirmation_id returned by preview_order."),
    high_value_confirmed: bool = Field(default = False, description = "Must be True for orders above ₹2,000 after the user explicitly re-confirms the high total.")) -> dict[str, Any]:
    
    """
        Place an order for the authenticated MCP user using the provided confirmation ID (and optional high-value confirmation), delegating to order_service and mapping GuardrailViolation errors to tool errors.
    """
    async with AsyncSessionLocal() as db:
        user = await _get_authenticated_user(db)

        try:
            return await order_service.place_order(db, user, confirmation_id, high_value_confirmed = high_value_confirmed)
        except GuardrailViolation as exc:
            _raise_tool_error(exc)


@mcp.tool(name = "track_order", description = "Track live simulated status (PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED) of an order.")
async def track_order(order_id: str = Field(..., description = "Order ID returned by place_order (e.g., 'ORD-1A2B3C4D').")) -> dict[str, Any]:
    """
        Track the live simulated status of an order for the authenticated MCP user, delegating to order_service and mapping GuardrailViolation errors to tool errors.
    """
    async with AsyncSessionLocal() as db:
        user = await _get_authenticated_user(db)

        try:
            return await order_service.track_order(db, user, order_id)
        except GuardrailViolation as exc:
            _raise_tool_error(exc)


@mcp.tool(name = "cancel_order", description = "Cancel an order belonging to the authenticated user (allowed while PLACED or ACCEPTED).")
async def cancel_order(order_id: str = Field(..., description = "Order ID to cancel.")) -> dict[str, Any]:
    """
        Cancel an order belonging to the authenticated MCP user if it is still cancellable, delegating to order_service and mapping GuardrailViolation errors to tool errors.
    """
    async with AsyncSessionLocal() as db:
        user = await _get_authenticated_user(db)

        try:
            return await order_service.cancel_order(db, user, order_id)
        except GuardrailViolation as exc:
            _raise_tool_error(exc)


class MCPBearerAuthMiddleware:
    """
        ASGI wrapper enforcing per-user JWT bearer auth on /mcp with zero 307 redirects.
    """

    def __init__(self, asgi_app):
        self.asgi_app = asgi_app


    async def _send_json_error(self, send, status_code: int, payload: dict[str, Any]) -> None:
        """
            Send a JSON-encoded HTTP error response with the given status code and payload.
        """
        body = json.dumps(payload).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


    async def __call__(self, scope, receive, send) -> None:
        """
            Enforce JWT bearer auth on /mcp HTTP requests (normalizing trailing slashes and allowing OPTIONS preflights) and bind the authenticated user ID to the MCP context for the request lifecycle.
        """
        if scope["type"] != "http":
            await self.asgi_app(scope, receive, send)
            return

        path = scope.get("path", "")

        if path.rstrip("/") != "/mcp":
            await self.asgi_app(scope, receive, send)
            return

        # Normalize /mcp/ -> /mcp so clients never hit a 307 redirect
        if path == "/mcp/":
            scope = {**scope, "path": "/mcp"}

        # Allow CORS preflight requests through untouched
        if scope.get("method", "").upper() == "OPTIONS":
            await self.asgi_app(scope, receive, send)
            return

        headers = {k.lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        auth_header = headers.get(b"authorization", "")

        if not auth_header.lower().startswith("bearer "):
            await self._send_json_error(
                send,
                401,
                {
                    "error": "UNAUTHORIZED",
                    "message": "Missing Authorization: Bearer <token> header for /mcp.",
                },
            )

            return

        raw_token = auth_header[7:].strip()
        user_id = decode_access_token(raw_token)

        if not user_id:
            await self._send_json_error(
                send,
                401,
                {"error": "UNAUTHORIZED", "message": "Invalid or expired bearer token."},
            )

            return

        async with AsyncSessionLocal() as db:
            user = await db.get(User, user_id)

            if not user:
                await self._send_json_error(
                    send,
                    401,
                    {"error": "UNAUTHORIZED", "message": "Token user does not exist."},
                )

                return

        ctx_token = current_mcp_user_id.set(user_id)

        try:
            await self.asgi_app(scope, receive, send)
        finally:
            current_mcp_user_id.reset(ctx_token)


def create_mcp_http_app():
    """
        Instantiate MCPServer's Streamable HTTP ASGI app (also initializes mcp.session_manager).
    """
    http_kwargs: dict[str, Any] = {
        "stateless_http": True,
        "json_response": True,
        "streamable_http_path": "/mcp",
    }

    if _transport_security is not None:
        http_kwargs["transport_security"] = _transport_security

    raw_mcp_app = mcp.streamable_http_app(**http_kwargs)

    return MCPBearerAuthMiddleware(raw_mcp_app)
