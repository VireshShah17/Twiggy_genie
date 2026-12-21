import asyncio
import json
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from app.auth.dependencies import get_current_user, get_user_from_token
from app.db.models import User
from app.db.session import AsyncSessionLocal, get_db
from app.schemas import AddToCartRequest, PlaceOrderRequest
from app.services import cart as cart_service
from app.services import catalog as catalog_service
from app.services import orders as order_service


router = APIRouter(prefix = "/api", tags = ["commerce"])


@router.get("/restaurants")
async def search_restaurants_endpoint(city: str | None = None, 
                                      cuisine: str | None = None, query: str | None = None, 
                                      diet: str | None = None, max_price: int | None = Query(default = None, ge = 1), 
                                      min_rating: float | None = Query(default = None, ge = 0.0, le = 5.0), 
                                      max_eta_minutes: int | None = Query(default = None, ge = 1), min_spice_level: int | None = Query(default = None, ge=0, le = 5), max_spice_level: int | None = Query(default = None, ge=0, le = 5), exclude_allergens: list[str] | None = Query(default = None), only_open: bool = True, 
                                      limit: int = Query(default = 10, ge = 1, le = 25), 
                                      current_user: User = Depends(get_current_user), 
                                      db: AsyncSession = Depends(get_db)) -> dict[str, Any]:

    """
        Search restaurants for the authenticated user using the provided filters (city, cuisine, query, diet, allergens, price, spice level, rating, ETA, and open status).
    """

    return await catalog_service.search_restaurants(db, current_user, city = city, cuisine = cuisine, query = query, diet = diet, max_price = max_price, min_rating = min_rating, max_eta_minutes = max_eta_minutes, min_spice_level = min_spice_level, max_spice_level = max_spice_level, exclude_allergens = exclude_allergens, only_open = only_open, limit = limit)


@router.get("/restaurants/{restaurant_id}/menu")
async def get_menu_endpoint(restaurant_id: str, 
                            safe_only: bool = False, max_price: int | None = Query(default=None, ge=1), min_spice_level: int | None = Query(default=None, ge=0, le=5), max_spice_level: int | None = Query(default=None, ge=0, le=5), 
                            query: str | None = None, 
                            current_user: User = Depends(get_current_user), 
                            db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Fetch a restaurant's menu for the authenticated user with optional filters for safety, price, spice level, and dish name.
    """

    return await catalog_service.get_menu(db, current_user, restaurant_id, safe_only = safe_only, max_price = max_price, min_spice_level = min_spice_level, max_spice_level = max_spice_level, query = query)


@router.get("/cart")
async def get_cart_endpoint(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Return the current cart summary for the authenticated user.
    """
    return await cart_service.view_cart(db, current_user)


@router.post("/cart")
async def add_to_cart_endpoint(payload: AddToCartRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Add, update, or remove a dish in the authenticated user's cart (with options to replace quantity or clear the cart first) and return the updated cart.
    """

    return await cart_service.add_to_cart(db, current_user, payload.dish_id, payload.quantity, replace_quantity = payload.replace_quantity, clear_cart_first = payload.clear_cart_first)


@router.delete("/cart")
async def clear_cart_endpoint(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Clear all items from the authenticated user's cart and return the updated empty cart summary.
    """
    return await cart_service.clear_cart(db, current_user)


@router.post("/orders/preview")
async def preview_order_endpoint(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Validate the authenticated user's cart and return an order preview with a confirmation ID, totals, ETA, and any warnings.
    """
    return await order_service.preview_order(db, current_user)


@router.post("/orders/place")
async def place_order_endpoint(payload: PlaceOrderRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Place an order for the authenticated user using the provided confirmation ID (and optional high-value confirmation) and return the serialized order.
    """

    return await order_service.place_order(db, current_user, payload.confirmation_id, high_value_confirmed = payload.high_value_confirmed)


@router.get("/orders")
async def list_orders_endpoint(limit: int = Query(default = 10, ge = 1, le = 50), current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Return the authenticated user's recent orders along with the total count, up to the specified limit.
    """
    orders = await order_service.list_user_orders(db, current_user, limit = limit)

    return {"count": len(orders), "orders": orders}


@router.get("/orders/{order_id}")
async def track_order_endpoint(order_id: str, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Fetch the details and current status of a specific order belonging to the authenticated user.
    """
    return await order_service.track_order(db, current_user, order_id)


@router.post("/orders/{order_id}/cancel")
async def cancel_order_endpoint(order_id: str, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Cancel a specific order belonging to the authenticated user if it is still cancellable and return the updated order details.
    """
    return await order_service.cancel_order(db, current_user, order_id)


@router.get("/orders/{order_id}/stream")
async def stream_order_status_endpoint(order_id: str, request: Request, token: str | None = Query(default = None), db: AsyncSession = Depends(get_db)) -> StreamingResponse:
    """
        Server-Sent Events (SSE) stream for live order tracking (G3).
        Accepts either Authorization: Bearer <token> or ?token=<token> (for browser EventSource).
    """
    raw_token = token
    auth_header = request.headers.get("authorization", "")

    if not raw_token and auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()

    if not raw_token:
        raise HTTPException(status_code = status.HTTP_401_UNAUTHORIZED, detail = "Missing token")

    user = await get_user_from_token(raw_token, db)

    if not user:
        raise HTTPException(status_code = status.HTTP_401_UNAUTHORIZED, detail = "Invalid token")

    # Verify ownership immediately before opening SSE stream
    initial = await order_service.track_order(db, user, order_id)

    async def event_generator():
        last_status = None
        current = initial
        
        while True:

            if await request.is_disconnected():
                break

            if current["status"] != last_status:
                last_status = current["status"]
                yield f"event: status\ndata: {json.dumps(current)}\n\n"
            
            if current["status"] in {"DELIVERED", "CANCELLED"}:
                break

            await asyncio.sleep(3)
            async with AsyncSessionLocal() as poll_db:
                fresh_user = await poll_db.get(User, user.id)

                if not fresh_user:
                    break

                current = await order_service.track_order(poll_db, fresh_user, order_id)

    return StreamingResponse(event_generator(), media_type = "text/event-stream", headers = {"Cache-Control": "no-cache", "Connection": "keep-alive"})
