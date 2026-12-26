import secrets
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.accounts.schemas import ProfileInput
from app.config import settings
from app.db.models import Address, User, UserProfile
from app.security import hash_password, issue_token, verify_password

_dummy_hash = hash_password(secrets.token_urlsafe(32))


def require_signing():
    if len(settings.token_secret) < 32 or settings.token_ttl_minutes <= 0:
        raise HTTPException(503, "Token signing is not configured")


def create_user(db, email, password_hash, profile):
    user = User(email=email, password_hash=password_hash,
                profile=UserProfile(**profile.model_dump()))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "Email already registered")
    return user


def signup(db, data):
    require_signing()
    user = create_user(db, data.email, hash_password(data.password.get_secret_value()), data.profile)
    return {"token": issue_token(user.id)}


def login(db, data):
    require_signing()
    user = db.scalar(select(User).where(User.email == data.email))
    stored = user.password_hash if user and user.password_hash.startswith("scrypt$") else _dummy_hash
    valid = verify_password(data.password.get_secret_value(), stored)
    if not user or not valid or not user.password_hash.startswith("scrypt$"):
        raise HTTPException(401, "Invalid email or password", headers={"WWW-Authenticate": "Bearer"})
    return {"token": issue_token(user.id)}


def evaluation_token(db, data):
    require_signing()
    profile = ProfileInput(city=data.city, diet=data.diet, allergens=data.allergens, default_budget=data.budget)
    user = create_user(db, f"{uuid4().hex}@eval.twiggy.invalid", "!disabled", profile)
    return {"token": issue_token(user.id)}


def lock_user(db, user_id):
    return db.scalar(select(User).where(User.id == user_id).with_for_update()
                     .execution_options(populate_existing=True))


def update_profile(db, user_id, data):
    user = lock_user(db, user_id)
    current = {key: getattr(user.profile, key) for key in ("city", "diet", "allergens", "default_budget")}
    current.update(data.model_dump(exclude_unset=True))
    try:
        validated = ProfileInput.model_validate(current)
    except ValidationError:
        raise HTTPException(422, "Invalid profile fields")
    for key, value in validated.model_dump().items():
        setattr(user.profile, key, value)
    db.flush()
    return user.profile


def owned_address(db, user_id, address_id):
    address = db.scalar(select(Address).where(Address.id == address_id, Address.user_id == user_id))
    if not address:
        raise HTTPException(404, "Address not found")
    return address


def add_address(db, user_id, data):
    lock_user(db, user_id)
    address = Address(user_id=user_id, **data.model_dump())
    db.add(address)
    db.flush()
    return address


def update_address(db, user_id, address_id, data):
    lock_user(db, user_id)
    address = owned_address(db, user_id, address_id)
    for key, value in data.model_dump().items():
        setattr(address, key, value)
    db.flush()
    return address


def delete_address(db, user_id, address_id):
    lock_user(db, user_id)
    db.delete(owned_address(db, user_id, address_id))
