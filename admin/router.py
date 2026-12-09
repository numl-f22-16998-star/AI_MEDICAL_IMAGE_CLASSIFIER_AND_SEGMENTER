"""
Admin Operations router (Strictly Admin-only).

Responsibilities (purely administrative—no clinical AI diagnosis or report signing):
1. Doctor Management: create, edit details/department, activate/deactivate, delete.
2. Patient Management: create, edit details, activate/deactivate, delete.
3. Appointment Triage: view appointments and assign/reassign a doctor or update status.
4. System Settings: read and update `system_settings`.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import admin.models  # noqa: F401 - register SystemSetting with Base.metadata
from admin.models import SystemSetting
from appointments.models import AIAnalysisRun, Appointment
from auth.models import User
from auth.router import _user_to_dict, hash_password, require_page_role, require_role
from database import DEPARTMENTS, get_db, normalize_department
from reports.models import Report

router = APIRouter(prefix="/admin", tags=["admin"])
PANEL_HTML = Path(__file__).resolve().parent / "panel.html"

DEFAULT_SETTINGS = [
    ("hospital_name", "Medaxis", "Display name shown across Medaxis portals"),
    (
        "medical_disclaimer",
        "IMPORTANT MEDICAL DISCLAIMER: AI-generated classification labels, confidence scores, "
        "and segmentation overlays in this report are assistive clinical decision-support tools "
        "for research and evaluation only—not a standalone medical diagnosis. Final diagnostic "
        "interpretation and clinical responsibility rest solely with the signing physician.",
        "Mandatory disclaimer rendered on AI outputs and patient reports",
    ),
    ("allow_public_intake", "true", "Allow unauthenticated/new patient intake appointment bookings"),
    ("default_appointment_status", "pending_assignment", "Initial status for newly submitted appointments"),
]


def seed_default_settings(db: Session) -> None:
    """Ensure baseline system settings rows exist in `system_settings`."""
    changed = False
    for key, val, desc in DEFAULT_SETTINGS:
        existing = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if not existing:
            db.add(SystemSetting(key=key, value=val, description=desc))
            changed = True
        elif key == "hospital_name" and existing.value == "AI Diagnostic Hospital Management System":
            # Keep an administrator's custom value, but upgrade the legacy default branding.
            existing.value = val
            existing.description = desc
            changed = True
    if changed:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------
class AdminDoctorCreate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=6, max_length=128)
    department: str = Field(..., min_length=2, max_length=50)
    specialty: Optional[str] = Field(None, max_length=120)
    phone: Optional[str] = Field(None, max_length=40)
    is_active: bool = True


class AdminDoctorUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    email: Optional[str] = Field(None, min_length=5, max_length=180)
    password: Optional[str] = Field(None, min_length=6, max_length=128)
    department: Optional[str] = Field(None, min_length=2, max_length=50)
    specialty: Optional[str] = Field(None, max_length=120)
    phone: Optional[str] = Field(None, max_length=40)
    is_active: Optional[bool] = None


class StatusToggleRequest(BaseModel):
    is_active: bool


class AdminPatientCreate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=6, max_length=128)
    phone: Optional[str] = Field(None, max_length=40)
    is_active: bool = True


class AdminPatientUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    email: Optional[str] = Field(None, min_length=5, max_length=180)
    password: Optional[str] = Field(None, min_length=6, max_length=128)
    phone: Optional[str] = Field(None, max_length=40)
    is_active: Optional[bool] = None


class AdminAssignDoctorRequest(BaseModel):
    doctor_id: int


class AdminAppointmentStatusRequest(BaseModel):
    status: str


class SettingsUpdateRequest(BaseModel):
    settings: dict[str, str]


# ---------------------------------------------------------------------------
# HTML Admin Panel
# ---------------------------------------------------------------------------
@router.get("/", response_class=HTMLResponse)
def admin_panel(current_user: User = Depends(require_page_role("admin"))):
    html = PANEL_HTML.read_text(encoding="utf-8")
    return html.replace("__ADMIN_NAME__", current_user.full_name)


# ---------------------------------------------------------------------------
# Doctor Management (Admin-only)
# ---------------------------------------------------------------------------
@router.get("/api/doctors")
def admin_list_doctors(
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    doctors = db.query(User).filter(User.role == "doctor").order_by(User.id.asc()).all()
    return {"doctors": [_user_to_dict(d) for d in doctors], "departments": DEPARTMENTS}


@router.post("/api/doctors", status_code=status.HTTP_201_CREATED)
def admin_create_doctor(
    payload: AdminDoctorCreate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered.")

    dept = normalize_department(payload.department)
    if not dept:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid department '{payload.department}'. Allowed: {', '.join(DEPARTMENTS.keys())}.",
        )

    doc = User(
        full_name=payload.full_name.strip(),
        email=email,
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        role="doctor",
        department=dept,
        specialty=(payload.specialty.strip() if payload.specialty else DEPARTMENTS[dept]),
        is_active=payload.is_active,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return {"doctor": _user_to_dict(doc)}


@router.patch("/api/doctors/{doctor_id}")
def admin_update_doctor(
    doctor_id: int,
    payload: AdminDoctorUpdate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    doc = db.query(User).filter(User.id == doctor_id, User.role == "doctor").first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Doctor not found.")

    if payload.email is not None:
        new_email = payload.email.strip().lower()
        conflict = db.query(User).filter(User.email == new_email, User.id != doctor_id).first()
        if conflict:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already in use.")
        doc.email = new_email
    if payload.full_name is not None:
        doc.full_name = payload.full_name.strip()
    if payload.phone is not None:
        doc.phone = payload.phone.strip() or None
    if payload.department is not None:
        dept = normalize_department(payload.department)
        if not dept:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid department.")
        doc.department = dept
    if payload.specialty is not None:
        doc.specialty = payload.specialty.strip() or None
    if payload.is_active is not None:
        doc.is_active = payload.is_active
    if payload.password is not None:
        doc.password_hash = hash_password(payload.password)

    doc.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(doc)
    return {"doctor": _user_to_dict(doc)}


@router.patch("/api/doctors/{doctor_id}/status")
def admin_toggle_doctor_status(
    doctor_id: int,
    payload: StatusToggleRequest,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    doc = db.query(User).filter(User.id == doctor_id, User.role == "doctor").first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Doctor not found.")
    doc.is_active = payload.is_active
    doc.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(doc)
    return {"doctor": _user_to_dict(doc)}


@router.delete("/api/doctors/{doctor_id}")
def admin_delete_doctor(
    doctor_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    doc = db.query(User).filter(User.id == doctor_id, User.role == "doctor").first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Doctor not found.")

    # Safely detach references so PostgreSQL/SQLite FK constraints remain valid
    db.query(Appointment).filter(Appointment.assigned_doctor_id == doctor_id).update(
        {"assigned_doctor_id": None, "status": "pending_assignment"},
        synchronize_session=False,
    )
    db.query(Appointment).filter(Appointment.preferred_doctor_id == doctor_id).update(
        {"preferred_doctor_id": None},
        synchronize_session=False,
    )
    db.query(AIAnalysisRun).filter(AIAnalysisRun.doctor_id == doctor_id).update(
        {"doctor_id": None},
        synchronize_session=False,
    )
    db.query(AIAnalysisRun).filter(AIAnalysisRun.run_by_user_id == doctor_id).delete(synchronize_session=False)
    db.query(Report).filter(Report.doctor_id == doctor_id).update(
        {"doctor_id": None},
        synchronize_session=False,
    )
    db.delete(doc)
    db.commit()
    return {"deleted": True, "doctor_id": doctor_id}


# ---------------------------------------------------------------------------
# Patient Management (Admin-only)
# ---------------------------------------------------------------------------
@router.get("/api/patients")
def admin_list_patients(
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    patients = db.query(User).filter(User.role == "patient").order_by(User.id.asc()).all()
    return {"patients": [_user_to_dict(p) for p in patients]}


@router.post("/api/patients", status_code=status.HTTP_201_CREATED)
def admin_create_patient(
    payload: AdminPatientCreate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered.")

    patient = User(
        full_name=payload.full_name.strip(),
        email=email,
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        role="patient",
        is_active=payload.is_active,
    )
    db.add(patient)
    db.commit()
    db.refresh(patient)
    return {"patient": _user_to_dict(patient)}


@router.patch("/api/patients/{patient_id}")
def admin_update_patient(
    patient_id: int,
    payload: AdminPatientUpdate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    patient = db.query(User).filter(User.id == patient_id, User.role == "patient").first()
    if not patient:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found.")

    if payload.email is not None:
        new_email = payload.email.strip().lower()
        conflict = db.query(User).filter(User.email == new_email, User.id != patient_id).first()
        if conflict:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already in use.")
        patient.email = new_email
    if payload.full_name is not None:
        patient.full_name = payload.full_name.strip()
    if payload.phone is not None:
        patient.phone = payload.phone.strip() or None
    if payload.is_active is not None:
        patient.is_active = payload.is_active
    if payload.password is not None:
        patient.password_hash = hash_password(payload.password)

    patient.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(patient)
    return {"patient": _user_to_dict(patient)}


@router.delete("/api/patients/{patient_id}")
def admin_delete_patient(
    patient_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    patient = db.query(User).filter(User.id == patient_id, User.role == "patient").first()
    if not patient:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found.")

    appt_ids = [a.id for a in db.query(Appointment.id).filter(Appointment.patient_id == patient_id).all()]
    if appt_ids:
        db.query(Report).filter(Report.appointment_id.in_(appt_ids)).delete(synchronize_session=False)
        db.query(AIAnalysisRun).filter(AIAnalysisRun.appointment_id.in_(appt_ids)).delete(synchronize_session=False)
        db.query(Appointment).filter(Appointment.id.in_(appt_ids)).delete(synchronize_session=False)

    db.query(Report).filter(Report.patient_id == patient_id).delete(synchronize_session=False)
    db.query(AIAnalysisRun).filter(AIAnalysisRun.patient_id == patient_id).delete(synchronize_session=False)
    db.delete(patient)
    db.commit()
    return {"deleted": True, "patient_id": patient_id}


# ---------------------------------------------------------------------------
# Appointment Triage & Assignment (Admin-only, metadata without clinical scans)
# ---------------------------------------------------------------------------
@router.get("/api/appointments")
def admin_list_appointments(
    department: Optional[str] = None,
    status: Optional[str] = None,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    query = db.query(Appointment)
    if department:
        dept = normalize_department(department)
        if dept:
            query = query.filter(Appointment.department == dept)
    if status:
        query = query.filter(Appointment.status == status.strip().lower())

    rows = query.order_by(Appointment.created_at.desc(), Appointment.id.desc()).all()
    items = []
    for a in rows:
        patient = db.query(User).filter(User.id == a.patient_id).first() if a.patient_id else None
        assigned_doc = db.query(User).filter(User.id == a.assigned_doctor_id).first() if a.assigned_doctor_id else None
        preferred_doc = db.query(User).filter(User.id == a.preferred_doctor_id).first() if a.preferred_doctor_id else None
        items.append({
            "id": a.id,
            "patient_id": a.patient_id,
            "patient_name": a.patient_full_name or (patient.full_name if patient else "Walk-in Patient"),
            "patient_age": a.patient_age,
            "patient_gender": a.patient_gender,
            "patient_contact": a.patient_contact or (patient.phone if patient else None),
            "patient_email": a.patient_email or (patient.email if patient else None),
            "department": a.department,
            "module_type": a.module_type,
            "preferred_date": a.preferred_date,
            "chief_complaint": a.chief_complaint or a.symptoms_notes,
            "preferred_doctor_id": a.preferred_doctor_id,
            "preferred_doctor_name": preferred_doc.full_name if preferred_doc else None,
            "assigned_doctor_id": a.assigned_doctor_id,
            "doctor_name": assigned_doc.full_name if assigned_doc else None,
            "has_image": bool(a.image_data_b64),
            "status": a.status,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        })
    return {"appointments": items}


@router.patch("/api/appointments/{appointment_id}/assign")
def admin_assign_or_reassign_doctor(
    appointment_id: int,
    payload: AdminAssignDoctorRequest,
    current_admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")

    doctor = db.query(User).filter(
        User.id == payload.doctor_id,
        User.role == "doctor",
        User.is_active.is_(True),
    ).first()
    if not doctor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active doctor account not found.")

    appt.assigned_doctor_id = doctor.id
    appt.assigned_by_admin_id = current_admin.id
    if appt.status in {"pending", "pending_assignment", "assigned"}:
        appt.status = "assigned"
    appt.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(appt)
    return {
        "appointment": {
            "id": appt.id,
            "assigned_doctor_id": appt.assigned_doctor_id,
            "doctor_name": doctor.full_name,
            "status": appt.status,
        }
    }


@router.patch("/api/appointments/{appointment_id}/status")
def admin_update_appointment_status(
    appointment_id: int,
    payload: AdminAppointmentStatusRequest,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    allowed = {"pending_assignment", "pending", "assigned", "completed", "cancelled"}
    new_status = payload.status.strip().lower()
    if new_status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status '{payload.status}'. Allowed: {', '.join(sorted(allowed))}.",
        )
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    appt.status = new_status
    appt.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"appointment_id": appt.id, "status": appt.status}


# ---------------------------------------------------------------------------
# System Settings (Admin-only)
# ---------------------------------------------------------------------------
@router.get("/api/settings")
def admin_get_settings(
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    seed_default_settings(db)
    rows = db.query(SystemSetting).order_by(SystemSetting.key.asc()).all()
    return {
        "settings": [
            {
                "key": r.key,
                "value": r.value,
                "description": r.description,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]
    }


@router.put("/api/settings")
def admin_update_settings(
    payload: SettingsUpdateRequest,
    current_admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    seed_default_settings(db)
    now = datetime.now(timezone.utc)
    for k, v in payload.settings.items():
        key = k.strip()
        if not key:
            continue
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row:
            row.value = str(v)
            row.updated_by_admin_id = current_admin.id
            row.updated_at = now
        else:
            db.add(
                SystemSetting(
                    key=key,
                    value=str(v),
                    updated_by_admin_id=current_admin.id,
                    updated_at=now,
                )
            )
    db.commit()
    rows = db.query(SystemSetting).order_by(SystemSetting.key.asc()).all()
    return {"settings": [{"key": r.key, "value": r.value, "description": r.description} for r in rows]}
