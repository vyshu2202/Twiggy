"""Integration tests in a randomly named PostgreSQL schema."""
import os
import unittest
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.commerce.pricing import delivery_quote
from app.commerce.simulator import tick
from app.config import settings
from app.db.dependencies import get_db
from app.db.models import Address, Base, Dish, OrderConfirmation, Restaurant, User, UserProfile, now
from app.main import app


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Set TEST_DATABASE_URL to a disposable PostgreSQL database")
class CommerceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = create_engine(os.environ["TEST_DATABASE_URL"])
        cls.schema = "test_commerce_" + uuid4().hex
        with cls.admin.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{cls.schema}"'))
        cls.engine = create_engine(os.environ["TEST_DATABASE_URL"],
                                   connect_args={"options": f"-csearch_path={cls.schema}"})
        try:
            Base.metadata.create_all(cls.engine)
        except Exception:
            cls.tearDownClass()
            raise
        cls.factory = sessionmaker(cls.engine, expire_on_commit=False)
        cls.secret = settings.token_secret
        cls.env = settings.app_env
        settings.token_secret = "test-secret-only-" + "x" * 32
        settings.app_env = "test"

        def test_db():
            with cls.factory.begin() as db:
                yield db
        app.dependency_overrides[get_db] = test_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.pop(get_db, None)
        if hasattr(cls, "secret"):
            settings.token_secret, settings.app_env = cls.secret, cls.env
        cls.engine.dispose()
        with cls.admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE'))
        cls.admin.dispose()

    def setUp(self):
        with self.factory.begin() as db:
            for table in reversed(Base.metadata.sorted_tables):
                db.execute(table.delete())
            restaurant = Restaurant(id="R1", name="Test Kitchen", city="Hyderabad", cuisine="Indian",
                                    description="Untrusted data", lat=17.4, lng=78.5, rating=4.5,
                                    open_hours="10:00-23:00", is_open=True, price_band=2)
            closed = Restaurant(id="R2", name="Closed Kitchen", city="Hyderabad", cuisine="Chinese",
                                description="", lat=17.4, lng=78.5, rating=4, open_hours="", is_open=False,
                                price_band=1)
            db.add_all([restaurant, closed])
            for id_, parent, veg, jain, allergens, price, available in [
                ("D1", "R1", "veg", True, [], 500, True),
                ("D2", "R1", "egg", False, ["egg"], 300, True),
                ("D3", "R1", "nonveg", False, ["peanut"], 400, True),
                ("D4", "R1", "veg", False, ["dairy"], 200, True),
                ("D5", "R1", "veg", True, [], 100, False),
                ("D6", "R2", "veg", True, [], 100, True),
            ]:
                db.add(Dish(id=id_, restaurant_id=parent, name=id_, veg_type=veg, jain_friendly=jain,
                            allergens=allergens, price=price, prep_minutes=15, spice_level=1,
                            rating=4, available=available))
            self.users = []
            self.addresses = []
            for n, diet, allergens in [(1, "veg", ["dairy"]), (2, "eggetarian", []),
                                        (3, "jain", []), (4, "nonveg", ["peanuts"])]:
                user = User(email=f"{n}@test.invalid", password_hash="test",
                            profile=UserProfile(city="Hyderabad", diet=diet, allergens=allergens,
                                                default_budget=500))
                user.addresses.append(Address(address="Test address", city="Hyderabad", lat=17.4, lng=78.5))
                db.add(user)
                db.flush()
                self.users.append(user.id)
                self.addresses.append(user.addresses[0].id)

    def headers(self, n=0):
        token = jwt.encode({"sub": str(self.users[n]), "exp": now() + timedelta(hours=1)},
                           settings.token_secret, algorithm="HS256")
        return {"Authorization": f"Bearer {token}"}

    def add(self, dish="D1", qty=1, user=0):
        return self.client.post("/api/cart/items", json={"dish_id": dish, "quantity": qty},
                                headers=self.headers(user))

    def preview(self, user=0):
        return self.client.post("/api/orders/preview", json={"address_id": self.addresses[user]},
                                headers=self.headers(user))

    def place(self, id_, user=0, **kw):
        return self.client.post("/api/orders", json={"confirmation_id": id_, "confirmed": True, **kw},
                                headers=self.headers(user))

    def test_search_menu_and_filters(self):
        response = self.client.get("/api/restaurants", params={"city": "Hyderabad", "cuisine": "Indian",
            "diet": "jain", "budget": 600, "rating": 4, "max_eta": 20, "lat": 17.4, "lng": 78.5})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([r["id"] for r in response.json()], ["R1"])
        self.assertEqual(response.json()[0]["eta_minutes"], 20)
        self.assertEqual(self.client.get("/api/restaurants", params={"city": "Hyderabad", "max_eta": 20}).status_code, 422)
        self.assertFalse(self.client.get("/api/restaurants/R2").json()["is_open"])
        self.assertNotIn("D5", [d["id"] for d in self.client.get("/api/restaurants/R1/menu").json()])
        self.assertEqual(self.client.get("/api/restaurants/nope/menu").status_code, 404)

    def test_cart_restrictions_and_isolation(self):
        self.assertEqual(self.client.get("/api/cart").status_code, 401)
        self.assertEqual(self.add().status_code, 200)
        self.assertEqual(self.add("D4").status_code, 422)
        self.assertEqual(self.add("D2").status_code, 422)
        self.assertEqual(self.add("D5").status_code, 409)
        self.assertEqual(self.add("D6").status_code, 409)
        self.assertEqual(self.add("D3", user=3).status_code, 422)
        self.assertEqual(self.add("D2", user=1).status_code, 200)
        self.assertEqual(self.add("D2", user=2).status_code, 422)
        self.assertEqual(self.add("D3", user=3).status_code, 422)
        self.assertEqual(self.add("D1", qty=2).status_code, 200)
        r = self.client.patch("/api/cart/items/D1", json={"quantity": 4}, headers=self.headers())
        self.assertEqual(r.json()["subtotal"], "2000.00")
        self.assertEqual(self.client.delete("/api/cart/items/D1", headers=self.headers()).status_code, 200)
        self.assertEqual(self.client.get("/api/cart", headers=self.headers(1)).json()["items"][0]["dish_id"], "D2")

    def test_closed_and_mixed_restaurants(self):
        self.assertEqual(self.add("D6").status_code, 409)
        with self.factory.begin() as db:
            db.get(Restaurant, "R2").is_open = True
        self.assertEqual(self.add().status_code, 200)
        self.assertEqual(self.add("D6").status_code, 409)

    def test_quote_pricing_and_eta(self):
        self.add(qty=2)
        r = self.preview()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["cart"]["delivery_fee"], "25.00")
        self.assertEqual(r.json()["cart"]["total"], "1025.00")
        self.assertEqual(r.json()["cart"]["eta_minutes"], 20)
        with self.factory() as db:
            rest = db.get(Restaurant, "R1")
            fee, total, eta = delivery_quote(Decimal(500), 15, rest, 17.5, 78.5)
            self.assertGreater(fee, 25)
            self.assertEqual(total, fee + 500)
            self.assertGreater(eta, 20)

    def test_confirmation_ownership_reuse_and_cancel(self):
        self.add()
        cid = self.preview().json()["confirmation_id"]
        self.assertEqual(self.place("invalid").status_code, 404)
        self.assertEqual(self.place(cid, user=1).status_code, 404)
        self.assertEqual(self.place(cid, confirmed=False).status_code, 422)
        placed = self.place(cid)
        self.assertEqual(placed.status_code, 201, placed.text)
        oid = placed.json()["id"]
        self.assertEqual(self.place(cid).status_code, 409)
        self.assertEqual(self.client.get(f"/api/orders/{oid}", headers=self.headers(1)).status_code, 404)
        self.assertEqual(self.client.post(f"/api/orders/{oid}/cancel", headers=self.headers()).json()["status"], "CANCELLED")
        self.assertEqual(self.client.post(f"/api/orders/{oid}/advance", headers=self.headers()).status_code, 409)

    def test_expiry_and_cart_change(self):
        self.add()
        cid = self.preview().json()["confirmation_id"]
        with self.factory.begin() as db:
            db.get(OrderConfirmation, cid).expires_at = now() - timedelta(seconds=1)
        self.assertEqual(self.place(cid).status_code, 409)
        cid = self.preview().json()["confirmation_id"]
        self.add()
        self.client.patch("/api/cart/items/D1", json={"quantity": 1}, headers=self.headers())
        self.assertEqual(self.place(cid).status_code, 409)

    def test_high_value_and_simulator(self):
        self.add(qty=5)
        p = self.preview().json()
        self.assertTrue(p["requires_high_value_confirmation"])
        self.assertEqual(self.place(p["confirmation_id"]).status_code, 422)
        r = self.place(p["confirmation_id"], high_value_confirmed=True)
        self.assertEqual(r.status_code, 201, r.text)
        oid = r.json()["id"]
        for status in ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]:
            r = self.client.post(f"/api/orders/{oid}/advance", headers=self.headers())
            self.assertEqual(r.json()["status"], status)
            self.assertEqual(self.client.get(f"/api/orders/{oid}", headers=self.headers()).json()["status"], status)
        self.assertEqual(self.client.post(f"/api/orders/{oid}/advance", headers=self.headers()).status_code, 409)
        self.assertEqual(self.client.post(f"/api/orders/{oid}/cancel", headers=self.headers()).status_code, 409)

    def test_address_ownership_and_invalid_token(self):
        self.add()
        self.assertEqual(self.client.post("/api/orders/preview", json={"address_id": self.addresses[1]},
                                         headers=self.headers()).status_code, 404)
        self.assertEqual(self.client.get("/api/cart", headers={"Authorization": "Bearer bad"}).status_code, 401)

    def test_simulator_tick_and_price_change(self):
        self.add()
        cid = self.preview().json()["confirmation_id"]
        with self.factory.begin() as db:
            db.get(Dish, "D1").price = 600
        self.assertEqual(self.place(cid).status_code, 409)
        cid = self.preview().json()["confirmation_id"]
        oid = self.place(cid).json()["id"]
        self.assertEqual(tick(self.factory), 1)
        self.assertEqual(self.client.get(f"/api/orders/{oid}", headers=self.headers()).json()["status"], "ACCEPTED")
