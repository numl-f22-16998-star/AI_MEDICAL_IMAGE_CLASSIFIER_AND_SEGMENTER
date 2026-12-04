"""
Reports API and printable patient-facing report router.

Generates a clinical report only after an appointment has at least one AI analysis run
that has been confirmed or amended (signed off) by the assigned Doctor.
Includes:
- Patient & Appointment details
- Original medical image
- AI classification, confidence score, and workbench metrics/probabilities
- Segmentation overlay & individual lesion masks
- Doctor sign-off verdict, notes, physician name/specialty, and timestamp
- Mandatory Medical Disclaimer
"""

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from appointments.models import AIAnalysisRun, Appointment
from auth.models import User
from auth.router import get_current_user, require_role
from database import get_db

router = APIRouter(prefix="/reports", tags=["reports"])
REPORT_HTML = Path(__file__).resolve().parent / "report_view.html"

MEDICAL_DISCLAIMER = (
    "IMPORTANT MEDICAL DISCLAIMER: AI-generated classification labels, confidence scores, "
    "and segmentation overlays in this report are assistive clinical decision-support tools "
    "for research and evaluation only—not a standalone medical diagnosis. Final diagnostic "
    "interpretation and clinical responsibility rest solely with the signing physician."
)


def _assert_report_access(appt: Appointment, user: User) -> None:
    if user.role == "admin":
        return
    if user.role == "patient" and appt.patient_id == user.id:
        return
    if user.role == "doctor" and appt.doctor_id == user.id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have permission to view this report.",
    )


def _build_report_payload(appt: Appointment, run: AIAnalysisRun, db: Session) -> dict:
    patient = db.query(User).filter(User.id == appt.patient_id).first()
    doctor = db.query(User).filter(User.id == (run.doctor_id or appt.doctor_id)).first()

    return {
        "report_id": f"RPT-{appt.id:04d}-{run.id:04d}",
        "generated_at": run.signed_off_at.isoformat() if run.signed_off_at else None,
        "patient": {
            "id": patient.id if patient else appt.patient_id,
            "full_name": patient.full_name if patient else "Unknown Patient",
            "email": patient.email if patient else None,
        },
        "doctor": {
            "id": doctor.id if doctor else None,
            "full_name": doctor.full_name if doctor else "Assigned Physician",
            "specialty": doctor.specialty if doctor else None,
        },
        "appointment": {
            "id": appt.id,
            "module_type": appt.module_type,
            "preferred_date": appt.preferred_date,
            "symptoms_notes": appt.symptoms_notes,
            "image_filename": appt.image_filename,
            "status": appt.status,
        },
        "ai_results": {
            "run_id": run.id,
            "ai_diagnosis": run.ai_diagnosis,
            "ai_confidence": run.ai_confidence,
            "metrics": json.loads(run.metrics_json) if run.metrics_json else {},
            "original_b64": run.original_b64 or appt.image_data_b64,
            "overlay_b64": run.overlay_b64,
            "masks": json.loads(run.masks_json) if run.masks_json else {},
            "created_at": run.created_at.isoformat() if run.created_at else None,
        },
        "doctor_signoff": {
            "signoff_status": run.signoff_status,
            "final_diagnosis": run.final_diagnosis or run.ai_diagnosis,
            "doctor_notes": run.doctor_notes,
            "signed_off_at": run.signed_off_at.isoformat() if run.signed_off_at else None,
            "signed_by_name": doctor.full_name if doctor else "Assigned Physician",
        },
        "medical_disclaimer": MEDICAL_DISCLAIMER,
    }


def _get_signed_off_run(appointment_id: int, db: Session) -> tuple[Appointment, AIAnalysisRun]:
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")

    run = (
        db.query(AIAnalysisRun)
        .filter(
            AIAnalysisRun.appointment_id == appointment_id,
            AIAnalysisRun.signoff_status.in_(["confirmed", "amended"]),
        )
        .order_by(AIAnalysisRun.signed_off_at.desc(), AIAnalysisRun.id.desc())
        .first()
    )
    if not run:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Report is not ready yet. Both AI analysis and doctor sign-off are required.",
        )
    return appt, run


@router.get("/health")
def reports_health():
    return {"module": "reports", "status": "ready"}


@router.get("/api/my")
def list_my_reports(
    current_patient: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    """List all doctor-signed diagnostic reports belonging to the authenticated patient."""
    appts = (
        db.query(Appointment)
        .filter(Appointment.patient_id == current_patient.id, Appointment.status == "signed_off")
        .order_by(Appointment.updated_at.desc())
        .all()
    )
    reports_list = []
    for appt in appts:
        run = (
            db.query(AIAnalysisRun)
            .filter(
                AIAnalysisRun.appointment_id == appt.id,
                AIAnalysisRun.signoff_status.in_(["confirmed", "amended"]),
            )
            .order_by(AIAnalysisRun.signed_off_at.desc(), AIAnalysisRun.id.desc())
            .first()
        )
        if run:
            reports_list.append(_build_report_payload(appt, run, db))
    return {"reports": reports_list}


@router.get("/api/by-appointment/{appointment_id}")
def get_report_json(
    appointment_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return full structured report JSON after AI analysis and doctor sign-off."""
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    _assert_report_access(appt, current_user)
    appt, run = _get_signed_off_run(appointment_id, db)
    return {"report": _build_report_payload(appt, run, db)}


@router.get("/appointment/{appointment_id}", response_class=HTMLResponse)
def view_printable_report(
    appointment_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Render the printable HTML patient diagnostic report hydrated with signed-off data."""
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    _assert_report_access(appt, current_user)
    appt, run = _get_signed_off_run(appointment_id, db)

    report_payload = _build_report_payload(appt, run, db)
    html = REPORT_HTML.read_text(encoding="utf-8")
    safe_json = json.dumps(report_payload).replace("</", "<\\/")
    return html.replace("__REPORT_JSON__", safe_json)


@router.get("/preview", response_class=HTMLResponse)
def preview_report(_user: User = Depends(require_role("patient", "doctor", "admin"))):
    html = REPORT_HTML.read_text(encoding="utf-8")
    return html.replace("__REPORT_JSON__", "null")
