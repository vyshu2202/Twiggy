import logging
import secrets
from datetime import timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.commerce import repository
from app.commerce.pricing import delivery_quote
from app.config import settings
from app.db.models import (
    Address, CartItem, Dish, Order, OrderConfirmation, OrderItem, Restaurant, now,
)

log = logging.getLogger(__name__)
NEXT = {"PLACED": "ACCEPTED", "ACCEPTED": "PREPARING",
        "PREPARING": "OUT_FOR_DELIVERY", "OUT_FOR_DELIVERY": "DELIVERED"}


def diet_allowed(dish, diet):
    return {
        "veg": dish.veg_type == "veg",
        "nonveg": dish.veg_type in ("veg", "egg", "nonveg"),
        "jain": dish.veg_type == "veg" and dish.jain_friendly,
        "eggetarian": dish.veg_type in ("veg", "egg"),
    }.get(diet, False)


def allergen_key(value):
    key = value.strip().lower().replace(" ", "_").replace("-", "_")
    return {"peanuts": "peanut", "eggs": "egg", "tree_nuts": "tree_nut",
            "shellfish": "shellfish"}.get(key, key)


def eligible(dish, diet, allergens):
    return (dish.available is True and diet_allowed(dish, diet) and
            not ({allergen_key(a) for a in dish.allergens} & {allergen_key(a) for a in allergens}))


def validate_dish(dish, user):
    if not dish:
        raise HTTPException(404, "Dish not found")
    if not dish.restaurant.is_open:
        raise HTTPException(409, "Restaurant is closed")
    if not dish.available:
        raise HTTPException(409, "Dish is unavailable")
    if not eligible(dish, user.profile.diet, user.profile.allergens):
        raise HTTPException(422, "Dish conflicts with dietary or allergen restrictions")


def search(db, city, cuisine=None, diet=None, allergens=(), budget=None, rating=None,
           max_eta=None, lat=None, lng=None, required_diet=None):
    if (lat is None) != (lng is None) or (max_eta is not None and lat is None):
        raise HTTPException(422, "ETA filtering requires destination latitude and longitude")
    query = select(Restaurant).where(Restaurant.city.ilike(city)).options(selectinload(Restaurant.dishes))
    if cuisine:
        query = query.where(Restaurant.cuisine.ilike(cuisine))
    if rating is not None:
        query = query.where(Restaurant.rating >= rating)
    result = []
    for restaurant in db.scalars(query.order_by(Restaurant.rating.desc(), Restaurant.id)):
        dishes = [d for d in restaurant.dishes if d.available is True
                  and (not diet or diet_allowed(d, diet))
                  and (not required_diet or diet_allowed(d, required_diet))
                  and not ({allergen_key(a) for a in d.allergens} & {allergen_key(a) for a in allergens})
                  and (budget is None or d.price <= budget)]
        if not dishes:
            continue
        eta = None
        if lat is not None:
            _, _, eta = delivery_quote(Decimal(0), min(d.prep_minutes for d in dishes), restaurant, lat, lng)
        if max_eta is not None and eta > max_eta:
            continue
        result.append({"restaurant": restaurant, "eta_minutes": eta})
    return result


def get_restaurant(db, restaurant_id):
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(404, "Restaurant not found")
    return restaurant


def menu(db, restaurant_id):
    get_restaurant(db, restaurant_id)
    return list(db.scalars(select(Dish).where(Dish.restaurant_id == restaurant_id,
                    Dish.available.is_(True)).order_by(Dish.name)))


def cart_lines(cart):
    return [{"dish_id": i.dish_id, "name": i.dish.name, "quantity": i.quantity,
             "unit_price": i.dish.price, "line_total": i.dish.price * i.quantity}
            for i in sorted(cart.items, key=lambda i: i.dish_id)]


def cart_view(cart):
    lines = cart_lines(cart)
    return {"id": cart.id, "version": cart.version, "items": lines,
            "restaurant_id": cart.items[0].dish.restaurant_id if cart.items else None,
            "subtotal": sum((i["line_total"] for i in lines), Decimal(0))}


def add_item(db, user, dish_id, quantity, restaurant_id=None):
    cart = repository.locked_cart(db, user.id)
    dish = db.get(Dish, dish_id)
    if dish and restaurant_id is not None and dish.restaurant_id != restaurant_id:
        raise HTTPException(404, "Dish not found in restaurant")
    validate_dish(dish, user)
    if cart.items and cart.items[0].dish.restaurant_id != dish.restaurant_id:
        raise HTTPException(409, "Cart must contain dishes from one restaurant")
    item = next((i for i in cart.items if i.dish_id == dish_id), None)
    if item:
        if item.quantity + quantity > 100:
            raise HTTPException(422, "Maximum quantity is 100")
        item.quantity += quantity
    else:
        cart.items.append(CartItem(dish=dish, quantity=quantity))
    cart.version += 1
    db.flush()
    return cart_view(cart)


def change_item(db, user, dish_id, quantity=None):
    cart = repository.locked_cart(db, user.id)
    item = next((i for i in cart.items if i.dish_id == dish_id), None)
    if not item:
        raise HTTPException(404, "Cart item not found")
    if quantity is None:
        cart.items.remove(item)
    else:
        validate_dish(item.dish, user)
        item.quantity = quantity
    cart.version += 1
    db.flush()
    return cart_view(cart)


