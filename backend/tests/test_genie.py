import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from google.genai import types

from fastapi import HTTPException

from app.config import settings
from app.genie.agent import Agent
from app.genie.gemini import GeminiFailure
from app.genie.identity import Identity
from app.genie.mcp_client import MCPUnavailable, TwiggyMCP, connect_mcp
from app.genie.sessions import Conversation, Conversations
from app.mcp_server.server import mcp


def function(name, **args):
    return types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(name=name, args=args))])


def answer(text):
    return types.Content(role="model", parts=[types.Part(text=text)])


def identity(id_=1):
    return Identity(id_, "private-token", {"city": "Hyderabad", "diet": "veg", "allergens": [],
                                         "default_budget": "500"}, [{"id": 1, "city": "Hyderabad",
                                                                     "has_coordinates": True}])


class ScriptedModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.histories = []

    async def generate(self, history, tools):
        self.histories.append(list(history))
        response = self.replies.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FakeMCP:
    def __init__(self, high=False):
        self.tools = {t.name: t for t in mcp._tool_manager.list_tools()}
        self.calls = []
        self.high = high

    async def call(self, name, args):
        self.calls.append((name, args))
        if name == "search_restaurants":
            return {"restaurants": [{"id": "R1", "name": "Kitchen", "cuisine": "Indian", "rating": 4.5,
                                     "is_open": True}]}, False
        if name == "view_cart":
            return {"cart": {"items": [], "subtotal": 0, "total": 0}}, False
        if name == "get_menu":
            return {"restaurant": {"id": "R1", "name": "Kitchen", "is_open": True}, "dishes": [
                {"id": "D1", "restaurant_id": "R1", "name": "Biryani", "veg_type": "veg",
                 "jain_friendly": True, "allergens": ["milk"], "spice_level": 4,
                 "price": "100", "available": True}]}, False
        if name == "preview_order":
            return {"confirmation_id": "cid", "expires_at": (datetime.now(timezone.utc) +
                    timedelta(minutes=5)).isoformat(), "requires_high_value_confirmation": self.high,
                    "cart": {"items": [{"name": "Biryani", "quantity": 2, "line_total": 2400 if self.high else 200}],
                             "subtotal": 2400 if self.high else 200, "delivery_fee": 25,
                             "total": 2425 if self.high else 225, "eta_minutes": 30}}, False
        if name == "place_order":
            return {"id": 7, "total": 2425 if self.high else 225}, False
        return {"data": name}, False

    @asynccontextmanager
    async def connect(self, token):
        assert token == "private-token"
        yield self


