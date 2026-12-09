"""
AI Modules router (Strictly Doctor-only).

Responsibilities:
- Serves each converted HTML workbench (`/ai/{module_name}`) ONLY to `doctor` users.
- Proxies inference (`POST /ai/{module_name}/predict`) to the original Hugging Face Space
  FastAPI endpoints without altering model inputs/outputs.
- Persists every completed AI analysis run (`POST /ai/{module_name}/runs`) linked to the
  assigned doctor's `appointment_id` and `patient_id`.
- Allows ONLY the assigned Doctor to confirm or amend AI findings (`PATCH /ai/runs/{run_id}/signoff`),
  generating/updating the finalized `Report` row in `reports`.
"""

import base64
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel
from sqlalchemy.orm import Session

from appointments.models import AIAnalysisRun, Appointment
from auth.models import User
from auth.router import require_page_role, require_role
from database import MODULE_TO_DEPARTMENT, get_db
from reports.models import Report

router = APIRouter(prefix="/ai", tags=["ai_modules"])
MODULES_DIR = Path(__file__).resolve().parent

WORKBENCH_HTML = {
    "ovarian": MODULES_DIR / "ovarian_module.html",
    "retina": MODULES_DIR / "retina_module.html",
    "chest_xray": MODULES_DIR / "chest_xray_module.html",
}

WORKBENCH_ASSETS = {
    "ovarian_module.js": MODULES_DIR / "ovarian_module.js",
    "retina_module.js": MODULES_DIR / "retina_module.js",
    "chest_xray_module.js": MODULES_DIR / "chest_xray_module.js",
    "hms_bridge.js": MODULES_DIR / "hms_bridge.js",
    "medaxis-logo.png": MODULES_DIR / "medaxis-logo.png",
    "medaxis-consultation.jpg": MODULES_DIR / "medaxis-consultation.jpg",
    "medaxis-landing.css": MODULES_DIR / "medaxis-landing.css",
    "consultation-placeholder.svg": MODULES_DIR / "consultation-placeholder.svg",
}

UPSTREAM_ENDPOINTS = {
    "ovarian": "https://suleman87-ovarian-fastapi-backend.hf.space/predict",
    "retina": "https://suleman87-drr-fastapi-backend.hf.space/predict",
    "chest_xray": "https://suleman87-ovarian-fastapi-backend.hf.space/predict_xray",
}

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


class SaveRunRequest(BaseModel):
    appointment_id: int
    ai_diagnosis: str
    ai_confidence: Optional[float] = None
    metrics: Optional[dict[str, Any]] = None
    raw_response: Optional[dict[str, Any]] = None
    original_b64: Optional[str] = None
    overlay_b64: Optional[str] = None
    masks: Optional[dict[str, str]] = None


class SignOffRequest(BaseModel):
    action: str  # "confirm" | "amend"
    diagnosis_category: Optional[str] = None
    final_diagnosis: Optional[str] = None
    clinical_findings: Optional[str] = None
    doctor_notes: Optional[str] = None
    doctor_remarks: Optional[str] = None
    recommended_followup: Optional[str] = None


def _validate_image_bytes(raw_bytes: bytes, filename: str) -> None:
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing or empty image file.")
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext and ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported image extension '{ext}'. Allowed: PNG, JPG, JPEG, WEBP, BMP.",
        )
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or corrupted image file. Unable to decode image bytes.",
        ) from exc


def _decode_data_url(data_url: str) -> tuple[bytes, str]:
    if "," in data_url and data_url.startswith("data:"):
        header, b64_part = data_url.split(",", 1)
        mime = header.split(";")[0].replace("data:", "") or "image/png"
        return base64.b64decode(b64_part), mime
    return base64.b64decode(data_url), "image/png"


