"""
Appointment and AIAnalysisRun ORM models.

Links patients, admin doctor-assignments, uploaded medical images, AI workbench runs,
and doctor clinical sign-offs. Full appointment endpoints will be built in Step 5.
"""

from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text
from database import Base


class Appointment(Base):
    __tablename__ = "appointments"

    id = Column(Integer, primary_key=True, index=True)
    patient_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    doctor_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    assigned_by_admin_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    module_type = Column(String(40), nullable=False)  # ovarian | retina | chest_xray
    preferred_date = Column(String(40), nullable=False)
    symptoms_notes = Column(Text, nullable=True)
    image_filename = Column(String(255), nullable=True)
    image_data_b64 = Column(Text, nullable=True)  # Stored uploaded scan for workbench preloading & reporting

    status = Column(String(30), nullable=False, default="pending")  # pending | assigned | analyzed | signed_off
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class AIAnalysisRun(Base):
    __tablename__ = "ai_analysis_runs"

    id = Column(Integer, primary_key=True, index=True)
    appointment_id = Column(Integer, ForeignKey("appointments.id"), nullable=False, index=True)
    patient_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    run_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    module_type = Column(String(40), nullable=False)  # ovarian | retina | chest_xray
    ai_diagnosis = Column(String(120), nullable=False)
    ai_confidence = Column(Float, nullable=True)
    metrics_json = Column(Text, nullable=True)       # Probabilities & scalar morphometrics JSON
    raw_response_json = Column(Text, nullable=True)  # Full workbench JSON payload
    original_b64 = Column(Text, nullable=True)
    overlay_b64 = Column(Text, nullable=True)
    masks_json = Column(Text, nullable=True)         # Individual segmentation mask PNGs keyed by mask name

    # Doctor Sign-Off fields (Step 6 / Step 7)
    doctor_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    signoff_status = Column(String(30), nullable=False, default="pending_review")  # pending_review | confirmed | amended
    final_diagnosis = Column(String(120), nullable=True)
    doctor_notes = Column(Text, nullable=True)
    signed_off_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