class GenieTest(unittest.IsolatedAsyncioTestCase):
    async def test_multi_turn_tools_and_confirmation(self):
        fake = FakeMCP()
        model = ScriptedModel([
            function("search_restaurants", city="Hyderabad"),
            function("preview_order", address_id=1),
        ])
        agent, state = Agent(model, fake.connect), Conversation()
        for message in ("Find veg restaurants", "Show the first menu", "Add two biryanis", "Show cart"):
            await agent.respond(state, identity(), message)
        self.assertGreater(len(state.turns), 3)
        p = await agent.respond(state, identity(), "Place the order")
        self.assertEqual(p["confirmation_stage"], "confirm")
        self.assertIn("ETA 30", p["message"])
        self.assertEqual((await agent.respond(state, identity(), "yes"))["confirmation_stage"], "confirm")
        self.assertFalse(any(n == "place_order" for n, _ in fake.calls))
        placed = await agent.respond(state, identity(), "Yes, confirm")
        self.assertIn("Order 7", placed["message"])
        self.assertEqual(fake.calls[-1][1]["confirmation_id"], "cid")
        self.assertIn("no active preview", (await agent.respond(state, identity(), "confirm order"))["message"])

    async def test_high_value_and_changed_or_expired_preview(self):
        fake = FakeMCP(high=True)
        agent = Agent(ScriptedModel([function("preview_order", address_id=1)]), fake.connect)
        state = Conversation()
        await agent.respond(state, identity(), "Preview order")
        r = await agent.respond(state, identity(), "confirm order")
        self.assertEqual(r["confirmation_stage"], "high_value")
        self.assertFalse(any(n == "place_order" for n, _ in fake.calls))
        await agent.respond(state, identity(), "confirm high value order")
        self.assertTrue(fake.calls[-1][1]["high_value_confirmed"])
        state.pending = {"id": "old", "expires_at": "2000-01-01T00:00:00+00:00", "high": False, "stage": "confirm"}
        self.assertIn("expired", (await agent.respond(state, identity(), "confirm order"))["message"])
        state.pending = {"id": "old", "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat(),
                         "high": False, "stage": "confirm"}
        # An intervening message invalidates the preview.
        agent.model = ScriptedModel([answer("What would you like to change?")])
        await agent.respond(state, identity(), "Change my cart")
        self.assertIsNone(state.pending)

    async def test_model_cannot_place_and_cancel_without_request(self):
        fake = FakeMCP()
        model = ScriptedModel([function("place_order", confirmation_id="fake", confirmed=True),
                               function("cancel_order", order_id=1), answer("Please confirm.")])
        await Agent(model, fake.connect).respond(Conversation(), identity(), "What is my total?")
        self.assertEqual(fake.calls, [])

    async def test_rejected_placement_refreshes_preview(self):
        class ChangedCart(FakeMCP):
            async def call(self, name, args):
                if name == "place_order":
                    self.calls.append((name, args))
                    return {"error": "Cart changed"}, True
                return await super().call(name, args)
        fake = ChangedCart()
        state = Conversation()
        agent = Agent(ScriptedModel([function("preview_order", address_id=1)]), fake.connect)
        await agent.respond(state, identity(), "Preview")
        result = await agent.respond(state, identity(), "confirm order")
        self.assertEqual(result["confirmation_stage"], "confirm")
        self.assertEqual([a["name"] for a in result["tool_activity"]], ["place_order", "preview_order"])
        self.assertIn("fresh preview", result["message"])

    async def test_errors_and_partial_actions(self):
        fake = FakeMCP()
        agent = Agent(ScriptedModel([GeminiFailure("rate_limit")]), fake.connect)
        with self.assertRaises(HTTPException) as error:
            await agent.respond(Conversation(), identity(), "Find food")
        self.assertEqual(error.exception.status_code, 429)
        agent = Agent(ScriptedModel([function("add_to_cart", restaurant_id="R1", dish_id="D1", quantity=1),
                                     GeminiFailure("timeout")]), fake.connect)
        result = await agent.respond(Conversation(), identity(), "Add one biryani from Kitchen")
        self.assertEqual([a["name"] for a in result["tool_activity"]], ["get_menu", "add_to_cart"])
        self.assertIn("Review", result["message"])

        @asynccontextmanager
        async def unavailable(token):
            raise MCPUnavailable()
            yield
        with self.assertRaises(HTTPException) as error:
            await Agent(ScriptedModel([]), unavailable).respond(Conversation(), identity(), "Find food")
        self.assertEqual(error.exception.status_code, 503)

    async def test_mcp_schema_validation_and_session_keys(self):
        tool = next(t for t in mcp._tool_manager.list_tools() if t.name == "add_to_cart")
        session = MagicMock()
        client = TwiggyMCP(session, {"add_to_cart": SimpleNamespace(inputSchema=tool.parameters)})
        result, failed = await client.call("add_to_cart", {"restaurant_id": "R1", "dish_id": "D1", "quantity": 0})
        self.assertTrue(failed)
        session.call_tool.assert_not_called()
        sessions = Conversations()
        from uuid import uuid4
        cid = uuid4()
        a, b = sessions.acquire(1, cid), sessions.acquire(2, cid)
        a.turns.append(["private"])
        self.assertEqual(b.turns, [])
        sessions.release(a)
        sessions.release(b)

    async def test_real_mcp_connection_failure_is_sanitized(self):
        old = settings.mcp_server_url
        settings.mcp_server_url = "http://127.0.0.1:1/mcp"
        try:
            with self.assertRaises(MCPUnavailable):
                async with connect_mcp("private-token"):
                    self.fail("Connection unexpectedly succeeded")
        finally:
            settings.mcp_server_url = old