def quote(db, user, cart, address_id):
    if not cart.items:
        raise HTTPException(409, "Cart is empty")
    # Keep catalog values stable until the preview/placement transaction completes.
    dish_ids = sorted(i.dish_id for i in cart.items)
    list(db.scalars(select(Dish).where(Dish.id.in_(dish_ids)).order_by(Dish.id)
                    .with_for_update(read=True).execution_options(populate_existing=True)))
    restaurant_ids = sorted({i.dish.restaurant_id for i in cart.items})
    list(db.scalars(select(Restaurant).where(Restaurant.id.in_(restaurant_ids)).order_by(Restaurant.id)
                    .with_for_update(read=True).execution_options(populate_existing=True)))
    address = db.scalar(select(Address).where(Address.id == address_id, Address.user_id == user.id))
    if not address:
        raise HTTPException(404, "Address not found")
    if (address.lat is None) != (address.lng is None):
        raise HTTPException(422, "Provide both latitude and longitude")
    if address.lat is not None and not (-90 <= address.lat <= 90 and -180 <= address.lng <= 180):
        raise HTTPException(422, "Invalid delivery coordinates")
    for item in cart.items:
        validate_dish(item.dish, user)
    restaurant = cart.items[0].dish.restaurant
    if any(i.dish.restaurant_id != restaurant.id for i in cart.items):
        raise HTTPException(409, "Cart contains multiple restaurants")
    if address.city.casefold() != restaurant.city.casefold():
        raise HTTPException(422, "Delivery address must be in the restaurant city")
    view = cart_view(cart)
    fee, total, eta = delivery_quote(view["subtotal"], max(i.dish.prep_minutes for i in cart.items),
                                     restaurant, address.lat, address.lng)
    view.update(delivery_fee=fee, total=total, eta_minutes=eta)
    snapshot = {"version": cart.version, "address_id": address.id, "address": address.address,
                "lat": str(address.lat) if address.lat is not None else None,
                "lng": str(address.lng) if address.lng is not None else None,
                "restaurant_id": restaurant.id,
                "items": [{"dish_id": i["dish_id"], "name": i["name"], "quantity": i["quantity"],
                           "unit_price": str(i["unit_price"])} for i in view["items"]],
                "subtotal": str(view["subtotal"]), "fee": str(fee), "total": str(total), "eta": eta}
    return view, snapshot


def preview(db, user, address_id):
    cart = repository.locked_cart(db, user.id)
    view, snapshot = quote(db, user, cart, address_id)
    confirmation = OrderConfirmation(id=secrets.token_urlsafe(32), user_id=user.id, cart_id=cart.id,
                                     cart_snapshot=snapshot,
                                     expires_at=now() + timedelta(seconds=settings.confirmation_ttl_seconds))
    db.add(confirmation)
    db.flush()
    return {"confirmation_id": confirmation.id, "expires_at": confirmation.expires_at.isoformat(),
            "requires_high_value_confirmation": view["total"] > 2000, "cart": view,
            "delivery_address": snapshot["address"]}


def place(db, user, request):
    if not request.confirmed:
        raise HTTPException(422, "Explicit confirmation is required")
    cart = repository.locked_cart(db, user.id)
    confirmation = repository.owned_confirmation(db, user.id, request.confirmation_id)
    if confirmation.cart_id != cart.id or confirmation.consumed_at or confirmation.expires_at <= now():
        raise HTTPException(409, "Confirmation expired or already used")
    view, snapshot = quote(db, user, cart, confirmation.cart_snapshot["address_id"])
    if snapshot != confirmation.cart_snapshot:
        raise HTTPException(409, "Cart or pricing changed; request a new preview")
    if view["total"] > 2000 and not request.high_value_confirmed:
        raise HTTPException(422, "Additional confirmation required above ₹2,000")
    order = Order(user_id=user.id, status="PLACED", subtotal=view["subtotal"],
                  delivery_fee=view["delivery_fee"], total=view["total"], eta_minutes=view["eta_minutes"],
                  delivery_address=snapshot["address"],
                  items=[OrderItem(dish_id=i["dish_id"], dish_name=i["name"], quantity=i["quantity"],
                                   unit_price=i["unit_price"]) for i in view["items"]])
    db.add(order)
    db.flush()
    confirmation.consumed_at, confirmation.order_id = now(), order.id
    cart.items.clear()
    cart.version += 1
    db.flush()
    log.info("Order placed id=%s user_id=%s", order.id, user.id)
    return order_view(order)


def order_view(order):
    return {"id": order.id, "status": order.status, "subtotal": order.subtotal,
            "delivery_fee": order.delivery_fee, "total": order.total, "eta_minutes": order.eta_minutes,
            "delivery_address": order.delivery_address, "created_at": order.created_at.isoformat(),
            "items": [{"dish_id": i.dish_id, "name": i.dish_name, "quantity": i.quantity,
                       "unit_price": i.unit_price, "line_total": i.unit_price * i.quantity} for i in order.items]}


def cancel(db, user_id, order_id):
    order = repository.owned_order(db, user_id, order_id, lock=True)
    if order.status not in ("PLACED", "ACCEPTED"):
        raise HTTPException(409, "Order cannot be cancelled at this stage")
    order.status = "CANCELLED"
    log.info("Order cancelled id=%s user_id=%s", order.id, user_id)
    return order_view(order)


def advance(db, user_id, order_id):
    order = repository.owned_order(db, user_id, order_id, lock=True)
    if order.status not in NEXT:
        raise HTTPException(409, "Order has no next status")
    order.status = NEXT[order.status]
    log.info("Order advanced id=%s status=%s", order.id, order.status)
    return order_view(order)

