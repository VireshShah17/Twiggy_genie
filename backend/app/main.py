from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.api.auth import router as auth_router
from app.api.commerce import router as commerce_router
from app.api.chat import router as chat_router
from app.config import get_settings
from app.db.seed import seed_database
from app.services.guardrails import GuardrailViolation
from app.mcp_server.server import create_mcp_http_app, mcp


_NOT_FOUND_CODES = {"RESTAURANT_NOT_FOUND", "DISH_NOT_FOUND", "ORDER_NOT_FOUND"}
_CONFLICT_CODES = {"RESTAURANT_CLOSED", "DIFFERENT_RESTAURANT", "CART_MODIFIED_AFTER_PREVIEW", "CONFIRMATION_ALREADY_USED", "ORDER_CANNOT_BE_CANCELLED"}


def create_app() -> FastAPI:
    """
        Create and configure the FastAPI application with the MCP HTTP app, database/MCP lifespan management, CORS middleware, exception handling, a health check endpoint, and API routers.
    """
    settings = get_settings()
    mcp_http_app = create_mcp_http_app()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        """
            Seed the database on startup and run the MCP session manager for the lifetime of the FastAPI application.
        """
        await seed_database()
        await seed_database()
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title = "Twiggy Commerce & Genie API", version = "1.0.0", lifespan = lifespan)

    allowed_origins = {"http://localhost:5173", "http://127.0.0.1:5173", settings.frontend_url}

    app.add_middleware(
        CORSMiddleware,
        allow_origins = list(allowed_origins),
        allow_origin_regex = r"https://.*\.vercel\.app",
        allow_credentials = True,
        allow_methods = ["*"],
        allow_headers = ["*"],
    )


    @app.exception_handler(GuardrailViolation)
    async def guardrail_exception_handler(_request: Request, exc: GuardrailViolation) -> JSONResponse:
        """
            Map GuardrailViolation errors to HTTP 404, 409, or 400 JSON responses based on the error code.
        """
        if exc.code in _NOT_FOUND_CODES:
            http_status = status.HTTP_404_NOT_FOUND
        elif exc.code in _CONFLICT_CODES:
            http_status = status.HTTP_409_CONFLICT
        else:
            http_status = status.HTTP_400_BAD_REQUEST
        
        return JSONResponse(status_code = http_status, content = exc.to_dict())


    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "twiggy-genie"}

    app.include_router(auth_router)
    app.include_router(commerce_router)
    app.include_router(chat_router)

    # Mounted last so /health, /docs, and /api/* match first, while /mcp is served directly without 307 redirects
    app.mount("/", mcp_http_app)

    return app


app = create_app()
