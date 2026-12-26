"""Shared password and bearer-token utilities."""
import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt

from app.config import settings


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt + digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, encoded = stored.split("$", 1)
        data = base64.b64decode(encoded, validate=True)
        if scheme != "scrypt" or len(data) != 48:
            return False
        digest = hashlib.scrypt(password.encode(), salt=data[:16], n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(digest, data[16:])
    except (ValueError, TypeError):
        return False


def issue_token(user_id: int) -> str:
    if len(settings.token_secret) < 32:
        raise RuntimeError("TOKEN_SECRET must contain at least 32 characters")
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.token_ttl_minutes)
    return jwt.encode({"sub": str(user_id), "exp": expires}, settings.token_secret, algorithm="HS256")


def decode_token(token: str) -> int:
    if len(settings.token_secret) < 32:
        raise ValueError("Token signing is not configured")
    claims = jwt.decode(token, settings.token_secret, algorithms=["HS256"],
                        options={"require": ["sub", "exp"]})
    subject = claims["sub"]
    if not isinstance(subject, str) or not subject.isascii() or not subject.isdigit():
        raise ValueError("Invalid subject")
    user_id = int(subject)
    if not 0 < user_id <= 2147483647:
        raise ValueError("Invalid subject")
    return user_id
