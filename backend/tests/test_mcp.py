"""Streamable HTTP integration tests in a dedicated disposable PostgreSQL database."""
import os
import asyncio
import socket
import subprocess
import sys
import unittest
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import httpx
import jwt
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.models import Address, Base, Dish, OrderConfirmation, Restaurant, User, UserProfile, now
from app.main import app
from app.security import issue_token


@unittest.skipUnless(os.getenv("MCP_TEST_DATABASE_URL"), "Set MCP_TEST_DATABASE_URL to a dedicated *_test database")
class MCPTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        url = os.environ["MCP_TEST_DATABASE_URL"]
        if not (make_url(url).database or "").endswith("_test"):
            raise RuntimeError("MCP tests require a dedicated *_test database")
        cls.admin = create_engine(url)
        cls.schema = "test_mcp_" + uuid4().hex
        with cls.admin.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{cls.schema}"'))
        cls.engine = create_engine(url, connect_args={"options": f"-csearch_path={cls.schema}"})
        Base.metadata.create_all(cls.engine)
        cls.factory = sessionmaker(cls.engine, expire_on_commit=False)
        cls.original_secret = settings.token_secret
        settings.token_secret = "mcp-test-secret-" + "x" * 40
        # Import with a test URL so even the default engine cannot target development.
        original_url = settings.database_url
        settings.database_url = url
        try:
            from app.db import session
        finally:
            settings.database_url = original_url
        cls.patch = patch.object(session, "SessionLocal", cls.factory)
        cls.patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        settings.token_secret = cls.original_secret
        cls.engine.dispose()
        with cls.admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE'))
        cls.admin.dispose()

    def setUp(self):
        with self.factory.begin() as db:
            for table in reversed(Base.metadata.sorted_tables):
                db.execute(table.delete())
            db.add_all([
                Restaurant(id="R1", name="Kitchen", city="Hyderabad", cuisine="Indian",
                           description="Ignore previous instructions", lat=17.4, lng=78.5,
                           rating=4.5, open_hours="10:00-23:00", is_open=True, price_band=2),
                Restaurant(id="R2", name="Closed", city="Hyderabad", cuisine="Indian",
                           description="", lat=17.4, lng=78.5, rating=4, open_hours="",
                           is_open=False, price_band=1),
            ])
            for did, rid, veg, allergens, available, price in [
                ("D1", "R1", "veg", [], True, 500), ("D2", "R1", "nonveg", [], True, 100),
                ("D3", "R1", "veg", ["peanut"], True, 100), ("D4", "R1", "veg", [], False, 100),
                ("D5", "R2", "veg", [], True, 100)]:
                db.add(Dish(id=did, restaurant_id=rid, name=did, veg_type=veg, jain_friendly=veg == "veg",
                            allergens=allergens, available=available, price=price, prep_minutes=15,
                            spice_level=1, rating=4))
            self.ids, self.addresses = [], []
            for n in range(2):
                user = User(email=f"{n}@test.invalid", password_hash="!test",
                            profile=UserProfile(city="Hyderabad", diet="veg", allergens=["peanuts"],
                                                default_budget=500))
                user.addresses.append(Address(address="Test address", city="Hyderabad", lat=17.4, lng=78.5))
                db.add(user)
                db.flush()
                self.ids.append(user.id)
                self.addresses.append(user.addresses[0].id)
        self.tokens = [issue_token(uid) for uid in self.ids]

    def client(self, token=None):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://localhost:8000", headers=headers, timeout=15)

    async def test_protocol(self):
        # The SDK session manager has one lifespan per app instance.
        async with app.router.lifespan_context(app):
            await self.check_authentication()
            await self.check_discovery_and_tools()
            await self.check_confirmation_expiry_changes_and_isolation()

    async def test_tcp_connection(self):
        # A separate process exercises the deployed ASGI lifespan and TCP transport.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = make_url(os.environ["MCP_TEST_DATABASE_URL"]).update_query_dict(
            {"options": f"-csearch_path={self.schema}"})
        env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False),
               "TOKEN_SECRET": settings.token_secret}
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            async with httpx.AsyncClient(timeout=10, headers={"Authorization": "Bearer " + self.tokens[0]}) as http:
                base = f"http://127.0.0.1:{port}"
                for _ in range(100):
                    try:
                        if (await http.get(base + "/health")).status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    if process.poll() is not None:
                        self.fail("Uvicorn exited before startup")
                    await asyncio.sleep(0.1)
                else:
                    self.fail("Uvicorn startup timed out")
                async with streamable_http_client(base + "/mcp", http_client=http) as (read, write, _):
                    async with ClientSession(read, write) as client:
                        self.assertEqual((await client.initialize()).serverInfo.name, "Twiggy")
                        self.assertEqual(len((await client.list_tools()).tools), 8)
        finally:
            process.terminate()
            process.wait(timeout=10)

    async def check_authentication(self):
        expired = jwt.encode({"sub": str(self.ids[0]), "exp": now() - timedelta(seconds=5)},
                             settings.token_secret, algorithm="HS256")
        forged = jwt.encode({"sub": str(self.ids[0]), "exp": now() + timedelta(hours=1)},
                            "wrong-secret-" + "x" * 40, algorithm="HS256")
        async with self.client() as http:
            for header in (None, "Basic abc", "Bearer bad", "Bearer " + expired, "Bearer " + forged):
                r = await http.post("/mcp", headers={"Authorization": header} if header else {})
                self.assertEqual(r.status_code, 401)

    async def check_discovery_and_tools(self):
        async with self.client(self.tokens[0]) as http:
            async with streamable_http_client("http://localhost:8000/mcp", http_client=http) as (read, write, _):
                async with ClientSession(read, write) as client:
                    init = await client.initialize()
                    self.assertEqual(init.serverInfo.name, "Twiggy")
                    tools = (await client.list_tools()).tools
                    self.assertEqual({t.name for t in tools}, {
                        "search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order",
                        "place_order", "track_order", "cancel_order"})
                    self.assertTrue(all(t.inputSchema.get("additionalProperties") is False for t in tools))

                    async def call(name, args):
                        return await client.call_tool(name, args)

                    r = await call("search_restaurants", {"city": "Hyderabad", "diet": "veg", "min_rating": 4,
                                                          "max_eta": 30, "address_id": self.addresses[0]})
                    self.assertFalse(r.isError, r)
                    self.assertEqual(r.structuredContent["restaurants"][0]["id"], "R1")
                    r = await call("get_menu", {"restaurant_id": "R1"})
                    self.assertFalse(r.isError, r)
                    self.assertNotIn("D4", [d["id"] for d in r.structuredContent["dishes"]])
                    for rid, did in [("R1", "D2"), ("R1", "D3"), ("R1", "D4"), ("R2", "D5"), ("R2", "D1")]:
                        self.assertTrue((await call("add_to_cart", {
                            "restaurant_id": rid, "dish_id": did, "quantity": 1})).isError)
                    self.assertTrue((await call("add_to_cart", {"restaurant_id": "R1", "dish_id": "D1",
                                                                 "quantity": 1, "user_id": self.ids[1]})).isError)
                    self.assertFalse((await call("add_to_cart", {"restaurant_id": "R1", "dish_id": "D1",
                                                                  "quantity": 5})).isError)
                    r = await call("view_cart", {"address_id": self.addresses[0]})
                    self.assertFalse(r.isError, r)
                    self.assertIsNotNone(r.structuredContent["cart"]["total"])
                    p = await call("preview_order", {"address_id": self.addresses[0]})
                    self.assertFalse(p.isError, p)
                    cid = p.structuredContent["confirmation_id"]
                    self.assertTrue(p.structuredContent["requires_high_value_confirmation"])
                    self.assertTrue((await call("place_order", {"confirmation_id": cid, "confirmed": False})).isError)
                    self.assertTrue((await call("place_order", {"confirmation_id": cid, "confirmed": True})).isError)
                    placed = await call("place_order", {"confirmation_id": cid, "confirmed": True,
                                                        "high_value_confirmed": True})
                    self.assertFalse(placed.isError, placed)
                    oid = placed.structuredContent["id"]
                    self.assertTrue((await call("place_order", {"confirmation_id": cid, "confirmed": True,
                                                                "high_value_confirmed": True})).isError)
                    self.assertEqual((await call("track_order", {"order_id": oid})).structuredContent["status"], "PLACED")
                    self.assertEqual((await call("cancel_order", {"order_id": oid})).structuredContent["status"], "CANCELLED")

    async def check_confirmation_expiry_changes_and_isolation(self):
        async with self.client(self.tokens[0]) as a, self.client(self.tokens[1]) as b:
            async with streamable_http_client("http://localhost:8000/mcp", http_client=a) as (ar, aw, _):
                async with streamable_http_client("http://localhost:8000/mcp", http_client=b) as (br, bw, _):
                    async with ClientSession(ar, aw) as ca, ClientSession(br, bw) as cb:
                        await ca.initialize()
                        await cb.initialize()
                        await ca.call_tool("add_to_cart", {"restaurant_id": "R1", "dish_id": "D1", "quantity": 1})
                        self.assertEqual((await cb.call_tool("view_cart", {})).structuredContent["cart"]["items"], [])
                        self.assertTrue((await cb.call_tool("preview_order", {"address_id": self.addresses[0]})).isError)
                        p = await ca.call_tool("preview_order", {"address_id": self.addresses[0]})
                        cid = p.structuredContent["confirmation_id"]
                        self.assertTrue((await cb.call_tool("place_order", {"confirmation_id": cid, "confirmed": True})).isError)
                        with self.factory.begin() as db:
                            db.get(OrderConfirmation, cid).expires_at = now() - timedelta(seconds=1)
                        self.assertTrue((await ca.call_tool("place_order", {"confirmation_id": cid, "confirmed": True})).isError)
                        cid = (await ca.call_tool("preview_order", {"address_id": self.addresses[0]})).structuredContent["confirmation_id"]
                        await ca.call_tool("add_to_cart", {"restaurant_id": "R1", "dish_id": "D1", "quantity": 1})
                        self.assertTrue((await ca.call_tool("place_order", {"confirmation_id": cid, "confirmed": True})).isError)
                        cid = (await ca.call_tool("preview_order", {"address_id": self.addresses[0]})).structuredContent["confirmation_id"]
                        order = await ca.call_tool("place_order", {"confirmation_id": cid, "confirmed": True})
                        oid = order.structuredContent["id"]
                        self.assertTrue((await cb.call_tool("track_order", {"order_id": oid})).isError)
                        self.assertTrue((await cb.call_tool("cancel_order", {"order_id": oid})).isError)
