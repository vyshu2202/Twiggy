import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.db.dependencies import get_db
from app.db.models import User
from app.security import decode_token

bearer = HTTPBearer(auto_error=False)


def authenticate_token(db: Session, token: str) -> User:
    unauthorized = HTTPException(401, "Invalid or missing bearer token",
                                 headers={"WWW-Authenticate": "Bearer"})
    try:
        user_id = decode_token(token)
    except (jwt.PyJWTError, ValueError, TypeError):
        raise unauthorized
    user = db.get(User, user_id)
    if user is None or user.profile is None:
        raise unauthorized
    return user


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(401, "Invalid or missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    return authenticate_token(db, credentials.credentials)
