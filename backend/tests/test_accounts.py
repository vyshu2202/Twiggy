"""Account and ownership tests. Requires a dedicated PostgreSQL test database."""
import os
import unittest
from datetime import timedelta
from uuid import uuid4

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.dependencies import get_db
from app.db.models import Base, Dish, Restaurant, now
from app.main import app


@unittest.skipUnless(os.getenv("AUTH_TEST_DATABASE_URL"), "Set AUTH_TEST_DATABASE_URL to a dedicated *_test database")
class AccountsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        url = os.environ["AUTH_TEST_DATABASE_URL"]
        if not (make_url(url).database or "").endswith("_test"):
            raise RuntimeError("Use a dedicated database whose name ends in _test")
        cls.admin = create_engine(url)
        cls.schema = "test_accounts_" + uuid4().hex
        with cls.admin.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{cls.schema}"'))
        cls.engine = create_engine(url, connect_args={"options": f"-csearch_path={cls.schema}"})
        try:
            Base.metadata.create_all(cls.engine)
        except Exception:
            cls.tearDownClass()
            raise
        cls.factory = sessionmaker(cls.engine, expire_on_commit=False)
        cls.secret = settings.token_secret
        settings.token_secret = "isolated-account-test-secret-" + "x" * 32

        def test_db():
            with cls.factory.begin() as db:
                yield db
        app.dependency_overrides[get_db] = test_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.pop(get_db, None)
        if hasattr(cls, "secret"):
            settings.token_secret = cls.secret
        cls.engine.dispose()
        with cls.admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE'))
        cls.admin.dispose()

    def signup(self, diet="veg"):
        email = f"{uuid4().hex}@example.com"
        body = {"email": email, "password": "safe-test-password",
                "profile": {"city": "Hyderabad", "diet": diet, "allergens": ["peanuts"],
                            "default_budget": 500}}
        r = self.client.post("/api/auth/signup", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        return {"Authorization": "Bearer " + r.json()["token"]}, body

    def test_signup_login_and_profile(self):
        headers, body = self.signup()
        me = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(me.status_code, 200, me.text)
        self.assertNotIn("password_hash", me.json())
        self.assertEqual(me.json()["email"], body["email"])
        self.assertEqual(self.client.post("/api/auth/signup", json=body).status_code, 409)
        self.assertEqual(self.client.post("/api/auth/login", json={
            "email": body["email"], "password": "wrong"}).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login", json={
            "email": body["email"].upper(), "password": body["password"]}).status_code, 200)
        updated = self.client.patch("/api/profile", json={"diet": "jain", "default_budget": 750}, headers=headers)
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(self.client.get("/api/profile", headers=headers).json()["diet"], "jain")
        self.assertEqual(self.client.patch("/api/profile", json={"diet": None}, headers=headers).status_code, 422)
        self.assertEqual(self.client.patch("/api/profile", json={"city": "   "}, headers=headers).status_code, 422)
        invalid = self.client.post("/api/auth/signup", json={"email": body["email"], "password": "abcde"})
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn("abcde", invalid.text)

    def test_address_coordinate_precision_and_validation(self):
        headers, _ = self.signup()
        address = {"address": "Test address", "city": "Hyderabad", "lat": 17.385044123, "lng": 78.486671987}
        created = self.client.post("/api/profile/addresses", headers=headers, json=address)
        self.assertEqual(created.status_code, 201, created.text)
        aid = created.json()["id"]
        self.assertEqual(created.json()["lat"], "17.385044")
        updated = self.client.put(f"/api/profile/addresses/{aid}", headers=headers,
                                  json={**address, "lat": 17.385045678})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["lat"], "17.385046")
        for invalid in ({"lat": 91, "lng": 78}, {"lat": 17, "lng": None}):
            response = self.client.put(f"/api/profile/addresses/{aid}", headers=headers, json={**address, **invalid})
            self.assertEqual(response.status_code, 422)

    def test_evaluation_fresh_users_and_commerce(self):
        for diet in ("veg", "nonveg", "Jain", "eggetarian"):
            body = {"diet": diet, "allergens": ["peanuts"], "city": "Hyderabad", "budget": 500}
            ids = []
            for _ in range(2):
                r = self.client.post("/api/eval/token", json=body)
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(set(r.json()), {"token"})
                headers = {"Authorization": "Bearer " + r.json()["token"]}
                me = self.client.get("/api/auth/me", headers=headers).json()
                ids.append(me["id"])
                self.assertEqual(me["profile"]["diet"], diet.lower())
                self.assertEqual(self.client.get("/api/cart", headers=headers).status_code, 200)
                self.assertEqual(self.client.post("/api/auth/login", json={
                    "email": me["email"], "password": "anything"}).status_code, 401)
            self.assertNotEqual(*ids)
        self.assertEqual(self.client.post("/api/eval/token", json={
            "diet": "unknown", "allergens": [], "city": "Hyderabad", "budget": 500}).status_code, 422)

    def test_invalid_and_expired_tokens(self):
        headers, _ = self.signup()
        user_id = self.client.get("/api/auth/me", headers=headers).json()["id"]
        expired = jwt.encode({"sub": str(user_id), "exp": now() - timedelta(seconds=10)},
                             settings.token_secret, algorithm="HS256")
        forged = jwt.encode({"sub": str(user_id), "exp": now() + timedelta(hours=1)},
                            "different-secret-" + "x" * 32, algorithm="HS256")
        for token in ("bad", expired, forged):
            self.assertEqual(self.client.get("/api/auth/me", headers={
                "Authorization": "Bearer " + token}).status_code, 401)
        self.assertEqual(self.client.get("/api/profile").status_code, 401)

    def test_cross_user_cart_address_order(self):
        a, _ = self.signup()
        b, _ = self.signup()
        address = {"address": "Test address", "city": "Hyderabad", "lat": 17.4, "lng": 78.5}
        r = self.client.post("/api/profile/addresses", headers=a, json=address)
        self.assertEqual(r.status_code, 201, r.text)
        aid = r.json()["id"]
        for method, body in (("get", None), ("put", address), ("delete", None)):
            response = getattr(self.client, method)(f"/api/profile/addresses/{aid}", headers=b,
                                                    **({"json": body} if body else {}))
            self.assertEqual(response.status_code, 404)
        with self.factory.begin() as db:
            rid = "R" + uuid4().hex[:20]
            did = "D" + uuid4().hex[:20]
            db.add(Restaurant(id=rid, name="Test", city="Hyderabad", cuisine="Indian", description="",
                              lat=17.4, lng=78.5, rating=4, open_hours="", is_open=True, price_band=1))
            db.add(Dish(id=did, restaurant_id=rid, name="Test dish", veg_type="veg", jain_friendly=True,
                        spice_level=1, allergens=[], price=100, prep_minutes=10, rating=4, available=True))
        r = self.client.post("/api/cart/items", headers=a, json={"dish_id": did, "quantity": 1})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.client.get("/api/cart", headers=b).json()["items"], [])
        self.assertEqual(self.client.delete(f"/api/cart/items/{did}", headers=b).status_code, 404)
        p = self.client.post("/api/orders/preview", headers=a, json={"address_id": aid})
        self.assertEqual(p.status_code, 200, p.text)
        cid = p.json()["confirmation_id"]
        self.assertEqual(self.client.post("/api/orders", headers=b, json={
            "confirmation_id": cid, "confirmed": True}).status_code, 404)
        order = self.client.post("/api/orders", headers=a, json={"confirmation_id": cid, "confirmed": True})
        self.assertEqual(order.status_code, 201, order.text)
        oid = order.json()["id"]
        self.assertEqual(self.client.get(f"/api/orders/{oid}", headers=b).status_code, 404)
        self.assertEqual(self.client.post(f"/api/orders/{oid}/cancel", headers=b).status_code, 404)
