import logging

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.commerce.router import router
from app.accounts.router import router as accounts_router
from app.mcp_server.server import lifespan, mcp_app
from app.genie.router import router as genie_router

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
app.include_router(router)
app.include_router(accounts_router)
app.include_router(genie_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc):
    # Validation errors can otherwise echo passwords from the submitted body.
    errors = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def database_ready():
    from app.db.session import engine
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


@app.get("/ready")
def ready() -> dict[str, str]:
    try:
        database_ready()
    except SQLAlchemyError:
        raise HTTPException(503, "Database unavailable") from None
    return {"status": "ready"}


# The SDK app owns /mcp. Mount last so existing API and documentation routes win.
app.mount("/", mcp_app)
