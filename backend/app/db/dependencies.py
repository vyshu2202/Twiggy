from collections.abc import Iterator

from sqlalchemy.orm import Session

def get_db() -> Iterator[Session]:
    from app.db.session import SessionLocal
    with SessionLocal.begin() as session:
        yield session
