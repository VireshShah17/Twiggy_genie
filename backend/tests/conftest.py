import asyncio
import os
from pathlib import Path
import httpx
import pytest_asyncio

# Point tests at an isolated SQLite DB before importing any app module
_TEST_DB_PATH = Path(__file__).resolve().parent / "test_twiggy.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB_PATH}"

from app.db.seed import seed_database
from app.db.session import engine
from app.main import app
from app.mcp_server.server import mcp


@pytest_asyncio.fixture(scope = "session", autouse = True)
async def setup_test_env():
    """
        Seed an isolated SQLite test DB and keep FastMCP's session manager running inside a single asyncio Task for the entire test session.
    """
    if _TEST_DB_PATH.exists():
        _TEST_DB_PATH.unlink()

    await seed_database()

    started = asyncio.Event()
    stop = asyncio.Event()

    async def _run_mcp_manager() -> None:
        async with mcp.session_manager.run():
            started.set()
            await stop.wait()

    mcp_task = asyncio.create_task(_run_mcp_manager())
    await started.wait()

    yield

    stop.set()
    await mcp_task
    await engine.dispose()

    if _TEST_DB_PATH.exists():
        _TEST_DB_PATH.unlink()


@pytest_asyncio.fixture
async def client():
    """
        Provide an async HTTPX client wired directly to the FastAPI ASGI app.
    """
    transport = httpx.ASGITransport(app = app)

    async with httpx.AsyncClient(transport = transport, base_url = "http://test", timeout = 30.0) as ac:
        yield ac


async def make_eval_headers(client: httpx.AsyncClient, *, diet: str = "veg", allergens: list[str] | None = None, city: str = "Bengaluru", budget: int = 500) -> dict[str, str]:
    """
        Issue a fresh isolated user bearer token via POST /api/eval/token and return Authorization headers.
    """
    resp = await client.post("/api/eval/token", json = {"diet": diet, "allergens": allergens or [], "city": city, "budget": budget})
    assert resp.status_code == 201, resp.text
    token = resp.json()["token"]

    return {"Authorization": f"Bearer {token}"}
