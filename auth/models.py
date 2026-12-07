"""
User account and clinician profile ORM model for the HMS.

Supports roles: `admin`, `doctor`, and `patient`.
Doctors include `department` (`diabetic_retinopathy`, `ovarian_tumor`, `chest_xray`)
alongside display `specialty`, contact info (`email`, `phone`), and `is_active` status.
"""

from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Integer, String, text
from sqlalchemy.orm import validates

from database import Base, normalize_department


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(120), nullable=False)
    email = Column(String(180), unique=True, index=True, nullable=False)
    phone = Column(String(40), nullable=True)
    password_hash = Column(String(256), nullable=False)

    role = Column(String(20), nullable=False, default="patient", index=True)  # admin | doctor | patient
    department = Column(String(50), nullable=True, index=True)  # diabetic_retinopathy | ovarian_tumor | chest_xray
    specialty = Column(String(120), nullable=True)  # Human-readable specialty label for doctors
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"))

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=True,
    )

    @validates("department")
    def _validate_department(self, _key, value):
        if value is None or str(value).strip() == "":
            return None
        normalized = normalize_department(value)
        if not normalized:
            raise ValueError(
                f"Invalid department '{value}'. Must be one of: diabetic_retinopathy, ovarian_tumor, chest_xray."
            )
        return normalized
