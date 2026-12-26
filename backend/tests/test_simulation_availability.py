"""Isolated in-memory tests for simulation seeding and commerce guardrails."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.commerce import service
from app.commerce.schemas import PlaceRequest
from app.db.importer import upsert
from app.db.models import Address, Base, Dish, OrderConfirmation, Restaurant, User, UserProfile
from app.db.simulation_availability import backfill


@compiles(JSONB, "sqlite")
def sqlite_jsonb(_type, _compiler, **_kwargs):
    return "JSON"


def restaurant(id_="R1", **changes):
    return dict(id=id_, name=id_, city="Hyderabad", cuisine="Indian", description="",
                lat=17.4, lng=78.5, rating=4, open_hours="", is_open=True, price_band=2) | changes


def dish(id_="D1", **changes):
    return dict(id=id_, restaurant_id="R1", name=id_, veg_type="veg", jain_friendly=True,
                spice_level=1, allergens=[], price=500, prep_minutes=15, rating=4) | changes


class SimulationAvailabilityTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False)
        upsert(self.db, Restaurant, [restaurant(), restaurant("R2", is_open=False)])
        self.db.flush()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_simulation_inserts_and_preserves_existing_values(self):
        upsert(self.db, Dish, [dish("D1"), dish("D2"), dish("D3")])
        self.db.get(Dish, "D2").available = False
        self.db.get(Dish, "D3").available = True
        self.db.flush()
        upsert(self.db, Dish, [dish("D1"), dish("D2", name="Updated"), dish("D3"), dish("D4")],
               simulation_mode=True)
        self.db.expire_all()
        self.assertIsNone(self.db.get(Dish, "D1").available)
        self.assertIs(self.db.get(Dish, "D2").available, False)
        self.assertEqual(self.db.get(Dish, "D2").name, "Updated")
        self.assertIs(self.db.get(Dish, "D3").available, True)
        self.assertIs(self.db.get(Dish, "D4").available, True)

    def test_backfill_is_opt_in_scoped_null_only_and_transactional(self):
        upsert(self.db, Dish, [dish("D1"), dish("D2"), dish("D3"), dish("D4"),
                               dish("D5", restaurant_id="R2")])
        self.db.get(Dish, "D2").available = False
        self.db.get(Dish, "D3").available = True
        self.db.commit()
        scope = [dish("D1"), dish("D2"), dish("D3"), dish("D5")]
        with self.assertRaises(ValueError):
            backfill(self.db, scope, simulation_mode=False, apply=True)
        self.assertEqual(backfill(self.db, scope, simulation_mode=True), 1)
        self.assertEqual(backfill(self.db, scope, simulation_mode=True, apply=True), 1)
        self.db.rollback()
        self.assertIsNone(self.db.get(Dish, "D1").available)
        self.assertEqual(backfill(self.db, scope, simulation_mode=True, apply=True), 1)
        self.db.commit()
        self.db.expire_all()
        self.assertIs(self.db.get(Dish, "D1").available, True)
        self.assertIs(self.db.get(Dish, "D2").available, False)
        self.assertIs(self.db.get(Dish, "D3").available, True)
        self.assertIsNone(self.db.get(Dish, "D4").available)
        self.assertIsNone(self.db.get(Dish, "D5").available)
        self.assertEqual(backfill(self.db, scope, simulation_mode=True, apply=True), 0)
        self.assertEqual(backfill(self.db, [dish("D5")], simulation_mode=True, apply=True), 0)

    def test_order_validation_remains_active(self):
        upsert(self.db, Dish, [dish("NULL"), dish("FALSE"), dish("CLOSED", restaurant_id="R2"),
                               dish("ALLERGEN", allergens=["peanuts"]), dish("MEAT", veg_type="nonveg"),
                               dish("OK")], simulation_mode=True)
        self.db.get(Dish, "NULL").available = None
        self.db.get(Dish, "FALSE").available = False
        user = User(email="test@example.invalid", password_hash="test",
                    profile=UserProfile(city="Hyderabad", diet="veg", allergens=["peanut"], default_budget=500),
                    addresses=[Address(address="Test", city="Hyderabad", lat=17.4, lng=78.5)])
        self.db.add(user)
        self.db.flush()
        for id_, status in [("NULL", 409), ("FALSE", 409), ("CLOSED", 409), ("ALLERGEN", 422), ("MEAT", 422)]:
            with self.subTest(id=id_), self.assertRaises(HTTPException) as error:
                service.add_item(self.db, user, id_, 1)
            self.assertEqual(error.exception.status_code, status)
        service.add_item(self.db, user, "OK", 5)
        # SQLite does not preserve timezone offsets; use a consistent clock for this test.
        with patch("app.commerce.service.now", side_effect=datetime.now):
            preview = service.preview(self.db, user, user.addresses[0].id)
            request = PlaceRequest(confirmation_id=preview["confirmation_id"], confirmed=True)
            with self.assertRaises(HTTPException) as error:
                service.place(self.db, user, request)
            self.assertEqual(error.exception.status_code, 422)
            self.db.get(Restaurant, "R1").is_open = False
            request.high_value_confirmed = True
            with self.assertRaises(HTTPException) as error:
                service.place(self.db, user, request)
            self.assertEqual(error.exception.status_code, 409)

    def test_placement_revalidates_availability_and_expiry(self):
        upsert(self.db, Dish, [dish()], simulation_mode=True)
        user = User(email="test@example.invalid", password_hash="test",
                    profile=UserProfile(city="Hyderabad", diet="veg", allergens=[], default_budget=500),
                    addresses=[Address(address="Test", city="Hyderabad", lat=17.4, lng=78.5)])
        self.db.add(user)
        self.db.flush()
        service.add_item(self.db, user, "D1", 1)
        with patch("app.commerce.service.now", side_effect=datetime.now):
            preview = service.preview(self.db, user, user.addresses[0].id)
            request = PlaceRequest(confirmation_id=preview["confirmation_id"], confirmed=True)
            self.db.get(Dish, "D1").available = False
            with self.assertRaises(HTTPException) as error:
                service.place(self.db, user, request)
            self.assertEqual(error.exception.status_code, 409)
            self.db.get(Dish, "D1").available = True
            self.db.get(OrderConfirmation, request.confirmation_id).expires_at = datetime.now() - timedelta(seconds=1)
            with self.assertRaises(HTTPException) as error:
                service.place(self.db, user, request)
            self.assertEqual(error.exception.status_code, 409)
