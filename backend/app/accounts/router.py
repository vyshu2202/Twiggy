from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.accounts import service
from app.accounts.schemas import (
    AddressInput, AddressOut, EvalRequest, Login, ProfileOut, ProfileUpdate,
    Signup, TokenOut, UserOut,
)
from app.commerce.auth import current_user
from app.db.dependencies import get_db
from app.db.models import User

router = APIRouter(prefix="/api", tags=["accounts"])


@router.post("/auth/signup", response_model=TokenOut, status_code=201)
def signup(body: Signup, db: Session = Depends(get_db)):
    return service.signup(db, body)


@router.post("/auth/login", response_model=TokenOut)
def login(body: Login, db: Session = Depends(get_db)):
    return service.login(db, body)


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.get("/profile", response_model=ProfileOut)
def get_profile(user: User = Depends(current_user)):
    return user.profile


@router.patch("/profile", response_model=ProfileOut)
def patch_profile(body: ProfileUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.update_profile(db, user.id, body)


@router.get("/profile/addresses", response_model=list[AddressOut])
def addresses(user: User = Depends(current_user)):
    return user.addresses


@router.post("/profile/addresses", response_model=AddressOut, status_code=201)
def add_address(body: AddressInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.add_address(db, user.id, body)


@router.get("/profile/addresses/{address_id}", response_model=AddressOut)
def get_address(address_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.owned_address(db, user.id, address_id)


@router.put("/profile/addresses/{address_id}", response_model=AddressOut)
def put_address(address_id: int, body: AddressInput, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    return service.update_address(db, user.id, address_id, body)


@router.delete("/profile/addresses/{address_id}", status_code=204)
def delete_address(address_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.delete_address(db, user.id, address_id)
    return Response(status_code=204)


@router.post("/eval/token", response_model=TokenOut)
def evaluation_token(body: EvalRequest, db: Session = Depends(get_db)):
    return service.evaluation_token(db, body)