def _serialize_run(run: AIAnalysisRun, db: Session) -> dict:
    doctor = db.query(User).filter(User.id == run.doctor_id).first() if run.doctor_id else None
    runner = db.query(User).filter(User.id == run.run_by_user_id).first() if run.run_by_user_id else None
    return {
        "id": run.id,
        "appointment_id": run.appointment_id,
        "patient_id": run.patient_id,
        "run_by_user_id": run.run_by_user_id,
        "run_by_name": runner.full_name if runner else None,
        "department": run.department,
        "module_type": run.module_type,
        "ai_diagnosis": run.ai_diagnosis,
        "ai_confidence": run.ai_confidence,
        "metrics": json.loads(run.metrics_json) if run.metrics_json else {},
        "original_b64": run.original_b64,
        "overlay_b64": run.overlay_b64,
        "masks": json.loads(run.masks_json) if run.masks_json else {},
        "doctor_id": run.doctor_id,
        "doctor_name": doctor.full_name if doctor else None,
        "signoff_status": run.signoff_status,
        "diagnosis_category": run.diagnosis_category,
        "final_diagnosis": run.final_diagnosis,
        "clinical_findings": run.clinical_findings,
        "doctor_notes": run.doctor_notes,
        "recommended_followup": run.recommended_followup,
        "signed_off_at": run.signed_off_at.isoformat() if run.signed_off_at else None,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


@router.get("/hms_theme.css")
def get_hms_theme():
    return FileResponse(MODULES_DIR / "hms_theme.css", media_type="text/css")


@router.get("/assets/{filename}")
def get_module_js(filename: str):
    path = WORKBENCH_ASSETS.get(filename)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Module script not found")
    media_type = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".svg": "image/svg+xml",
        ".css": "text/css",
    }.get(path.suffix.lower(), "application/javascript")
    return FileResponse(path, media_type=media_type)


