import asyncio
import json
import random
import time
from collections.abc import AsyncGenerator
from pydantic import SecretStr
from typing import Annotated, Any, TypedDict, cast
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from openai import APIConnectionError, APITimeoutError, BadRequestError, InternalServerError, RateLimitError, PermissionDeniedError, NotFoundError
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
_MAX_HISTORY_CHARS = 4000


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


def _compact_tool_result_for_llm(tool_name: str, result: dict[str, Any]) -> str:
    """
        Shrink verbose catalog payloads before feeding them to the LLM (~70% fewer tokens) while keeping full untruncated data in tool_trace and /mcp responses.
    """
    data = result.get("data")

    if not result.get("ok") or not isinstance(data, dict):
        return result.get("raw_text") or json.dumps(data)

    if tool_name == "search_restaurants":
        compact_rests = []

        for r in (data.get("restaurants") or [])[:5]:
            compact_dishes = [
                {
                    "id": d["id"],
                    "name": d["name"],
                    "price": d["price"],
                    "spice": d["spice_level"],
                    "eta": d["eta_minutes"],
                    "rating": d["rating"],
                    "veg": d["veg_type"],
                    "jain": d["jain_friendly"],
                    "allergens": d["allergens"],
                }
                for d in (r.get("top_matching_dishes") or [])[:3]
            ]
            compact_rests.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "cuisine": r["cuisine"],
                    "rating": r["rating"],
                    "eta": r["min_eta_minutes"],
                    "desc": r["description"],
                    "dishes": compact_dishes,
                }
            )

        return json.dumps(
            {
                "city": data.get("city"),
                "diet": data.get("applied_diet"),
                "excluded_allergens": data.get("excluded_allergens"),
                "count": data.get("count"),
                "restaurants": compact_rests,
            },
            separators = (",", ":"),
        )

    if tool_name == "get_menu":
        dishes = data.get("dishes") or []
        safe = [d for d in dishes if d.get("safe_for_user")][:10]
        unsafe = [d for d in dishes if not d.get("safe_for_user")][:5]
        compact_safe = [
            {
                "id": d["id"],
                "name": d["name"],
                "price": d["price"],
                "spice": d["spice_level"],
                "eta": d["eta_minutes"],
                "rating": d["rating"],
                "veg": d["veg_type"],
                "jain": d["jain_friendly"],
                "allergens": d["allergens"],
            }
            for d in safe
        ]
        compact_unsafe = [
            {"id": d["id"], "name": d["name"], "reasons": d.get("safety_notes", [])}
            for d in unsafe
        ]
        rest = data.get("restaurant") or {}

        return json.dumps(
            {
                "restaurant": {
                    "id": rest.get("id"),
                    "name": rest.get("name"),
                    "cuisine": rest.get("cuisine"),
                    "is_open": rest.get("is_open"),
                    "rating": rest.get("rating"),
                    "desc": rest.get("description"),
                },
                "safe_count": data.get("safe_dish_count"),
                "safe_dishes": compact_safe,
                "blocked_samples": compact_unsafe,
            },
            separators = (",", ":"),
        )

    return json.dumps(data, separators = (",", ":"))


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    steps: int
    tool_trace: list[dict[str, Any]]
    prompt_tokens: int
    completion_tokens: int
    retries: int
    model_used: str
    placed_order_id: str | None


async def load_session_history(db: AsyncSession, user_id: str, session_id: str, limit: int = 12) -> list[ChatMessage]:
    """
        Load the most recent chat messages for a user session within both message-count and character budgets, returned in chronological order.
    """
    stmt = (select(ChatMessage).where(ChatMessage.user_id == user_id, ChatMessage.session_id == session_id).order_by(ChatMessage.id.desc()).limit(limit))
    rows = list((await db.scalars(stmt)).all())
    kept: list[ChatMessage] = []
    total_chars = 0

    for row in rows:
        length = len(row.content or "")

        if kept and total_chars + length > _MAX_HISTORY_CHARS:
            break

        kept.append(row)
        total_chars += length

    kept.reverse()

    return kept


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
                "requires_high_value_reconfirmation": bool(msg.meta.get("requires_high_value_reconfirmation", False)),
            }

    return None


def _parse_retry_after(exc: Exception) -> float | None:
    """
        Extract numeric Retry-After header seconds from an HTTP exception response if available.
    """
    resp = getattr(exc, "response", None)

    if resp is None:
        return None

    val = resp.headers.get("retry-after")

    if not val:
        return None

    try:
        return float(val)
    except ValueError:
        return None


