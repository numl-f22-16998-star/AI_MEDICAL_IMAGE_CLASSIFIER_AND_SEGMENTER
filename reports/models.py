"""
Diagnostic Report ORM model (`reports`).

Ties each generated patient-facing report to:
- `patient_id` (nullable for walk-in intake cases), `appointment_id`, `doctor_id`, `ai_run_id`
- `department` (`diabetic_retinopathy`, `ovarian_tumor`, `chest_xray`)
- AI classification, confidence, structured findings JSON, and segmentation images
- Doctor sign-off status, final diagnosis, clinical notes, mandatory disclaimer, and timestamps
"""

from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import validates

from database import Base, normalize_department


class Report(Base):
    __tablename__ = "reports"

    id = Column(Integer, primary_key=True, index=True)
    report_code = Column(String(40), unique=True, index=True, nullable=True)

    patient_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    appointment_id = Column(Integer, ForeignKey("appointments.id"), nullable=False, index=True)
    doctor_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    ai_run_id = Column(Integer, ForeignKey("ai_analysis_runs.id"), nullable=True, index=True)

    department = Column(String(50), nullable=False, index=True)  # diabetic_retinopathy | ovarian_tumor | chest_xray

    # AI Findings & Visual Outputs
    ai_classification = Column(String(120), nullable=True)
    ai_confidence = Column(Float, nullable=True)
    ai_findings_json = Column(Text, nullable=True)
    original_image_b64 = Column(Text, nullable=True)
    segmentation_overlay_b64 = Column(Text, nullable=True)
    segmentation_masks_json = Column(Text, nullable=True)

    # Doctor Verification & Structured Clinical Report Fields
    signing_doctor_name = Column(String(120), nullable=True)
    signoff_status = Column(String(30), nullable=False, default="pending_review")  # pending_review | confirmed | amended
    diagnosis_category = Column(String(80), nullable=True)
    final_diagnosis = Column(String(180), nullable=True)
    clinical_findings = Column(Text, nullable=True)
    doctor_notes = Column(Text, nullable=True)
    recommended_followup = Column(Text, nullable=True)
    signed_off_at = Column(DateTime, nullable=True)

    medical_disclaimer = Column(
        Text,
        nullable=False,
        default=(
            "IMPORTANT MEDICAL DISCLAIMER: AI-generated classification labels, confidence scores, "
            "and segmentation overlays in this report are assistive clinical decision-support tools "
            "for research and evaluation only—not a standalone medical diagnosis. Final diagnostic "
            "interpretation and clinical responsibility rest solely with the signing physician."
        ),
    )

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    @validates("department")
    def _validate_report_department(self, _key, value):
        normalized = normalize_department(value)
        if not normalized:
            raise ValueError(
                f"Invalid department '{value}'. Must be diabetic_retinopathy, ovarian_tumor, or chest_xray."
            )
        return normalized
