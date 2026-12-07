"""
Shared database configuration and department/schema helpers for the HMS.

Reads `DATABASE_URL` from the environment (for PostgreSQL on Neon/Supabase/Vercel Postgres).
Falls back to `/tmp/hms.db` when running on Vercel's read-only serverless filesystem without
`DATABASE_URL`, or local `hms.db` for zero-config local development and viva demos.
"""

import os
from pathlib import Path
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import NullPool

BASE_DIR = Path(__file__).resolve().parent
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))
SQLITE_PATH = Path("/tmp/hms.db") if IS_VERCEL else (BASE_DIR / "hms.db")
DEFAULT_SQLITE_URL = f"sqlite:///{SQLITE_PATH}"

raw_db_url = os.environ.get("DATABASE_URL", "").strip()
if raw_db_url.startswith("postgres://"):
    # Use psycopg2 (from psycopg2-binary) rather than psycopg3
    raw_db_url = raw_db_url.replace("postgres://", "postgresql+psycopg2://", 1)
elif raw_db_url.startswith("postgresql://") and "+psycopg2" not in raw_db_url:
    raw_db_url = raw_db_url.replace("postgresql://", "postgresql+psycopg2://", 1)

DATABASE_URL = raw_db_url or DEFAULT_SQLITE_URL

if DATABASE_URL.startswith("sqlite"):
    # `check_same_thread=False` is SQLite-specific; omit for PostgreSQL.
    connect_args = {"check_same_thread": False}
    engine_kwargs = {"connect_args": connect_args, "pool_pre_ping": True}
else:
    # Supabase and hosted PostgreSQL require SSL; NullPool suits serverless functions.
    connect_args = {}
    if "sslmode=" not in DATABASE_URL and "localhost" not in DATABASE_URL and "127.0.0.1" not in DATABASE_URL:
        connect_args["sslmode"] = "require"
    engine_kwargs = {
        "connect_args": connect_args,
        "pool_pre_ping": True,
        **({"poolclass": NullPool} if IS_VERCEL else {}),
    }

engine = create_engine(DATABASE_URL, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# Canonical Clinical Departments & Legacy AI Module Key Mappings
DEPARTMENTS = {
    "diabetic_retinopathy": "Retina / Diabetic Retinopathy",
    "ovarian_tumor": "Ovarian Tumor",
    "chest_xray": "Chest X-Ray",
}

MODULE_TO_DEPARTMENT = {
    "retina": "diabetic_retinopathy",
    "diabetic_retinopathy": "diabetic_retinopathy",
    "ovarian": "ovarian_tumor",
    "ovarian_tumor": "ovarian_tumor",
    "chest_xray": "chest_xray",
}

DEPARTMENT_TO_MODULE = {
    "diabetic_retinopathy": "retina",
    "ovarian_tumor": "ovarian",
    "chest_xray": "chest_xray",
}


def normalize_department(value: str | None) -> str | None:
    """Map either legacy module keys (`retina`, `ovarian`) or department slugs to a canonical department."""
    if not value:
        return None
    cleaned = value.strip().lower()
    return MODULE_TO_DEPARTMENT.get(cleaned, cleaned if cleaned in DEPARTMENTS else None)


def ensure_schema_columns(target_engine=None) -> None:
    """
    Idempotently add new columns to existing `users`, `appointments`, and `ai_analysis_runs` tables
    when upgrading an already-populated SQLite or PostgreSQL database without dropping data.
    """
    eng = target_engine or engine
    inspector = inspect(eng)
    dialect = eng.dialect.name
    bool_true = "1" if dialect == "sqlite" else "TRUE"

    migrations = {
        "users": [
            ("department", "VARCHAR(50)"),
            ("phone", "VARCHAR(40)"),
            ("is_active", f"BOOLEAN NOT NULL DEFAULT {bool_true}"),
            ("updated_at", "TIMESTAMP"),
        ],
        "appointments": [
            ("patient_full_name", "VARCHAR(120)"),
            ("patient_age", "INTEGER"),
            ("patient_gender", "VARCHAR(30)"),
            ("patient_contact", "VARCHAR(180)"),
            ("patient_email", "VARCHAR(180)"),
            ("chief_complaint", "TEXT"),
            ("department", "VARCHAR(50)"),
            ("preferred_doctor_id", "INTEGER"),
            ("assigned_doctor_id", "INTEGER"),
        ],
        "ai_analysis_runs": [
            ("department", "VARCHAR(50)"),
            ("diagnosis_category", "VARCHAR(80)"),
            ("clinical_findings", "TEXT"),
            ("recommended_followup", "TEXT"),
        ],
        "reports": [
            ("signing_doctor_name", "VARCHAR(120)"),
            ("diagnosis_category", "VARCHAR(80)"),
            ("clinical_findings", "TEXT"),
            ("recommended_followup", "TEXT"),
        ],
    }

    with eng.begin() as conn:
        existing_tables = set(inspector.get_table_names())
        for table_name, cols in migrations.items():
            if table_name not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table_name)}
            for col_name, col_type in cols:
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"))

            # Backfill assigned_doctor_id from legacy doctor_id if both exist
            if table_name == "appointments" and "doctor_id" in existing_cols:
                conn.execute(
                    text(
                        "UPDATE appointments SET assigned_doctor_id = doctor_id "
                        "WHERE assigned_doctor_id IS NULL AND doctor_id IS NOT NULL"
                    )
                )

        # On PostgreSQL, relax NOT NULL on appointments.patient_id & ai_analysis_runs.patient_id for walk-in intake
        if dialect == "postgresql":
            if "appointments" in existing_tables:
                conn.execute(text("ALTER TABLE appointments ALTER COLUMN patient_id DROP NOT NULL"))
                conn.execute(text("ALTER TABLE appointments ALTER COLUMN module_type DROP NOT NULL"))
            if "ai_analysis_runs" in existing_tables:
                conn.execute(text("ALTER TABLE ai_analysis_runs ALTER COLUMN patient_id DROP NOT NULL"))


def get_db():
    """FastAPI dependency that yields a database session and closes it safely."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
