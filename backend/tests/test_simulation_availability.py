"""Isolated in-memory tests for simulation seeding and commerce guardrails."""
import getpass
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
from types import ModuleType
from unittest.mock import Mock, call, patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker

from app.commerce import service
from app.commerce.schemas import PlaceRequest
from app.db.importer import upsert
from app.db.models import Address, Base, Dish, OrderConfirmation, Restaurant, User, UserProfile
from app.db.simulation_availability import backfill, execute_backfill, main, validate_target, verify_connection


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

    def test_dry_run_and_failed_transaction_do_not_write(self):
        upsert(self.db, Dish, [dish()])
        self.db.commit()
        factory = sessionmaker(self.engine, expire_on_commit=False)
        self.assertEqual(execute_backfill(factory, [dish()]), 1)
        self.db.expire_all()
        self.assertIsNone(self.db.get(Dish, "D1").available)

        def fail_after_update(session, dishes, **kwargs):
            backfill(session, dishes, **kwargs)
            raise RuntimeError("test rollback")

        with patch("app.db.simulation_availability.backfill", side_effect=fail_after_update):
            with self.assertRaises(RuntimeError):
                execute_backfill(factory, [dish()], apply=True)
        self.db.expire_all()
        self.assertIsNone(self.db.get(Dish, "D1").available)

    def test_search_returns_only_matching_available_catalog(self):
        upsert(self.db, Dish, [dish("D1"), dish("D2", restaurant_id="R2")], simulation_mode=True)
        upsert(self.db, Dish, [dish("D3", price=10)])
        result = service.search(self.db, "hyderabad", cuisine="Indian", diet="veg", budget=100)
        self.assertEqual(result, [])
        result = service.search(self.db, "hyderabad", cuisine="Indian", diet="veg", budget=500)
        self.assertEqual({row["restaurant"].id for row in result}, {"R1", "R2"})
        self.assertFalse(self.db.get(Restaurant, "R2").is_open)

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

    def test_order_works_without_address_coordinates(self):
        upsert(self.db, Dish, [dish("D1", price=200)], simulation_mode=True)
        user = User(email="nocoords@example.invalid", password_hash="test",
                    profile=UserProfile(city="Hyderabad", diet="veg", allergens=[], default_budget=500),
                    addresses=[
                        Address(address="12 MG Road", city="Hyderabad", lat=None, lng=None),
                        Address(address="Other City", city="Mumbai", lat=None, lng=None),
                        Address(address="Half Coords", city="Hyderabad", lat=17.4, lng=None),
                    ])
        self.db.add(user)
        self.db.flush()
        service.add_item(self.db, user, "D1", 1)
        with patch("app.commerce.service.now", side_effect=datetime.now):
            # Wrong city and half-set coordinates are still rejected.
            with self.assertRaises(HTTPException) as error:
                service.preview(self.db, user, user.addresses[1].id)
            self.assertEqual(error.exception.status_code, 422)
            with self.assertRaises(HTTPException) as error:
                service.preview(self.db, user, user.addresses[2].id)
            self.assertEqual(error.exception.status_code, 422)
            # An address without coordinates gets a base delivery quote and can be ordered.
            preview = service.preview(self.db, user, user.addresses[0].id)
            self.assertEqual(preview["cart"]["delivery_fee"], 25)
            self.assertEqual(preview["cart"]["total"], 225)
            self.assertEqual(preview["cart"]["eta_minutes"], 20)
            order = service.place(self.db, user, PlaceRequest(
                confirmation_id=preview["confirmation_id"], confirmed=True))
            self.assertEqual(order["status"], "PLACED")
            self.assertEqual(order["delivery_address"], "12 MG Road")


