from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Cart, Order, OrderConfirmation, User


def locked_cart(db: Session, user_id: int):
    # Serialize cart creation, edits, previews and placement for this user.
    db.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one()
    cart = db.scalar(select(Cart).where(Cart.user_id == user_id).execution_options(populate_existing=True))
    if cart is None:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.flush()
    return cart


def owned_order(db: Session, user_id: int, order_id: int, lock=False):
    query = select(Order).where(Order.id == order_id, Order.user_id == user_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    order = db.scalar(query)
    if order is None:
        raise HTTPException(404, "Order not found")
    return order


def owned_confirmation(db: Session, user_id: int, confirmation_id: str):
    confirmation = db.scalar(select(OrderConfirmation).where(
        OrderConfirmation.id == confirmation_id, OrderConfirmation.user_id == user_id
    ).with_for_update().execution_options(populate_existing=True))
    if confirmation is None:
        raise HTTPException(404, "Confirmation not found")
    return confirmation
