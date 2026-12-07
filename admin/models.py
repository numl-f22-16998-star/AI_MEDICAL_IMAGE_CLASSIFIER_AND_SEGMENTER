"""
System & application settings ORM model (Admin-only).

Stores hospital-wide configuration such as hospital display name,
mandatory AI medical disclaimer text, and public intake toggle.
"""

from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from database import Base


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key = Column(String(80), primary_key=True, index=True)
    value = Column(Text, nullable=False)
    description = Column(String(255), nullable=True)
    updated_by_admin_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
