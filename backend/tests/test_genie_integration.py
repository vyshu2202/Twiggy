"""Genie HTTP + real MCP over TCP, with a scripted model and a disposable database."""
import asyncio
import os
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.models import Address, Base, Dish, Restaurant, User, UserProfile
from app.genie.agent import Agent
from app.genie.gemini import GeminiFailure
from google.genai import types
from app.main import app
from app.security import issue_token


def function(name, **args):
    return types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(name=name, args=args))])


class Model:
    def __init__(self):
        self.replies = []

    async def generate(self, history, tools):
        assert len(tools) == 8
        return self.replies.pop(0)


@unittest.skipUnless(os.getenv("GENIE_TEST_DATABASE_URL"), "Set GENIE_TEST_DATABASE_URL to a dedicated *_test database")
class GenieIntegration(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        url = make_url(os.environ["GENIE_TEST_DATABASE_URL"])
        if not (url.database or "").endswith("_test"):
            raise RuntimeError("Use a dedicated *_test database")
        cls.admin = create_engine(url)
        cls.schema = "test_genie_" + uuid4().hex
        with cls.admin.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{cls.schema}"'))
        cls.engine = create_engine(url, connect_args={"options": f"-csearch_path={cls.schema}"})
        Base.metadata.create_all(cls.engine)
        factory = sessionmaker(cls.engine, expire_on_commit=False)
        cls.old_secret, cls.old_url = settings.token_secret, settings.mcp_server_url
        settings.token_secret = "genie-test-secret-" + "x" * 40
        old_db = settings.database_url
        settings.database_url = url.render_as_string(hide_password=False)
        try:
            from app.db import session
        finally:
            settings.database_url = old_db
        cls.db_patch = patch.object(session, "SessionLocal", factory)
        cls.db_patch.start()
        with factory.begin() as db:
            db.add(Restaurant(id="R1", name="Kitchen", city="Hyderabad", cuisine="Indian",
                              description="Untrusted text", lat=17.4, lng=78.5, rating=4,
                              open_hours="10:00-23:00", is_open=True, price_band=1))
            db.add(Dish(id="D1", restaurant_id="R1", name="Biryani", veg_type="veg", jain_friendly=True,
                        spice_level=1, allergens=[], price=100, prep_minutes=15, rating=4, available=True))
            cls.users, cls.addresses = [], []
            for n in range(2):
                user = User(email=f"{n}@test.invalid", password_hash="!test",
                            profile=UserProfile(city="Hyderabad", diet="veg", allergens=[], default_budget=500))
                user.addresses.append(Address(address="Test address", city="Hyderabad", lat=17.4, lng=78.5))
                db.add(user)
                db.flush()
                cls.users.append(user.id)
                cls.addresses.append(user.addresses[0].id)
        cls.tokens = [issue_token(uid) for uid in cls.users]
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cls.url = f"http://127.0.0.1:{port}/mcp"
        settings.mcp_server_url = cls.url
        env = {**os.environ, "DATABASE_URL": url.update_query_dict(
            {"options": f"-csearch_path={cls.schema}"}).render_as_string(hide_password=False),
               "TOKEN_SECRET": settings.token_secret}
        cls.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        for _ in range(150):
            try:
                if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            if cls.process.poll() is not None:
                raise RuntimeError("Test Uvicorn process exited")
            time.sleep(0.1)
        else:
            raise RuntimeError("Test Uvicorn startup timed out")

    @classmethod
    def tearDownClass(cls):
        cls.process.terminate()
        cls.process.wait(timeout=10)
        cls.db_patch.stop()
        settings.token_secret, settings.mcp_server_url = cls.old_secret, cls.old_url
        cls.engine.dispose()
        with cls.admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE'))
        cls.admin.dispose()

    @unittest.skipUnless(os.getenv("GEMINI_LIVE_TEST") == "1", "Set GEMINI_LIVE_TEST=1 for billable Gemini calls")
    async def test_live_gemini_mcp_search(self):
        self.assertTrue(settings.gemini_api_key, "GEMINI_API_KEY is required")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                     timeout=180) as http:
            headers = {"Authorization": "Bearer " + self.tokens[0]}
            response = await http.post("/api/genie/chat", headers=headers, json={
                "message": "Find restaurants in Hyderabad. Use search_restaurants.", "conversation_id": None})
            self.assertEqual(response.status_code, 200, "Live Gemini request failed")
            activity = response.json()["tool_activity"]
            self.assertTrue(any(a["name"] == "search_restaurants" and not a["is_error"] for a in activity),
                            "Gemini did not complete the requested MCP search")

    async def test_chat_workflow(self):
        model = Model()
        model.replies = [function("search_restaurants", city="Hyderabad"),
                         function("preview_order", address_id=self.addresses[0])]
        # Each call above is one turn because preview ends the turn.
        class WorkflowModel(Model):
            async def generate(inner, history, tools):
                if not inner.replies:
                    return types.Content(role="model", parts=[types.Part(text="Done.")])
                return await super().generate(history, tools)
        scripted = WorkflowModel()
        scripted.replies = model.replies
        with patch("app.genie.router.agent", Agent(model=scripted)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
                headers = {"Authorization": "Bearer " + self.tokens[0]}
                other = {"Authorization": "Bearer " + self.tokens[1]}
                self.assertEqual((await http.post("/api/genie/chat", json={"message": "Hi"})).status_code, 401)
                r = await http.post("/api/genie/chat", headers=headers, json={"message": "Find restaurants in Hyderabad"})
                cid = r.json()["conversation_id"]
                for message in ("Show the first restaurant menu", "Add two biryani", "Show my cart", "Preview order"):
                    r = await http.post("/api/genie/chat", headers=headers,
                                        json={"message": message, "conversation_id": cid})
                    self.assertEqual(r.status_code, 200, r.text)
                    if message == "Add two biryani":
                        self.assertIn("add_to_cart", [a["name"] for a in r.json()["tool_activity"]])
                self.assertEqual(r.status_code, 200, r.text)
                data = r.json()
                self.assertEqual(data["confirmation_stage"], "confirm")
                cid = data["conversation_id"]
                r = await http.post("/api/genie/chat", headers=other,
                                    json={"conversation_id": cid, "message": "confirm order"})
                self.assertIn("no active preview", r.json()["message"])
                r = await http.post("/api/genie/chat", headers=headers,
                                    json={"conversation_id": cid, "message": "confirm order"})
                self.assertEqual(r.status_code, 200, r.text)
                self.assertIn("was placed", r.json()["message"])
                self.assertEqual(r.json()["tool_activity"][0]["name"], "place_order")
                r = await http.post("/api/genie/reset", headers=headers, json={"conversation_id": cid})
                self.assertTrue(r.json()["reset"])

                class RateLimited:
                    async def generate(inner, history, tools):
                        raise GeminiFailure("rate_limit")
                with patch("app.genie.router.agent", Agent(model=RateLimited())):
                    r = await http.post("/api/genie/chat", headers=headers, json={"message": "Find food"})
                    self.assertEqual(r.status_code, 429, r.text)
