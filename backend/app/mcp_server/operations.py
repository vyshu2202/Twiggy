"""MCP adapters. All ordering decisions remain in Commerce services."""
import logging
from decimal import Decimal

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select

from app.commerce import repository, service
from app.commerce.schemas import DishOut, PlaceRequest, RestaurantOut
from app.db.models import Address, User

log = logging.getLogger(__name__)


def destination(db, user_id, address_id=None, *, require_coordinates=False):
    query = select(Address).where(Address.user_id == user_id)
    if address_id is not None:
        address = db.scalar(query.where(Address.id == address_id))
        if address is None:
            raise HTTPException(404, "Address not found")
    else:
        address = db.scalar(query.where(Address.lat.is_not(None), Address.lng.is_not(None))
                            .order_by(Address.id).limit(1))
        if address is None and not require_coordinates:
            address = db.scalar(query.order_by(Address.id).limit(1))
    if address is None:
        raise HTTPException(422, "A delivery address with coordinates is required"
                            if require_coordinates else "Please add a delivery address first")
    if require_coordinates and (address.lat is None or address.lng is None):
        raise HTTPException(422, "A delivery address with coordinates is required")
    return address


def restaurant_summary(db, restaurant_id):
    if not restaurant_id:
        return None
    r = service.get_restaurant(db, restaurant_id)
    return {"id": r.id, "name": r.name, "is_open": r.is_open}


def dispatch(db, user, name, args):
    if name == "search_restaurants":
        lat = lng = None
        if args.get("address_id") is not None or args.get("max_eta") is not None:
            address = destination(db, user.id, args.get("address_id"),
                                  require_coordinates=args.get("max_eta") is not None)
            lat, lng = address.lat, address.lng
        results = service.search(db, city=args["city"], cuisine=args.get("cuisine"),
                                 diet=args.get("diet"), required_diet=user.profile.diet,
                                 allergens=user.profile.allergens, budget=args.get("max_price"),
                                 rating=args.get("min_rating"), max_eta=args.get("max_eta"), lat=lat, lng=lng)
        return {"restaurants": [RestaurantOut.model_validate(r["restaurant"]).model_copy(
            update={"eta_minutes": r["eta_minutes"]}).model_dump(mode="json") for r in results]}
    if name == "get_menu":
        return {"restaurant": restaurant_summary(db, args["restaurant_id"]), "dishes": [
            {**DishOut.model_validate(d).model_dump(mode="json"), "spice_level": d.spice_level}
            for d in service.menu(db, args["restaurant_id"])]}
    if name == "add_to_cart":
        view = service.add_item(db, user, args["dish_id"], args["quantity"], args["restaurant_id"])
        return {"cart": view, "restaurant": restaurant_summary(db, view["restaurant_id"])}
    if name == "view_cart":
        cart = repository.locked_cart(db, user.id)
        if not cart.items:
            view = service.cart_view(cart)
            view.update(delivery_fee=Decimal(0), total=Decimal(0), eta_minutes=None)
        else:
            address = destination(db, user.id, args.get("address_id"))
            view, _ = service.quote(db, user, cart, address.id)
        return {"cart": view, "restaurant": restaurant_summary(db, view["restaurant_id"])}
    if name == "preview_order":
        view = service.preview(db, user, args["address_id"])
        view["restaurant"] = restaurant_summary(db, view["cart"]["restaurant_id"])
        return view
    if name == "place_order":
        return service.place(db, user, PlaceRequest(**args))
    if name == "track_order":
        return service.order_view(repository.owned_order(db, user.id, args["order_id"]))
    if name == "cancel_order":
        return service.cancel(db, user.id, args["order_id"])
    raise ValueError("Unknown operation")


def execute(user_id, name, args):
    from app.db.session import SessionLocal
    try:
        with SessionLocal.begin() as db:
            user = db.get(User, user_id)
            if not user or not user.profile:
                raise HTTPException(401, "Authentication required")
            return jsonable_encoder(dispatch(db, user, name, args))
    except HTTPException as exc:
        raise ValueError(f"{exc.status_code}: {exc.detail}") from None
    except Exception:
        log.error("MCP operation failed name=%s", name)
        raise ValueError("The operation could not be completed") from None
