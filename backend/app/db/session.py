from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings

if not settings.database_url:
    raise RuntimeError("DATABASE_URL must be configured")

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
