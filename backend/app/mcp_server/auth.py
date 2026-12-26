"""Authenticate every Streamable HTTP request with Twiggy's existing JWT verifier."""
import logging

import anyio
from fastapi import HTTPException
from starlette.responses import JSONResponse

from app.commerce.auth import authenticate_token

log = logging.getLogger(__name__)


def verified_user_id(token):
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        return authenticate_token(db, token).id


class BearerMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/mcp":
            return await self.app(scope, receive, send)
        headers = [v for k, v in scope["headers"] if k.lower() == b"authorization"]
        try:
            if len(headers) != 1:
                raise ValueError()
            scheme, token = headers[0].decode("ascii").split()
            if scheme.lower() != "bearer" or len(token) > 8192:
                raise ValueError()
            user_id = await anyio.to_thread.run_sync(verified_user_id, token)
        except (ValueError, UnicodeError, HTTPException):
            response = JSONResponse({"detail": "Invalid or missing bearer token"}, status_code=401,
                                    headers={"WWW-Authenticate": "Bearer"})
            return await response(scope, receive, send)
        except Exception:
            log.error("MCP authentication service unavailable")
            return await JSONResponse({"detail": "Authentication unavailable"}, status_code=503)(scope, receive, send)
        scope.setdefault("state", {})["twiggy_user_id"] = user_id
        await self.app(scope, receive, send)