class TargetValidationTest(unittest.TestCase):
    def test_cli_requires_simulation_and_explicit_write_target(self):
        for mode, args in [(False, []), (True, ["--apply"]), (True, ["--require-remote"])]:
            with self.subTest(mode=mode, args=args), patch("app.db.simulation_availability.settings.simulation_catalogue_mode", mode):
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                    main(args)
                self.assertEqual(error.exception.code, 2)

    def test_cli_uses_configured_url_without_printing_it(self):
        configured_url = "postgresql+psycopg://user:private-value@db.example.invalid/catalog"
        fake_session_module = ModuleType("app.db.session")
        fake_session_module.SessionLocal = object()
        output = StringIO()
        args = ["--require-remote", "--expected-host", "db.example.invalid",
                "--expected-database", "catalog"]
        with (
            patch("app.db.simulation_availability.settings.simulation_catalogue_mode", True),
            patch("app.db.simulation_availability.settings.database_url", configured_url),
            patch.dict("os.environ", {}, clear=True),
            patch.dict(sys.modules, {"app.db.session": fake_session_module}),
            patch("app.db.simulation_availability.load_catalog", return_value=([], [dish()], [])),
            patch("app.db.simulation_availability.validate_target") as validate,
            patch("app.db.simulation_availability.execute_backfill", return_value=1) as execute,
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            main(args)
        validate.assert_called_once_with(configured_url, "db.example.invalid", "catalog", require_remote=True)
        execute.assert_called_once_with(fake_session_module.SessionLocal, [dish()], apply=False,
                                        expected_database="catalog", require_remote=True)
        self.assertIn("Dry run: 1 catalog dishes", output.getvalue())
        self.assertNotIn("private-value", output.getvalue())

    def test_interactive_hides_targets_and_apply_requires_explicit_flag(self):
        configured_url = "postgresql+psycopg://user:private-value@db.example.invalid/catalog"
        fake_session_module = ModuleType("app.db.session")
        fake_session_module.SessionLocal = object()
        output = StringIO()
        with (
            patch("app.db.simulation_availability.settings.simulation_catalogue_mode", True),
            patch("app.db.simulation_availability.settings.database_url", configured_url),
            patch.dict("os.environ", {}, clear=True),
            patch.dict(sys.modules, {"app.db.session": fake_session_module}),
            patch("app.db.simulation_availability.getpass.getpass",
                  side_effect=["db.example.invalid", "private-database-name",
                               "db.example.invalid", "private-database-name"]),
            patch("app.db.simulation_availability.load_catalog", return_value=([], [dish()], [])),
            patch("app.db.simulation_availability.validate_target") as validate,
            patch("app.db.simulation_availability.execute_backfill", return_value=1) as execute,
            redirect_stdout(output),
        ):
            main(["--interactive"])
            main(["--interactive", "--apply"])
        validate.assert_has_calls([
            call(configured_url, "db.example.invalid", "private-database-name", require_remote=True),
            call(configured_url, "db.example.invalid", "private-database-name", require_remote=True),
        ])
        self.assertEqual([entry.kwargs["apply"] for entry in execute.call_args_list], [False, True])
        self.assertIn("Dry run: 1 catalog dishes", output.getvalue())
        self.assertIn("Updated 1 catalog dishes", output.getvalue())
        for sensitive_value in ("private-value", "db.example.invalid", "private-database-name"):
            self.assertNotIn(sensitive_value, output.getvalue())

    def test_interactive_aborts_if_hidden_input_is_unavailable(self):
        error_output = StringIO()
        with (
            patch("app.db.simulation_availability.settings.simulation_catalogue_mode", True),
            patch("app.db.simulation_availability.settings.database_url",
                  "postgresql+psycopg://user:private-value@db.example.invalid/catalog"),
            patch("app.db.simulation_availability.getpass.getpass",
                  side_effect=getpass.GetPassWarning("hidden input unavailable")),
            redirect_stderr(error_output),
            self.assertRaises(SystemExit),
        ):
            main(["--interactive"])
        self.assertNotIn("private-value", error_output.getvalue())

    def test_wrong_or_local_targets_and_overrides_are_rejected(self):
        url = "postgresql+psycopg://user@db.example.invalid/catalog?sslmode=require"
        with patch.dict("os.environ", {}, clear=True):
            validate_target(url, "db.example.invalid", "catalog", require_remote=True)
            for host, database in [("other.example.invalid", "catalog"), ("db.example.invalid", "other")]:
                with self.assertRaises(ValueError):
                    validate_target(url, host, database, require_remote=True)
            with self.assertRaises(ValueError):
                validate_target("postgresql+psycopg://user@127.0.0.1/catalog?sslmode=require",
                                "127.0.0.1", "catalog", require_remote=True)
            with self.assertRaises(ValueError):
                validate_target(url + "&host=localhost", "db.example.invalid", "catalog", require_remote=True)
        with patch.dict("os.environ", {"PGHOSTADDR": "127.0.0.1"}, clear=True):
            with self.assertRaises(ValueError):
                validate_target(url, "db.example.invalid", "catalog", require_remote=True)

    def test_actual_connection_must_match(self):
        session = Mock()
        session.execute.return_value.one.return_value = ("catalog", "10.0.0.1")
        verify_connection(session, "catalog", require_remote=True)
        with self.assertRaises(ValueError):
            verify_connection(session, "other", require_remote=True)
        session.execute.return_value.one.return_value = ("catalog", "127.0.0.1/32")
        with self.assertRaises(ValueError):
            verify_connection(session, "catalog", require_remote=True)
