import asyncio
import json
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.genie.agent import Agent, event_sink
from app.genie.context import FoodContext
from app.genie.identity import Identity, genie_identity
from app.genie.schemas import ChatRequest, ChatResponse, ResetRequest
from app.genie.sessions import conversations

router = APIRouter(prefix="/api/genie", tags=["genie"])
agent = Agent()


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, identity: Identity = Depends(genie_identity)):
    conversation_id = body.conversation_id or uuid4()
    state = conversations.acquire(identity.user_id, conversation_id)
    try:
        async with state.lock:
            result = await agent.respond(state, identity, body.message)
            return {"conversation_id": conversation_id, **result}
    finally:
        conversations.release(state)


@router.post("/chat/stream")
async def chat_stream(body: ChatRequest, identity: Identity = Depends(genie_identity)):
    """Stream live tool events and reply chunks over Server-Sent Events."""
    conversation_id = body.conversation_id or uuid4()
    state = conversations.acquire(identity.user_id, conversation_id)

    async def events():
        queue: asyncio.Queue = asyncio.Queue()

        def emit(event):
            queue.put_nowait(event)

        async def run_agent():
            token = event_sink.set(emit)
            try:
                async with state.lock:
                    result = await agent.respond(state, identity, body.message)
                # Stream the verified reply smoothly in small chunks after guardrails finish.
                reply = result["message"]
                words = reply.split(" ")
                chunk_size = 4
                for idx in range(0, len(words), chunk_size):
                    piece = " ".join(words[idx:idx + chunk_size])
                    if idx + chunk_size < len(words):
                        piece += " "
                    await queue.put({"type": "delta", "text": piece})
                    await asyncio.sleep(0.01)
                await queue.put({"type": "done", "conversation_id": str(conversation_id), **result})
            except HTTPException as exc:
                await queue.put({"type": "error", "status": exc.status_code, "detail": str(exc.detail)})
            except Exception:
                await queue.put({"type": "error", "status": 500, "detail": "Unable to complete request. Please try again."})
            finally:
                event_sink.reset(token)
                conversations.release(state)
                await queue.put(None)

        task = asyncio.create_task(run_agent())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/reset")
async def reset(body: ResetRequest, identity: Identity = Depends(genie_identity)):
    state = conversations.acquire(identity.user_id, body.conversation_id)
    try:
        async with state.lock:
            state.turns.clear()
            state.pending = None
            state.food = FoodContext()
    finally:
        conversations.release(state)
    return {"conversation_id": body.conversation_id, "reset": True}
