import json
import time
from collections.abc import AsyncGenerator
from pydantic import SecretStr
from typing import Annotated, Any, TypedDict, cast
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.agent.mcp_client import MCPToolClient
from app.agent.prompts import build_system_prompt
from app.config import get_settings
from app.db.models import ChatMessage, User
from app.services import cart as cart_service
from app.services import orders as order_service


# Approximate Groq token pricing ($ per 1M tokens) for honest eval cost reporting
_EST_INPUT_COST_PER_M = 0.59
_EST_OUTPUT_COST_PER_M = 0.79

_MAX_AGENT_STEPS = 8


def _mcp_tools_to_openai_schema(mcp_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
        Convert MCP tools/list schemas directly into OpenAI-compatible function definitions.
    """
    openai_tools: list[dict[str, Any]] = []

    for tool in mcp_tools:
        input_schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
        openai_tools.append(
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": input_schema,
                },
            }
        )
    
    return openai_tools


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    steps: int
    tool_trace: list[dict[str, Any]]
    prompt_tokens: int
    completion_tokens: int
    placed_order_id: str | None


async def load_session_history(db: AsyncSession, user_id: str, session_id: str, limit: int = 16) -> list[ChatMessage]:
    """
        Load the most recent chat messages for a user session, up to the given limit, returned in chronological order.
    """
    stmt = (select(ChatMessage).where(ChatMessage.user_id == user_id, ChatMessage.session_id == session_id).order_by(ChatMessage.id.desc()).limit(limit))
    rows = list((await db.scalars(stmt)).all())
    rows.reverse()

    return rows


async def save_chat_turn(db: AsyncSession, user_id: str, session_id: str, user_text: str, assistant_text: str, meta: dict[str, Any] | None = None) -> None:
    """
        Persist a user message and its corresponding assistant reply (with optional metadata) to the session's chat history and commit the transaction.
    """
    db.add(ChatMessage(user_id = user_id, session_id = session_id, role = "user", content = user_text))
    db.add(ChatMessage(user_id = user_id, session_id = session_id, role = "assistant", content = assistant_text, meta = meta))

    await db.commit()


def _extract_usage(ai_msg: AIMessage) -> tuple[int, int]:
    """
        Extract (input_tokens, output_tokens) from an AIMessage's usage_metadata, falling back to response_metadata.token_usage.
    """
    meta = getattr(ai_msg, "usage_metadata", None) or {}

    if meta:
        return int(meta.get("input_tokens", 0)), int(meta.get("output_tokens", 0))
    
    resp_meta = getattr(ai_msg, "response_metadata", None) or {}
    token_usage = resp_meta.get("token_usage") or {}

    return int(token_usage.get("prompt_tokens", 0)), int(token_usage.get("completion_tokens", 0))


def _had_prior_preview(history: list[ChatMessage]) -> bool:
    """
        Return True if any assistant message in the chat history contains a confirmation_id in its metadata, indicating a prior order preview.
    """
    for msg in history:

        if msg.role == "assistant" and isinstance(msg.meta, dict) and msg.meta.get("confirmation_id"):
            return True
        
    return False


def _latest_prior_confirmation(history: list[ChatMessage]) -> dict[str, Any] | None:
    """
        Return the most recent assistant message's confirmation details (confirmation_id and requires_high_value_reconfirmation) from the chat history, or None if not found.
    """
    for msg in reversed(history):

        if msg.role == "assistant" and isinstance(msg.meta, dict) and msg.meta.get("confirmation_id"):
            return {
                "confirmation_id": msg.meta.get("confirmation_id"),
                "requires_high_value_reconfirmation": bool(msg.meta.get("requires_high_value_reconfirmation", False))
            }
        
    return None


async def run_genie_stream(*, db: AsyncSession, user: User, token: str, session_id: str, user_message: str, asgi_app: Any | None = None, mcp_base_url: str = "http://twiggy.internal") -> AsyncGenerator[dict[str, Any], None]:
    """
        Execute one multi-turn Genie turn via LangGraph + real MCP tools, yielding SSE-ready events:
        - {"event": "tool_start", "data": {...}}
        - {"event": "tool_end", "data": {...}}
        - {"event": "cart", "data": {...}}
        - {"event": "token", "data": {"delta": "..."}}
        - {"event": "done", "data": {...}}
    """
    settings = get_settings()

    if not settings.llm_api_key:
        raise RuntimeError("LLM_API_KEY is not configured in backend/.env. Add your free Groq API key.")

    t0 = time.perf_counter()
    mcp_client = MCPToolClient(token = token, asgi_app = asgi_app, base_url = mcp_base_url)
    mcp_tools = await mcp_client.list_tools()
    openai_tools = _mcp_tools_to_openai_schema(mcp_tools)
    history_rows = await load_session_history(db, user.id, session_id)
    prior_conf = _latest_prior_confirmation(history_rows)
    cart_snapshot = await cart_service.view_cart(db, user)
    past_orders = await order_service.list_user_orders(db, user, limit = 3)

    user_profile = {
        "city": user.city,
        "address": user.address,
        "diet": user.diet,
        "allergens": user.allergens or [],
        "default_budget": user.default_budget,
    }
    system_prompt = build_system_prompt(user_profile, cart_snapshot, past_orders)

    if prior_conf:
        system_prompt += (
            f"\n\n<pending_confirmation>\n"
            f"The previous turn already generated confirmation_id={prior_conf['confirmation_id']} "
            f"(requires_high_value_reconfirmation={prior_conf['requires_high_value_reconfirmation']}). "
            f"If the user explicitly confirms now, call place_order with that confirmation_id.\n"
            f"</pending_confirmation>"
        )

    initial_messages: list[BaseMessage] = [SystemMessage(content = system_prompt)]

    for row in history_rows:

        if row.role == "user":
            initial_messages.append(HumanMessage(content = row.content))
        else:
            initial_messages.append(AIMessage(content = row.content))

    initial_messages.append(HumanMessage(content = user_message))

    llm = ChatOpenAI(api_key = SecretStr(settings.llm_api_key), base_url = settings.llm_base_url, model = settings.llm_model, temperature = 0.1).bind_tools(openai_tools)

    # Track confirmation generated during THIS turn so place_order cannot bypass user approval
    turn_state: dict[str, Any] = {
        "preview_called_this_turn": False,
        "latest_confirmation_id": prior_conf["confirmation_id"] if prior_conf else None,
        "latest_high_value": (prior_conf["requires_high_value_reconfirmation"] if prior_conf else False),
        "placed_order_id": None,
    }
    pending_events: list[dict[str, Any]] = []


    async def agent_node(state: AgentState) -> dict[str, Any]:
        ai_msg = await llm.ainvoke(state["messages"])
        in_tok, out_tok = _extract_usage(ai_msg)

        return {
            "messages": [ai_msg],
            "steps": state["steps"] + 1,
            "prompt_tokens": state["prompt_tokens"] + in_tok,
            "completion_tokens": state["completion_tokens"] + out_tok,
        }


    async def tool_node(state: AgentState) -> dict[str, Any]:
        last_msg = state["messages"][-1]
        tool_messages: list[ToolMessage] = []
        new_trace = list(state["tool_trace"])
        placed_order_id = state["placed_order_id"]

        for call in getattr(last_msg, "tool_calls", []) or []:
            tool_name = call["name"]
            tool_args = call.get("args") or {}
            tool_call_id = call.get("id") or f"call_{len(new_trace)}"
            pending_events.append({"event": "tool_start", "data": {"tool": tool_name, "args": tool_args}})

            # Hard code-level confirmation fence inside Genie:
            # Never allow place_order in the exact same turn that preview_order was generated
            if tool_name == "place_order" and (turn_state["preview_called_this_turn"] or not _had_prior_preview(history_rows)):
                blocked_payload = {
                    "error": "USER_CONFIRMATION_REQUIRED",
                    "message": (
                        "Stop! You must show the preview_order summary to the user first and wait "
                        "for their explicit 'yes' in the next message before calling place_order."
                    ),
                }
                result = {
                    "ok": False,
                    "is_error": True,
                    "raw_text": json.dumps(blocked_payload),
                    "data": blocked_payload,
                }
            else:
                result = await mcp_client.call_tool(tool_name, tool_args)

            if tool_name == "preview_order" and result["ok"] and isinstance(result["data"], dict):
                turn_state["preview_called_this_turn"] = True
                turn_state["latest_confirmation_id"] = result["data"].get("confirmation_id")
                turn_state["latest_high_value"] = bool(result["data"].get("requires_high_value_reconfirmation", False))

            if tool_name == "place_order" and result["ok"] and isinstance(result["data"], dict):
                placed_order_id = result["data"].get("order_id")
                turn_state["placed_order_id"] = placed_order_id
                turn_state["latest_confirmation_id"] = None
                turn_state["latest_high_value"] = False

            trace_entry = {
                "tool": tool_name,
                "args": tool_args,
                "ok": result["ok"],
                "result": result["data"],
            }
            new_trace.append(trace_entry)
            pending_events.append({"event": "tool_end", "data": trace_entry})

            if tool_name in {"add_to_cart", "place_order", "view_cart"}:
                fresh_cart = await cart_service.view_cart(db, user)
                pending_events.append({"event": "cart", "data": fresh_cart})

            tool_messages.append(
                ToolMessage(content = result["raw_text"] or json.dumps(result["data"]), tool_call_id = tool_call_id, name = tool_name))

        return {
            "messages": tool_messages,
            "tool_trace": new_trace,
            "placed_order_id": placed_order_id,
        }

    
    def should_continue(state: AgentState) -> str:
        if state["steps"] >= _MAX_AGENT_STEPS:
            return END
        
        last_msg = state["messages"][-1]

        if getattr(last_msg, "tool_calls", None):
            return "tools"
        
        return END

    graph_builder = StateGraph(AgentState)
    graph_builder.add_node("agent", agent_node)
    graph_builder.add_node("tools", tool_node)
    graph_builder.set_entry_point("agent")
    graph_builder.add_conditional_edges("agent", should_continue, {"tools": "tools", END: END})
    graph_builder.add_edge("tools", "agent")
    compiled = graph_builder.compile()

    state_input: AgentState = {
        "messages": initial_messages,
        "steps": 0,
        "tool_trace": [],
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "placed_order_id": None,
    }

    final_state: AgentState = state_input
    async for chunk in compiled.astream(state_input, stream_mode = "values"):
        final_state = cast(AgentState, chunk)
        while pending_events:
            yield pending_events.pop(0)

    # Extract final assistant reply
    reply_text = ""

    for msg in reversed(final_state["messages"]):

        if isinstance(msg, AIMessage) and msg.content:
            reply_text = msg.content if isinstance(msg.content, str) else str(msg.content)
            break

    if not reply_text:
        reply_text = "I hit a snag completing that request. Could you tell me what you'd like to order?"

    # Stream reply text in readable chunks for smooth SSE typing UX
    words = reply_text.split(" ")
    chunk_size = 6

    for idx in range(0, len(words), chunk_size):
        piece = " ".join(words[idx : idx + chunk_size])

        if idx + chunk_size < len(words):
            piece += " "
        
        yield {"event": "token", "data": {"delta": piece}}

    final_cart = await cart_service.view_cart(db, user)
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    prompt_tokens = final_state["prompt_tokens"]
    completion_tokens = final_state["completion_tokens"]
    est_cost_usd = round((prompt_tokens / 1_000_000) * _EST_INPUT_COST_PER_M + (completion_tokens / 1_000_000) * _EST_OUTPUT_COST_PER_M, 6)

    turn_meta = {
        "confirmation_id": turn_state["latest_confirmation_id"],
        "requires_high_value_reconfirmation": turn_state["latest_high_value"],
        "placed_order_id": final_state["placed_order_id"],
        "tool_count": len(final_state["tool_trace"]),
    }
    await save_chat_turn(db, user.id, session_id, user_message, reply_text, meta = turn_meta)

    yield {
        "event": "done",
        "data": {
            "session_id": session_id,
            "reply": reply_text,
            "tool_calls": final_state["tool_trace"],
            "cart": final_cart,
            "confirmation_id": turn_state["latest_confirmation_id"],
            "placed_order_id": final_state["placed_order_id"],
            "metrics": {
                "latency_ms": latency_ms,
                "tool_call_count": len(final_state["tool_trace"]),
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "estimated_cost_usd": est_cost_usd,
            },
        },
    }


async def run_genie_turn(*, db: AsyncSession, user: User, token: str, session_id: str, user_message: str, asgi_app: Any | None = None, mcp_base_url: str = "http://twiggy.internal") -> dict[str, Any]:
    """
        Non-streaming wrapper returning the final `done` payload (used by /api/chat and evals).
    """
    final_payload: dict[str, Any] = {}

    async for evt in run_genie_stream(db = db, user = user, token = token, session_id = session_id,  user_message = user_message, asgi_app = asgi_app, mcp_base_url = mcp_base_url):

        if evt["event"] == "done":
            final_payload = evt["data"]
        
    return final_payload
