import json
import httpx
from typing import Any


class MCPToolClient:
    """
        Lightweight Streamable HTTP MCP JSON-RPC client.
        Routes in-process via ASGITransport when inside FastAPI (serverless-safe),
        or over real HTTP when given an external base_url (used by evals/tests).
    """

    def __init__(self, token: str, *, asgi_app: Any | None = None, base_url: str = "http://twiggy.internal", timeout: float = 30.0):
        """
            Initialize the client with a bearer token, optional in-process ASGI app, base URL, and request timeout.
        """
        self.token = token
        self.asgi_app = asgi_app
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._req_counter = 0
        self._client: httpx.AsyncClient | None = None


    def _headers(self) -> dict[str, str]:
        """
            Build the HTTP request headers required for authenticated JSON-RPC calls to the MCP endpoint
        """
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }


    def _build_client(self) -> httpx.AsyncClient:
     kwargs: dict[str, Any] = {"base_url": self.base_url, "timeout": self.timeout}
     if self.asgi_app is not None:
         kwargs["transport"] = httpx.ASGITransport(app=self.asgi_app)
     return httpx.AsyncClient(**kwargs)


    async def __aenter__(self) -> "MCPToolClient":
        self._client = self._build_client()
        return self


    async def __aexit__(self, *_exc: Any) -> None:
        if self._client is not None:
         await self._client.aclose()
         self._client = None


    async def _post_rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """
            Send a JSON-RPC 2.0 POST request to /mcp via ASGITransport or HTTP and return the result payload, raising a RuntimeError on RPC errors.
        """
        self._req_counter += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._req_counter,
            "method": method,
            "params": params or {},
        }

        if self._client is not None:
         response = await self._client.post("/mcp", json=payload, headers=self._headers())
        else:
            async with self._build_client() as client:
                response = await client.post("/mcp", json=payload, headers=self._headers())

        response.raise_for_status()
        data = response.json()

        if "error" in data and data["error"] is not None:
            raise RuntimeError(f"MCP JSON-RPC error: {data['error']}")
        
        return data.get("result", {})


    async def list_tools(self) -> list[dict[str, Any]]:
        """
            Fetch and return the list of available tools from the MCP server.
        """
        result = await self._post_rpc("tools/list")
        return result.get("tools", [])


    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """
            Invoke an MCP tool by name with non-null arguments and return a normalized response dict containing status flags, raw text, and parsed JSON data.
        """
        clean_args = {k: v for k, v in (arguments or {}).items() if v is not None}
        result = await self._post_rpc(
            "tools/call",
            {"name": name, "arguments": clean_args},
        )
        is_error = bool(result.get("isError", False))
        content_blocks = result.get("content", [])
        raw_text = "\n".join(block.get("text", "") for block in content_blocks if isinstance(block, dict)
        ).strip()

        parsed: Any = raw_text

        if raw_text:
            try:
                parsed = json.loads(raw_text)
            except json.JSONDecodeError:
                parsed = raw_text

        return {
            "ok": not is_error,
            "is_error": is_error,
            "raw_text": raw_text,
            "data": parsed,
        }
