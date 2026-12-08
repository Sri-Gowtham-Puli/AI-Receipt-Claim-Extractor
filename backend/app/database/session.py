from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import get_settings

settings = get_settings()

connect_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
)

if settings.DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_additive_columns() -> None:
    """Safely add new additive columns on existing SQLite tables without altering existing data."""
    if not settings.DATABASE_URL.startswith("sqlite"):
        return
    migrations = {
        "company_policies": {
            "company_name": "VARCHAR(120)",
            "policy_title": "VARCHAR(255)",
            "policy_category": "VARCHAR(120)",
            "extraction_method": "VARCHAR(60)",
            "scope_note": "TEXT",
        },
        "policy_analysis": {
            "target_company": "VARCHAR(120)",
        },
    }
    with engine.begin() as conn:
        for table, cols in migrations.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            for col_name, col_type in cols.items():
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"))


def init_db() -> None:
    from app.models import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _ensure_additive_columns()
