"""PostgreSQL integration checks. Run after migration and catalog import."""
import os
import unittest
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.db.models import (
    Address, Cart, CartItem, Dish, Order, OrderConfirmation, OrderItem,
    Restaurant, User, UserProfile, now,
)


def make_test_engine(url_string):
    url = make_url(url_string)
    if not url.database or not url.database.lower().endswith("_test"):
        raise RuntimeError("TEST_DATABASE_URL must target a dedicated *_test database")
    return create_engine(url)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Set TEST_DATABASE_URL to a seeded *_test database")
class DatabaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = make_test_engine(os.environ["TEST_DATABASE_URL"])

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def test_catalog_and_relationships(self):
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT 1")), 1)
            transaction = connection.begin_nested()
            try:
                with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
                    self.assertEqual(session.scalar(select(func.count()).select_from(Restaurant)), 120)
                    self.assertEqual(session.scalar(select(func.count()).select_from(Dish)), 3000)
                    restaurant = session.get(Restaurant, "R001")
                    dish = session.get(Dish, "D0001")
                    self.assertEqual(dish.restaurant.id, restaurant.id)
                    self.assertEqual(len(restaurant.dishes), 25)
                    users = []
                    for _ in range(2):
                        user = User(email=f"{uuid4()}@example.invalid", password_hash="test-only",
                                    profile=UserProfile(city="Hyderabad", diet="eggetarian",
                                                        allergens=["peanut"], default_budget=Decimal("500")),
                                    addresses=[Address(address="Test address", city="Hyderabad")],
                                    cart=Cart(items=[CartItem(dish=dish, quantity=1)]))
                        session.add(user)
                        users.append(user)
                    session.flush()
                    self.assertNotEqual(users[0].cart.id, users[1].cart.id)
                    order = Order(user=users[0], total=dish.price, delivery_address="Test address",
                                  items=[OrderItem(dish=dish, dish_name=dish.name, quantity=1,
                                                   unit_price=dish.price)])
                    session.add(order)
                    session.flush()
                    confirmation = OrderConfirmation(id=str(uuid4()), user=users[0], cart=users[0].cart,
                                                     order=order, cart_snapshot={"dish_id": dish.id},
                                                     expires_at=now() + timedelta(minutes=10))
                    session.add(confirmation)
                    session.flush()
                    self.assertEqual(len(users[0].orders), 1)
                    self.assertEqual(len(users[1].orders), 0)
                    self.assertEqual(confirmation.order.items[0].dish_id, dish.id)
                    session.rollback()
            finally:
                if transaction.is_active:
                    transaction.rollback()


class DatabaseTargetTest(unittest.TestCase):
    def test_catalog_test_requires_a_test_database_name(self):
        with self.assertRaisesRegex(RuntimeError, "dedicated"):
            make_test_engine("postgresql+psycopg://user@db.example.invalid/production")


if __name__ == "__main__":
    unittest.main()
