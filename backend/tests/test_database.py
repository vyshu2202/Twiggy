"""PostgreSQL integration checks. Run after migration and catalog import."""
import unittest
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.models import (
    Address, Cart, CartItem, Dish, Order, OrderConfirmation, OrderItem,
    Restaurant, User, UserProfile, now,
)
from app.db.session import engine


class DatabaseTest(unittest.TestCase):
    def test_catalog_and_relationships(self):
        with engine.connect() as connection:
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


if __name__ == "__main__":
    unittest.main()