@router.get("/runs/by-appointment/{appointment_id}")
def get_runs_for_appointment(
    appointment_id: int,
    current_doctor: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    """Retrieve AI runs for an appointment assigned to the logged-in doctor."""
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")

    if appt.assigned_doctor_id != current_doctor.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Case not assigned to you.")

    runs = (
        db.query(AIAnalysisRun)
        .filter(AIAnalysisRun.appointment_id == appointment_id)
        .order_by(AIAnalysisRun.created_at.desc(), AIAnalysisRun.id.desc())
        .all()
    )
    return {"runs": [_serialize_run(r, db) for r in runs]}


@router.patch("/runs/{run_id}/signoff")
def signoff_ai_run(
    run_id: int,
    payload: SignOffRequest,
    current_doctor: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    """
    Assigned Doctor confirms or amends AI findings and generates/updates the finalized Report.
    """
    run = db.query(AIAnalysisRun).filter(AIAnalysisRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI analysis run not found.")

    appt = db.query(Appointment).filter(Appointment.id == run.appointment_id).first()
    if not appt or appt.assigned_doctor_id != current_doctor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the assigned doctor can sign off on this case.",
        )

    action = payload.action.strip().lower()
    if action not in {"confirm", "amend"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Sign-off action must be 'confirm' or 'amend'.",
        )

    if action == "amend" and not (payload.final_diagnosis and payload.final_diagnosis.strip()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Amended sign-off requires a non-empty final_diagnosis.",
        )

    now = datetime.now(timezone.utc)
    final_diag = (
        payload.final_diagnosis.strip()
        if (payload.final_diagnosis and payload.final_diagnosis.strip())
        else run.ai_diagnosis
    )
    diag_category = payload.diagnosis_category.strip() if payload.diagnosis_category and payload.diagnosis_category.strip() else None
    findings = payload.clinical_findings.strip() if payload.clinical_findings and payload.clinical_findings.strip() else None
    remarks_raw = payload.doctor_remarks if payload.doctor_remarks is not None else payload.doctor_notes
    notes = remarks_raw.strip() if remarks_raw and remarks_raw.strip() else None
    followup = payload.recommended_followup.strip() if payload.recommended_followup and payload.recommended_followup.strip() else None
    signoff_state = "confirmed" if action == "confirm" else "amended"

    run.doctor_id = current_doctor.id
    run.signoff_status = signoff_state
    run.diagnosis_category = diag_category
    run.final_diagnosis = final_diag
    run.clinical_findings = findings
    run.doctor_notes = notes
    run.recommended_followup = followup
    run.signed_off_at = now

    appt.status = "signed_off"
    appt.updated_at = now

    # Persist or update the official patient-facing Report separately from raw AI telemetry
    report = db.query(Report).filter(Report.appointment_id == appt.id).first()
    if not report:
        report = Report(
            report_code=f"RPT-{appt.id:04d}-{run.id:04d}",
            patient_id=appt.patient_id,
            appointment_id=appt.id,
            doctor_id=current_doctor.id,
            ai_run_id=run.id,
            department=appt.department,
        )
        db.add(report)

    report.doctor_id = current_doctor.id
    report.signing_doctor_name = current_doctor.full_name
    report.ai_run_id = run.id
    report.department = appt.department
    report.ai_classification = run.ai_diagnosis
    report.ai_confidence = run.ai_confidence
    report.ai_findings_json = run.metrics_json
    report.original_image_b64 = run.original_b64 or appt.image_data_b64
    report.segmentation_overlay_b64 = run.overlay_b64
    report.segmentation_masks_json = run.masks_json
    report.signoff_status = signoff_state
    report.diagnosis_category = diag_category
    report.final_diagnosis = final_diag
    report.clinical_findings = findings
    report.doctor_notes = notes
    report.recommended_followup = followup
    report.signed_off_at = now
    report.updated_at = now

    db.commit()
    db.refresh(run)
    return {
        "run": _serialize_run(run, db),
        "appointment_status": appt.status,
        "report_code": report.report_code,
        "signing_doctor_name": current_doctor.full_name,
        "department": appt.department,
        "signed_off_at": now.isoformat(),
    }


@router.post("/{module_name}/predict")
async def proxy_workbench_predict(
    module_name: str,
    file: Optional[UploadFile] = File(None),
    appointment_id: Optional[int] = Form(None),
    current_doctor: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    """
    Doctor-only proxy forwarding `multipart/form-data` (`file`) to the module's Hugging Face endpoint.
    """
    upstream_url = UPSTREAM_ENDPOINTS.get(module_name)
    if not upstream_url:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown AI module: {module_name}")

    if file is not None and file.filename:
        raw_bytes = await file.read()
        filename = file.filename
        content_type = file.content_type or "image/png"
        _validate_image_bytes(raw_bytes, filename)
    elif appointment_id is not None:
        appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
        if not appt:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
        if appt.assigned_doctor_id != current_doctor.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Appointment not assigned to you.")
        if not appt.image_data_b64:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No medical image uploaded for this appointment. Please upload a scan image.",
            )
        raw_bytes, content_type = _decode_data_url(appt.image_data_b64)
        filename = appt.image_filename or f"{module_name}_case_{appt.id}.png"
        _validate_image_bytes(raw_bytes, filename)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing image file. Upload an image or link an appointment with an uploaded scan.",
        )

    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            upstream_res = await client.post(
                upstream_url,
                files={"file": (filename, raw_bytes, content_type)},
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Upstream AI model timed out (Hugging Face cold-start may still be warming up). Please retry.",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to reach upstream AI model server: {exc}",
        ) from exc

    if upstream_res.status_code >= 400:
        raise HTTPException(
            status_code=upstream_res.status_code,
            detail=f"Upstream AI server returned HTTP {upstream_res.status_code}: {upstream_res.text[:300]}",
        )

    return upstream_res.json()


@router.post("/{module_name}/runs", status_code=status.HTTP_201_CREATED)
def save_ai_run(
    module_name: str,
    payload: SaveRunRequest,
    current_doctor: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    """Doctor-only endpoint saving an AI workbench analysis run linked to an assigned case."""
    if module_name not in UPSTREAM_ENDPOINTS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown AI module: {module_name}")

    appt = db.query(Appointment).filter(Appointment.id == payload.appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked appointment not found.")

    if appt.assigned_doctor_id != current_doctor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only save AI runs for appointments assigned to you.",
        )

    raw_summary = json.dumps(payload.raw_response) if payload.raw_response is not None else None
    now = datetime.now(timezone.utc)
    run = AIAnalysisRun(
        appointment_id=appt.id,
        patient_id=appt.patient_id,
        run_by_user_id=current_doctor.id,
        department=MODULE_TO_DEPARTMENT[module_name],
        module_type=module_name,
        ai_diagnosis=payload.ai_diagnosis,
        ai_confidence=payload.ai_confidence,
        metrics_json=json.dumps(payload.metrics or {}),
        raw_response_json=raw_summary,
        original_b64=payload.original_b64 or appt.image_data_b64,
        overlay_b64=payload.overlay_b64,
        masks_json=json.dumps(payload.masks or {}),
        doctor_id=current_doctor.id,
        signoff_status="pending_review",
        created_at=now,
    )
    db.add(run)

    if appt.status in {"pending", "pending_assignment", "assigned"}:
        appt.status = "analyzed"
    appt.updated_at = now

    db.commit()
    db.refresh(run)
    return {"run": _serialize_run(run, db), "appointment_status": appt.status}


@router.get("/{module_name}", response_class=HTMLResponse)
def serve_workbench(
    module_name: str,
    _doctor: User = Depends(require_page_role("doctor")),
):
    path = WORKBENCH_HTML.get(module_name)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail=f"Unknown AI module: {module_name}")
    return path.read_text(encoding="utf-8")
