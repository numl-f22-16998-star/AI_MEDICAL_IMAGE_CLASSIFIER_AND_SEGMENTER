"""
User account model for the HMS (Patient, Doctor, Admin).

Full password hashing, token issuance, and route guards will be implemented in Step 4.
"""

from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, Integer, String
from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(120), nullable=False)
    email = Column(String(180), unique=True, index=True, nullable=False)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(20), nullable=False, default="patient")  # patient | doctor | admin
    specialty = Column(String(120), nullable=True)  # Populated for doctors (e.g., Pulmonology, Ophthalmology, Gynecology)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
