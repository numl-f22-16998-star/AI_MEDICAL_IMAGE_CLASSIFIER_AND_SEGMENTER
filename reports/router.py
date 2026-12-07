"""
Reports API and printable/downloadable patient-facing report router.

Strict Role Enforcement:
- Patient: can ONLY view and download finalized reports belonging to their own account.
- Doctor: can ONLY view finalized reports for appointments assigned to them.
- Admin: strictly denied (403) from clinical report views to preserve separation of duties.
"""

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

import reports.models  # noqa: F401 - register Report ORM model with Base.metadata
from appointments.models import AIAnalysisRun, Appointment
from auth.models import User
from auth.router import require_page_role, require_role
from database import get_db
from reports.models import Report

router = APIRouter(prefix="/reports", tags=["reports"])
REPORT_HTML = Path(__file__).resolve().parent / "report_view.html"

MEDICAL_DISCLAIMER = (
    "IMPORTANT MEDICAL DISCLAIMER: AI-generated classification labels, confidence scores, "
    "and segmentation overlays in this report are assistive clinical decision-support tools "
    "for research and evaluation only—not a standalone medical diagnosis. Final diagnostic "
    "interpretation and clinical responsibility rest solely with the signing physician."
)


def _assert_report_access(appt: Appointment, user: User) -> None:
    """Only the owning patient or assigned doctor may access clinical reports (Admin excluded)."""
    if user.role == "patient" and appt.patient_id == user.id:
        return
    if user.role == "doctor" and appt.assigned_doctor_id == user.id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have permission to view this report.",
    )


def _build_report_payload(appt: Appointment, run: AIAnalysisRun, db: Session, report_row: Report | None = None) -> dict:
    patient = db.query(User).filter(User.id == appt.patient_id).first() if appt.patient_id else None
    doctor = db.query(User).filter(User.id == (run.doctor_id or appt.assigned_doctor_id)).first()

    return {
        "report_id": (report_row.report_code if report_row else None) or f"RPT-{appt.id:04d}-{run.id:04d}",
        "generated_at": (
            report_row.created_at.isoformat()
            if (report_row and report_row.created_at)
            else (run.signed_off_at.isoformat() if run.signed_off_at else None)
        ),
        "patient": {
            "id": patient.id if patient else appt.patient_id,
            "full_name": appt.patient_full_name or (patient.full_name if patient else "Walk-in Patient"),
            "email": appt.patient_email or (patient.email if patient else None),
            "age": appt.patient_age,
            "gender": appt.patient_gender,
            "contact": appt.patient_contact or (patient.phone if patient else None),
        },
        "doctor": {
            "id": doctor.id if doctor else None,
            "full_name": doctor.full_name if doctor else "Assigned Physician",
            "specialty": doctor.specialty if doctor else None,
            "department": doctor.department if doctor else appt.department,
        },
        "appointment": {
            "id": appt.id,
            "department": appt.department,
            "module_type": appt.module_type,
            "preferred_date": appt.preferred_date,
            "symptoms_notes": appt.chief_complaint or appt.symptoms_notes,
            "image_filename": appt.image_filename,
            "status": appt.status,
        },
        "ai_results": {
            "run_id": run.id,
            "ai_diagnosis": (report_row.ai_classification if report_row else None) or run.ai_diagnosis,
            "ai_confidence": report_row.ai_confidence if report_row else run.ai_confidence,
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
        "medical_disclaimer": (report_row.medical_disclaimer if report_row else None) or MEDICAL_DISCLAIMER,
    }


def _get_signed_off_run(appointment_id: int, db: Session) -> tuple[Appointment, AIAnalysisRun, Report | None]:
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
    report_row = db.query(Report).filter(Report.appointment_id == appointment_id).first()
    return appt, run, report_row


@router.get("/health")
def reports_health():
    return {"module": "reports", "status": "ready"}


@router.get("/api/my")
def list_my_reports(
    current_patient: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    """Patient-only: list all finalized diagnostic reports belonging to the logged-in patient."""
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
            report_row = db.query(Report).filter(Report.appointment_id == appt.id).first()
            reports_list.append(_build_report_payload(appt, run, db, report_row))
    return {"reports": reports_list}


@router.get("/api/by-appointment/{appointment_id}")
def get_report_json(
    appointment_id: int,
    current_user: User = Depends(require_role("patient", "doctor")),
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    _assert_report_access(appt, current_user)
    appt, run, report_row = _get_signed_off_run(appointment_id, db)
    return {"report": _build_report_payload(appt, run, db, report_row)}


@router.get("/appointment/{appointment_id}", response_class=HTMLResponse)
def view_printable_report(
    appointment_id: int,
    current_user: User = Depends(require_page_role("patient", "doctor")),
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    _assert_report_access(appt, current_user)
    appt, run, report_row = _get_signed_off_run(appointment_id, db)

    report_payload = _build_report_payload(appt, run, db, report_row)
    html = REPORT_HTML.read_text(encoding="utf-8")
    safe_json = json.dumps(report_payload).replace("</", "<\\/")
    return html.replace("__REPORT_JSON__", safe_json)


@router.get("/appointment/{appointment_id}/download")
def download_report_html(
    appointment_id: int,
    current_user: User = Depends(require_role("patient", "doctor")),
    db: Session = Depends(get_db),
):
    """Download the finalized diagnostic report as a standalone HTML file."""
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    _assert_report_access(appt, current_user)
    appt, run, report_row = _get_signed_off_run(appointment_id, db)

    report_payload = _build_report_payload(appt, run, db, report_row)
    html = REPORT_HTML.read_text(encoding="utf-8")
    safe_json = json.dumps(report_payload).replace("</", "<\\/")
    rendered = html.replace("__REPORT_JSON__", safe_json)
    filename = f"{report_payload['report_id']}.html"
    return Response(
        content=rendered,
        media_type="text/html",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/preview", response_class=HTMLResponse)
def preview_report(_user: User = Depends(require_page_role("patient", "doctor"))):
    html = REPORT_HTML.read_text(encoding="utf-8")
    return html.replace("__REPORT_JSON__", "null")
