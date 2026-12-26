import json
import httpx
from typing import Any
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import get_settings
from app.agent.graph import load_session_history, run_genie_stream, run_genie_turn
from app.auth.dependencies import bearer_scheme, get_current_user
from app.db.models import ChatMessage, User
from app.db.session import get_db


router = APIRouter(prefix = "/api/chat", tags = ["chat"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length = 1, max_length = 2000)
    session_id: str | None = Field(default = None, max_length = 64)


def _extract_raw_token(credentials: HTTPAuthorizationCredentials | None) -> str:
    """
        Extract the raw bearer token string from HTTPAuthorizationCredentials, raising an HTTP 401 error if missing or empty.
    """
    if not credentials or not credentials.credentials:
        raise HTTPException(status_code = status.HTTP_401_UNAUTHORIZED, detail = "Missing bearer token.")
    
    return credentials.credentials


@router.post("")
async def chat_sync(payload: ChatRequest, request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Handle a synchronous chat request by extracting the bearer token, resolving or generating a session ID, and delegating the turn to run_genie_turn.
    """
    token = _extract_raw_token(credentials)
    session_id = payload.session_id or str(uuid4())

    return await run_genie_turn(db = db, user = current_user, token = token, session_id = session_id, user_message = payload.message, asgi_app = request.app)


@router.post("/stream")
async def chat_stream(payload: ChatRequest, request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme), current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> StreamingResponse:
    """
        Handle a streaming chat request by extracting the bearer token, resolving or generating a session ID, and returning an SSE StreamingResponse of events from run_genie_stream (emitting an error event on failure).
    """
    token = _extract_raw_token(credentials)
    session_id = payload.session_id or str(uuid4())

    async def event_generator():
        try:
            async for evt in run_genie_stream(db = db, user = current_user, token = token, session_id = session_id, user_message = payload.message, asgi_app = request.app):
                yield f"event: {evt['event']}\ndata: {json.dumps(evt['data'])}\n\n"
        except Exception as exc:
            yield f"event: error\ndata: {json.dumps({'error': str(exc)})}\n\n"

    return StreamingResponse(event_generator(), media_type = "text/event-stream", headers = {"Cache-Control": "no-cache", "Connection": "keep-alive"})


@router.get("/history/{session_id}")
async def get_chat_history(session_id: str, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """
        Retrieve up to the 50 most recent chat messages for the authenticated user's session and return them as a serialized history payload.
    """
    rows = await load_session_history(db, current_user.id, session_id, limit = 50)

    return {
        "session_id": session_id,
        "messages": [
            {
                "id": r.id,
                "role": r.role,
                "content": r.content,
                "meta": r.meta,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@router.delete("/history/{session_id}")
async def clear_chat_history(session_id: str, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    """
        Delete all chat messages for the authenticated user's specified session, commit the change, and return a cleared status payload.
    """
    await db.execute(delete(ChatMessage).where(ChatMessage.user_id == current_user.id, ChatMessage.session_id == session_id))
    await db.commit()

    return {"status": "cleared", "session_id": session_id}


@router.post("/transcribe")
async def transcribe_voice(request: Request, current_user: User = Depends(get_current_user)) -> dict[str, str]:
    """
        Transcribe recorded browser audio bytes into text using Groq's Whisper model (supports English and Hinglish).
    """
    settings = get_settings()

    if not settings.llm_api_key:
        raise HTTPException(status_code = status.HTTP_500_INTERNAL_SERVER_ERROR, detail = "LLM_API_KEY is not configured.")

    audio_bytes = await request.body()

    if not audio_bytes:
        raise HTTPException(status_code = status.HTTP_400_BAD_REQUEST, detail = "Empty audio recording.")

    content_type = (request.headers.get("content-type") or "audio/webm").split(";")[0].strip()
    ext = "ogg" if "ogg" in content_type else "mp4" if "mp4" in content_type else "webm"

    async with httpx.AsyncClient(timeout = 30.0) as client:
        resp = await client.post(
            f"{settings.llm_base_url.rstrip('/')}/audio/transcriptions",
            headers = {"Authorization": f"Bearer {settings.llm_api_key}"},
            data = {"model": "whisper-large-v3-turbo"},
            files = {"file": (f"voice.{ext}", audio_bytes, content_type)},
        )

    if resp.status_code != 200:
        raise HTTPException(status_code = status.HTTP_502_BAD_GATEWAY, detail = f"Transcription failed: {resp.text[:200]}")

    text = (resp.json().get("text") or "").strip()

    return {"text": text}
