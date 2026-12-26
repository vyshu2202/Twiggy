from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.commerce import repository, service
from app.commerce.auth import current_user
from app.commerce.schemas import (
    AddItem, CartOut, Diet, DishOut, OrderOut, PlaceRequest, PreviewOut,
    PreviewRequest, RestaurantOut, UpdateItem,
)
from app.config import settings
from app.db.dependencies import get_db
from app.db.models import User

router = APIRouter(prefix="/api", tags=["commerce"])


@router.get("/restaurants", response_model=list[RestaurantOut])
def search_restaurants(
    city: str = Query(min_length=1), cuisine: str | None = None, diet: Diet | None = None,
    allergens: list[str] = Query(default=[]), budget: Decimal | None = Query(default=None, ge=0),
    rating: float | None = Query(default=None, ge=0, le=5),
    max_eta: int | None = Query(default=None, gt=0),
    lat: float | None = Query(default=None, ge=-90, le=90),
    lng: float | None = Query(default=None, ge=-180, le=180), db: Session = Depends(get_db),
):
    results = service.search(db, city, cuisine, diet, allergens, budget, rating, max_eta, lat, lng)
    return [RestaurantOut.model_validate(r["restaurant"]).model_copy(
        update={"eta_minutes": r["eta_minutes"]}) for r in results]


@router.get("/restaurants/{restaurant_id}", response_model=RestaurantOut)
def restaurant_details(restaurant_id: str, db: Session = Depends(get_db)):
    return service.get_restaurant(db, restaurant_id)


@router.get("/restaurants/{restaurant_id}/menu", response_model=list[DishOut])
def restaurant_menu(restaurant_id: str, db: Session = Depends(get_db)):
    return service.menu(db, restaurant_id)


@router.get("/cart", response_model=CartOut)
def get_cart(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.cart_view(repository.locked_cart(db, user.id))


@router.post("/cart/items", response_model=CartOut)
def add_cart_item(body: AddItem, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.add_item(db, user, body.dish_id, body.quantity)


@router.patch("/cart/items/{dish_id}", response_model=CartOut)
def update_cart_item(dish_id: str, body: UpdateItem, user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    return service.change_item(db, user, dish_id, body.quantity)


@router.delete("/cart/items/{dish_id}", response_model=CartOut)
def remove_cart_item(dish_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.change_item(db, user, dish_id)


@router.post("/orders/preview", response_model=PreviewOut)
def preview_order(body: PreviewRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.preview(db, user, body.address_id)


@router.post("/orders", response_model=OrderOut, status_code=201)
def place_order(body: PlaceRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.place(db, user, body)


@router.get("/orders/{order_id}", response_model=OrderOut)
def track_order(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.order_view(repository.owned_order(db, user.id, order_id))


@router.post("/orders/{order_id}/cancel", response_model=OrderOut)
def cancel_order(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.cancel(db, user.id, order_id)


@router.post("/orders/{order_id}/advance", response_model=OrderOut)
def simulate_order(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if settings.app_env not in ("development", "test"):
        raise HTTPException(404, "Not found")
    return service.advance(db, user.id, order_id)
