from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import get_settings

settings = get_settings()

# SQLite is sufficient at this scale (2-3 concurrent users) — see spec section 9.
# check_same_thread=False because FastAPI's background tasks run on worker threads/
# other asyncio tasks that don't share the request's thread; SQLAlchemy's session
# scoping (one Session per operation, closed immediately after) keeps this safe.
db_path = Path(settings.database_url.replace("sqlite:///", ""))
if not db_path.is_absolute():
    db_path = Path(__file__).resolve().parent.parent / db_path
db_path.parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    f"sqlite:///{db_path}",
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from backend import models  # noqa: F401 — ensure models are registered before create_all

    Base.metadata.create_all(bind=engine)


def get_db_session() -> Session:
    """Use as a FastAPI dependency: `db: Session = Depends(get_db_session)`."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
