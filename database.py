"""
Shared database configuration for the Hospital Management System (HMS).

Reads `DATABASE_URL` from the environment (for PostgreSQL on Neon/Supabase/Vercel Postgres).
Falls back to `/tmp/hms.db` when running on Vercel's read-only serverless filesystem without
`DATABASE_URL`, or local `hms.db` for zero-config local development and viva demos.
"""

import os
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

BASE_DIR = Path(__file__).resolve().parent
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))
SQLITE_PATH = Path("/tmp/hms.db") if IS_VERCEL else (BASE_DIR / "hms.db")
DEFAULT_SQLITE_URL = f"sqlite:///{SQLITE_PATH}"

raw_db_url = os.environ.get("DATABASE_URL", "").strip()
if raw_db_url.startswith("postgres://"):
    # Normalize legacy postgres:// scheme for SQLAlchemy 2.x
    raw_db_url = raw_db_url.replace("postgres://", "postgresql://", 1)

DATABASE_URL = raw_db_url or DEFAULT_SQLITE_URL

# `check_same_thread=False` is SQLite-specific; omit for PostgreSQL.
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI dependency that yields a database session and closes it safely."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
