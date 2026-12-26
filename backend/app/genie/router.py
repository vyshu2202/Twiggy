from uuid import uuid4

from fastapi import APIRouter, Depends

from app.genie.agent import Agent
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