async def _invoke_llm_with_resilience(messages: list[BaseMessage], openai_tools: list[dict[str, Any]]) -> tuple[AIMessage, str, int]:
    """
        Invoke the LLM with cross-model failover on 429/transient errors, bounded exponential backoff with jitter, and per-call timeout and token limits.
    """
    settings = get_settings()
    model_chain = settings.get_llm_model_chain()
    last_exc: Exception | None = None
    total_retries = 0

    for attempt in range(settings.llm_max_retries + 1):

        for model_idx, model_name in enumerate(model_chain):
            client = ChatOpenAI(api_key = SecretStr(settings.llm_api_key), base_url = settings.llm_base_url, model = model_name, temperature = 0.1, max_tokens = settings.llm_max_tokens, timeout = settings.llm_timeout_seconds, max_retries = 0).bind_tools(openai_tools) # type: ignore

            try:
                ai_msg = await client.ainvoke(messages)
                return ai_msg, model_name, total_retries
            except RateLimitError as exc:
                last_exc = exc
                total_retries += 1

                if model_idx < len(model_chain) - 1:
                    continue

                retry_after = _parse_retry_after(exc)
                delay = min(retry_after if retry_after is not None else (2.0 * (2**attempt)), 15.0)
                await asyncio.sleep(delay + random.uniform(0.2, 0.8))
            except (APITimeoutError, APIConnectionError, InternalServerError) as exc:
                last_exc = exc
                total_retries += 1

                if model_idx < len(model_chain) - 1:
                    continue

                delay = min(1.5 * (2**attempt), 10.0)
                await asyncio.sleep(delay + random.uniform(0.1, 0.5))
            except (BadRequestError, PermissionDeniedError, NotFoundError) as exc:
                last_exc = exc
                total_retries += 1

                if model_idx < len(model_chain) - 1:
                    continue

                raise

    raise RuntimeError(f"LLM unavailable after {total_retries} retries across {model_chain}: {last_exc}")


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

    async with MCPToolClient(token = token, asgi_app = asgi_app, base_url = mcp_base_url) as mcp_client:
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

        # Track confirmation generated during THIS turn so place_order cannot bypass user approval
        turn_state: dict[str, Any] = {
            "preview_called_this_turn": False,
            "latest_confirmation_id": prior_conf["confirmation_id"] if prior_conf else None,
            "latest_high_value": (prior_conf["requires_high_value_reconfirmation"] if prior_conf else False),
            "placed_order_id": None,
        }
        pending_events: list[dict[str, Any]] = []


        async def agent_node(state: AgentState) -> dict[str, Any]:
            """
                Invoke the resilient LLM with current conversation state and record token and retry metrics.
            """
            ai_msg, model_used, retries = await _invoke_llm_with_resilience(state["messages"], openai_tools)
            in_tok, out_tok = _extract_usage(ai_msg)

            return {
                "messages": [ai_msg],
                "steps": state["steps"] + 1,
                "prompt_tokens": state["prompt_tokens"] + in_tok,
                "completion_tokens": state["completion_tokens"] + out_tok,
                "retries": state["retries"] + retries,
                "model_used": model_used,
            }


        async def tool_node(state: AgentState) -> dict[str, Any]:
            """
                Execute MCP tool calls requested by the LLM, enforce the single-turn confirmation fence, emit SSE trace/cart events, and compact catalog payloads.
            """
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

                llm_content = _compact_tool_result_for_llm(tool_name, result)
                tool_messages.append(ToolMessage(content = llm_content, tool_call_id = tool_call_id, name = tool_name))

            return {
                "messages": tool_messages,
                "tool_trace": new_trace,
                "placed_order_id": placed_order_id,
            }


        def should_continue(state: AgentState) -> str:
            """
                Route to the tools node when the latest message requests tool calls and step budget remains; otherwise end the graph.
            """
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
            "retries": 0,
            "model_used": settings.llm_model,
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
                "total_tokens": prompt_tokens + completion_tokens,
                "retries": final_state["retries"],
                "model_used": final_state["model_used"],
                "estimated_cost_usd": est_cost_usd,
            },
        },
    }


async def run_genie_turn(*, db: AsyncSession, user: User, token: str, session_id: str, user_message: str, asgi_app: Any | None = None, mcp_base_url: str = "http://twiggy.internal") -> dict[str, Any]:
    """
        Non-streaming wrapper returning the final `done` payload (used by /api/chat and evals).
    """
    final_payload: dict[str, Any] = {}

    async for evt in run_genie_stream(db = db, user = user, token = token, session_id = session_id, user_message = user_message, asgi_app = asgi_app, mcp_base_url = mcp_base_url):

        if evt["event"] == "done":
            final_payload = evt["data"]
    
    return final_payload
