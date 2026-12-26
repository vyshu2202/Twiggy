from dataclasses import dataclass, field

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.commerce.auth import authenticate_token, bearer


@dataclass(frozen=True)
class Identity:
    user_id: int
    token: str = field(repr=False)
    profile: dict
    addresses: list[dict]


def genie_identity(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Identity:
    if not credentials:
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        user = authenticate_token(db, credentials.credentials)
        profile = {"city": user.profile.city, "diet": user.profile.diet,
                   "allergens": user.profile.allergens, "default_budget": str(user.profile.default_budget)}
        # Address text and coordinates stay on the backend. Genie only needs IDs and cities.
        addresses = [{"id": a.id, "city": a.city, "has_coordinates": a.lat is not None and a.lng is not None}
                     for a in sorted(user.addresses, key=lambda a: a.id)]
        return Identity(user.id, credentials.credentials, profile, addresses)
