"""Bounded, process-local conversation state. Keys always include the verified user."""
import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from uuid import UUID

from fastapi import HTTPException

from app.config import settings
from app.genie.context import FoodContext


@dataclass
class Conversation:
    turns: list = field(default_factory=list)
    food: FoodContext = field(default_factory=FoodContext)
    pending: dict | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    touched: float = field(default_factory=time.monotonic)
    leases: int = 0


class Conversations:
    def __init__(self):
        self.entries = OrderedDict()

    def acquire(self, user_id: int, conversation_id: UUID):
        now = time.monotonic()
        ttl = max(1, settings.genie_session_ttl_seconds)
        for key, value in list(self.entries.items()):
            if not value.leases and now - value.touched > ttl:
                del self.entries[key]
        key = (user_id, conversation_id)
        if key not in self.entries:
            if len(self.entries) >= max(1, settings.genie_max_sessions):
                victim = next((k for k, v in self.entries.items() if not v.leases), None)
                if victim is None:
                    raise HTTPException(503, "Genie is busy. Please try again.")
                del self.entries[victim]
            self.entries[key] = Conversation()
        value = self.entries[key]
        value.leases += 1
        value.touched = now
        self.entries.move_to_end(key)
        return value

    def release(self, value):
        value.leases -= 1
        value.touched = time.monotonic()


conversations = Conversations()
