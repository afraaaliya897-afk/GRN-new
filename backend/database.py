import logging
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

logger = logging.getLogger("grn.database")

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

    # create_all only creates TABLES THAT DON'T EXIST YET — it never alters an existing
    # table's columns. There's no Alembic here (over-engineering for this scale per the
    # original spec), so new columns added to an already-created table (e.g. Document's
    # matching_status/matching_result) need this small additive migration instead, or they'd
    # 500 with "no such column" against a database that already has real data in it.
    Base.metadata.create_all(bind=engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue  # freshly created by create_all above — already has every column
            existing_columns = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing_columns:
                    continue
                ddl_type = column.type.compile(dialect=engine.dialect)
                default_clause = ""
                if column.default is not None and column.default.is_scalar:
                    default_clause = f" DEFAULT {column.default.arg!r}"
                logger.info("Migrating: adding %s.%s (%s)", table.name, column.name, ddl_type)
                conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {column.name} {ddl_type}{default_clause}"))


def get_db_session() -> Session:
    """Use as a FastAPI dependency: `db: Session = Depends(get_db_session)`."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
