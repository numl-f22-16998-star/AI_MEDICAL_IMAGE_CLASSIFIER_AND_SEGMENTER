"""
Appointment and AIAnalysisRun ORM models.

Supports:
- Both authenticated registered patients (`patient_id`) and new/walk-in patient intake
  (`patient_full_name`, `patient_age`, `patient_gender`, `patient_contact`, `patient_email`,
  `chief_complaint`) where `patient_id` is nullable.
- Canonical clinical departments (`diabetic_retinopathy`, `ovarian_tumor`, `chest_xray`)
  automatically synced with legacy `module_type` (`retina`, `ovarian`, `chest_xray`).
- Preferred doctor (`preferred_doctor_id`), admin triage assignment (`assigned_doctor_id` /
  `doctor_id` synonym, `assigned_by_admin_id`), and status lifecycle
  (`pending_assignment` | `pending` | `assigned` | `analyzed` | `signed_off` | `completed` | `cancelled`).
"""

from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import synonym, validates

from database import Base, DEPARTMENT_TO_MODULE, MODULE_TO_DEPARTMENT, normalize_department

APPOINTMENT_STATUSES = (
    "pending_assignment",
    "pending",
    "assigned",
    "analyzed",
    "signed_off",
    "completed",
    "cancelled",
)


class Appointment(Base):
    __tablename__ = "appointments"

    id = Column(Integer, primary_key=True, index=True)

    # Patient linkage (nullable for unauthenticated / new patient intake)
    patient_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    patient_full_name = Column(String(120), nullable=True)
    patient_age = Column(Integer, nullable=True)
    patient_gender = Column(String(30), nullable=True)
    patient_contact = Column(String(180), nullable=True)
    patient_email = Column(String(180), nullable=True)

    # Doctor selection & Admin assignment
    preferred_doctor_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    assigned_doctor_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    # Backward-compatible ORM alias so existing queries/assignments on `Appointment.doctor_id` map to `assigned_doctor_id`
    doctor_id = synonym("assigned_doctor_id")
    assigned_by_admin_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    # Clinical department & corresponding AI workbench module
    department = Column(String(50), nullable=False, default="ovarian_tumor", index=True)
    module_type = Column(String(40), nullable=True)  # ovarian | retina | chest_xray
    preferred_date = Column(String(40), nullable=False)
    chief_complaint = Column(Text, nullable=True)
    symptoms_notes = Column(Text, nullable=True)

    # Uploaded medical image payload
    image_filename = Column(String(255), nullable=True)
    image_data_b64 = Column(Text, nullable=True)

    status = Column(
        String(30),
        nullable=False,
        default="pending_assignment",
        index=True,
    )  # pending_assignment | pending | assigned | analyzed | signed_off | completed | cancelled
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    @validates("department")
    def _sync_from_department(self, _key, value):
        normalized = normalize_department(value)
        if not normalized:
            raise ValueError(
                f"Invalid department '{value}'. Must be diabetic_retinopathy, ovarian_tumor, or chest_xray."
            )
        if not getattr(self, "_syncing_dept", False):
            self._syncing_dept = True
            try:
                self.module_type = DEPARTMENT_TO_MODULE[normalized]
            finally:
                self._syncing_dept = False
        return normalized

    @validates("module_type")
    def _sync_from_module_type(self, _key, value):
        if value is None:
            return None
        cleaned = value.strip().lower()
        dept = MODULE_TO_DEPARTMENT.get(cleaned)
        if dept:
            if not getattr(self, "_syncing_dept", False):
                self._syncing_dept = True
                try:
                    self.department = dept
                finally:
                    self._syncing_dept = False
            return DEPARTMENT_TO_MODULE[dept]
        return cleaned


class AIAnalysisRun(Base):
    __tablename__ = "ai_analysis_runs"

    id = Column(Integer, primary_key=True, index=True)
    appointment_id = Column(Integer, ForeignKey("appointments.id"), nullable=False, index=True)
    patient_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    run_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    department = Column(String(50), nullable=False, default="ovarian_tumor", index=True)
    module_type = Column(String(40), nullable=False)  # ovarian | retina | chest_xray
    ai_diagnosis = Column(String(120), nullable=False)
    ai_confidence = Column(Float, nullable=True)
    metrics_json = Column(Text, nullable=True)       # Probabilities & scalar morphometrics JSON
    raw_response_json = Column(Text, nullable=True)  # Full workbench JSON payload
    original_b64 = Column(Text, nullable=True)
    overlay_b64 = Column(Text, nullable=True)
    masks_json = Column(Text, nullable=True)         # Individual segmentation mask PNGs keyed by mask name

    # Doctor Sign-Off fields (structured clinical report fields saved separately from AI metrics)
    doctor_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    signoff_status = Column(String(30), nullable=False, default="pending_review")  # pending_review | confirmed | amended
    diagnosis_category = Column(String(80), nullable=True)  # Normal | Abnormal — Specific Condition | Further Investigation Required
    final_diagnosis = Column(String(180), nullable=True)
    clinical_findings = Column(Text, nullable=True)
    doctor_notes = Column(Text, nullable=True)              # Doctor's Remarks & Clinical Advice
    recommended_followup = Column(Text, nullable=True)
    signed_off_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    @validates("department")
    def _sync_run_department(self, _key, value):
        normalized = normalize_department(value)
        if not normalized:
            raise ValueError(f"Invalid department '{value}'.")
        if not getattr(self, "_syncing_dept", False):
            self._syncing_dept = True
            try:
                self.module_type = DEPARTMENT_TO_MODULE[normalized]
            finally:
                self._syncing_dept = False
        return normalized

    @validates("module_type")
    def _sync_run_module(self, _key, value):
        if value is None:
            return None
        cleaned = value.strip().lower()
        dept = MODULE_TO_DEPARTMENT.get(cleaned)
        if dept:
            if not getattr(self, "_syncing_dept", False):
                self._syncing_dept = True
                try:
                    self.department = dept
                finally:
                    self._syncing_dept = False
            return DEPARTMENT_TO_MODULE[dept]
        return cleaned
