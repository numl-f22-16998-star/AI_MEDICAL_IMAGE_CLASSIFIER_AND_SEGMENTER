"""
Appointments & Image Upload router for the Hospital Management System.

Supports:
- Public **Book an Appointment** page (`GET /appointments/book`) and intake endpoint
  (`POST /api/appointments/intake`) for new & existing patients:
  - Captures patient details (name, age, gender, phone/email), chief complaint/symptoms,
    department (`diabetic_retinopathy`, `ovarian_tumor`, `chest_xray`), and optional preferred doctor.
  - Auto-creates a `patient` user account if the email does not exist yet (or links cleanly
    without exposing any existing patient's data), saving status as `pending_assignment`.
- Registered Patient booking (`POST /api/appointments/`) and scan upload (`POST /api/appointments/{id}/image`).
- Strict role-scoped reads:
  - `patient`: sees only their own appointments.
  - `doctor`: sees only appointments assigned to them (`assigned_doctor_id == doctor.id`).
  - `admin`: sees operational triage metadata (without clinical scan pixels).
"""

import base64
import io
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import HTMLResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel
from sqlalchemy.orm import Session

from admin.models import SystemSetting
from appointments.models import Appointment
from auth.models import User
from auth.router import get_current_user, get_optional_user, hash_password, require_role
from database import DEPARTMENT_TO_MODULE, get_db, normalize_department

router = APIRouter(prefix="/api/appointments", tags=["appointments"])
page_router = APIRouter(prefix="/appointments", tags=["appointments_pages"])

BOOK_HTML = Path(__file__).resolve().parent / "book.html"
PORTAL_CSS = Path(__file__).resolve().parent.parent / "ai_modules" / "hms_theme.css"

ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
ALLOWED_MIME_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/bmp"}
MAX_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB safeguard


class AssignDoctorRequest(BaseModel):
    doctor_id: int


def _validate_and_encode_image(upload: UploadFile) -> tuple[str, str]:
    filename = (upload.filename or "scan.png").strip()
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext and ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported image extension '{ext}'. Allowed: PNG, JPG, JPEG, WEBP, BMP.",
        )

    if upload.content_type and upload.content_type.lower() not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported content type '{upload.content_type}'. Upload a valid medical image.",
        )

    raw_bytes = upload.file.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded image file is empty.")
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded image exceeds 15 MB limit.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img_format = (img.format or "PNG").upper()
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or corrupted image file. Please upload a valid PNG/JPG/WEBP/BMP scan.",
        ) from exc

    mime = f"image/{'jpeg' if img_format == 'JPEG' else img_format.lower()}"
    b64_str = base64.b64encode(raw_bytes).decode("ascii")
    return filename, f"data:{mime};base64,{b64_str}"


def _serialize_appointment(appt: Appointment, db: Session, include_image: bool = False) -> dict:
    patient = db.query(User).filter(User.id == appt.patient_id).first() if appt.patient_id else None
    doctor = db.query(User).filter(User.id == appt.assigned_doctor_id).first() if appt.assigned_doctor_id else None
    preferred_doc = db.query(User).filter(User.id == appt.preferred_doctor_id).first() if appt.preferred_doctor_id else None

    data = {
        "id": appt.id,
        "patient_id": appt.patient_id,
        "patient_name": appt.patient_full_name or (patient.full_name if patient else "Walk-in Patient"),
        "patient_email": appt.patient_email or (patient.email if patient else None),
        "patient_age": appt.patient_age,
        "patient_gender": appt.patient_gender,
        "patient_contact": appt.patient_contact or (patient.phone if patient else None),
        "preferred_doctor_id": appt.preferred_doctor_id,
        "preferred_doctor_name": preferred_doc.full_name if preferred_doc else None,
        "assigned_doctor_id": appt.assigned_doctor_id,
        "doctor_id": appt.assigned_doctor_id,
        "doctor_name": doctor.full_name if doctor else None,
        "doctor_specialty": doctor.specialty if doctor else None,
        "assigned_by_admin_id": appt.assigned_by_admin_id,
        "department": appt.department,
        "module_type": appt.module_type or DEPARTMENT_TO_MODULE.get(appt.department),
        "preferred_date": appt.preferred_date,
        "chief_complaint": appt.chief_complaint or appt.symptoms_notes,
        "symptoms_notes": appt.symptoms_notes or appt.chief_complaint,
        "has_image": bool(appt.image_data_b64),
        "image_filename": appt.image_filename,
        "status": appt.status,
        "created_at": appt.created_at.isoformat() if appt.created_at else None,
        "updated_at": appt.updated_at.isoformat() if appt.updated_at else None,
    }
    if include_image:
        data["image_data_b64"] = appt.image_data_b64
    return data


def _assert_appointment_access(appt: Appointment, user: User) -> None:
    if user.role == "admin":
        return
    if user.role == "patient" and appt.patient_id == user.id:
        return
    if user.role == "doctor" and appt.assigned_doctor_id == user.id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have permission to access this appointment.",
    )


@page_router.get("/book", response_class=HTMLResponse)
def book_appointment_page():
    """Public intake page with its Medaxis portal stylesheet embedded for reliable deployment."""
    page = BOOK_HTML.read_text(encoding="utf-8")
    stylesheet = PORTAL_CSS.read_text(encoding="utf-8")
    page = page.replace(
        '<link rel="stylesheet" href="/ai/hms_theme.css" />',
        f"<style>{stylesheet}</style>",
    )
    return HTMLResponse(page)


@router.get("/health")
def appointments_health():
    return {"module": "appointments", "status": "ready"}


@router.get("/doctors")
def public_active_doctors_for_booking(
    department: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Public list of active doctors (non-sensitive display fields) for preferred-doctor selection."""
    query = db.query(User).filter(User.role == "doctor", User.is_active.is_(True))
    if department:
        dept = normalize_department(department)
        if dept:
            query = query.filter(User.department == dept)
    doctors = query.order_by(User.full_name.asc()).all()
    return {
        "doctors": [
            {
                "id": d.id,
                "full_name": d.full_name,
                "department": d.department,
                "specialty": d.specialty,
            }
            for d in doctors
        ]
    }


@router.post("/intake", status_code=status.HTTP_201_CREATED)
def public_intake_booking(
    patient_full_name: str = Form(...),
    department: str = Form(...),
    preferred_date: str = Form(...),
    patient_age: Optional[int] = Form(None),
    patient_gender: Optional[str] = Form(None),
    patient_contact: Optional[str] = Form(None),
    patient_email: Optional[str] = Form(None),
    patient_password: Optional[str] = Form(None),
    chief_complaint: Optional[str] = Form(None),
    preferred_doctor_id: Optional[int] = Form(None),
    image: Optional[UploadFile] = File(None),
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """
    Book an Appointment intake endpoint for new or returning patients.

    - Respects `allow_public_intake` setting for unauthenticated requests.
    - If not logged in and `patient_email` does not yet exist, creates a `patient` user
      record (with provided password or secure random secret) and links `patient_id`.
    - If `patient_email` already belongs to a `patient`, links `patient_id` silently
      without returning or exposing any existing patient data.
    - Saves appointment with status `pending_assignment` for Admin triage.
    """
    intake_setting = db.query(SystemSetting).filter(SystemSetting.key == "allow_public_intake").first()
    if not current_user and intake_setting and intake_setting.value.strip().lower() == "false":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public appointment intake is currently disabled. Please sign in or contact reception.",
        )

    dept = normalize_department(department)
    if not dept:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid department. Choose: diabetic_retinopathy, ovarian_tumor, or chest_xray.",
        )

    if preferred_doctor_id is not None:
        doc = db.query(User).filter(
            User.id == preferred_doctor_id,
            User.role == "doctor",
            User.is_active.is_(True),
        ).first()
        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preferred doctor not found or inactive.")

    img_filename = None
    img_data_url = None
    if image is not None and image.filename:
        img_filename, img_data_url = _validate_and_encode_image(image)

    clean_name = patient_full_name.strip()
    clean_email = patient_email.strip().lower() if patient_email and patient_email.strip() else None
    clean_phone = patient_contact.strip() if patient_contact and patient_contact.strip() else None

    linked_patient_id = None
    account_created = False

    if current_user and current_user.role == "patient":
        linked_patient_id = current_user.id
    elif clean_email:
        existing_user = db.query(User).filter(User.email == clean_email).first()
        if existing_user:
            if existing_user.role == "patient":
                linked_patient_id = existing_user.id
        else:
            raw_pw = (
                patient_password
                if (patient_password and len(patient_password) >= 6)
                else secrets.token_urlsafe(16)
            )
            new_patient = User(
                full_name=clean_name,
                email=clean_email,
                phone=clean_phone,
                password_hash=hash_password(raw_pw),
                role="patient",
                is_active=True,
            )
            db.add(new_patient)
            db.flush()
            linked_patient_id = new_patient.id
            account_created = True

    now = datetime.now(timezone.utc)
    appt = Appointment(
        patient_id=linked_patient_id,
        patient_full_name=clean_name,
        patient_age=patient_age,
        patient_gender=patient_gender.strip() if patient_gender else None,
        patient_contact=clean_phone,
        patient_email=clean_email,
        department=dept,
        preferred_doctor_id=preferred_doctor_id,
        preferred_date=preferred_date.strip(),
        chief_complaint=chief_complaint.strip() if chief_complaint else None,
        symptoms_notes=chief_complaint.strip() if chief_complaint else None,
        image_filename=img_filename,
        image_data_b64=img_data_url,
        status="pending_assignment",
        created_at=now,
        updated_at=now,
    )
    db.add(appt)
    db.commit()
    db.refresh(appt)
    return {
        "appointment": _serialize_appointment(appt, db, include_image=False),
        "patient_account_created": account_created,
    }


@router.post("/", status_code=status.HTTP_201_CREATED)
def create_appointment(
    module_type: Optional[str] = Form(None),
    department: Optional[str] = Form(None),
    preferred_date: str = Form(...),
    symptoms_notes: Optional[str] = Form(None),
    chief_complaint: Optional[str] = Form(None),
    preferred_doctor_id: Optional[int] = Form(None),
    image: Optional[UploadFile] = File(None),
    current_patient: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    """Registered Patient creates an appointment booking with an optional medical image upload."""
    dept = normalize_department(department or module_type)
    if not dept:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid department/module_type. Choose from: ovarian_tumor (ovarian), diabetic_retinopathy (retina), chest_xray.",
        )

    date_clean = preferred_date.strip()
    if not date_clean:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="preferred_date is required.")

    img_filename = None
    img_data_url = None
    if image is not None and image.filename:
        img_filename, img_data_url = _validate_and_encode_image(image)

    notes = (chief_complaint or symptoms_notes or "").strip() or None
    now = datetime.now(timezone.utc)
    appt = Appointment(
        patient_id=current_patient.id,
        patient_full_name=current_patient.full_name,
        patient_email=current_patient.email,
        patient_contact=current_patient.phone,
        department=dept,
        preferred_doctor_id=preferred_doctor_id,
        preferred_date=date_clean,
        chief_complaint=notes,
        symptoms_notes=notes,
        image_filename=img_filename,
        image_data_b64=img_data_url,
        status="pending",
        created_at=now,
        updated_at=now,
    )
    db.add(appt)
    db.commit()
    db.refresh(appt)
    return {"appointment": _serialize_appointment(appt, db, include_image=False)}


@router.post("/{appointment_id}/image")
def upload_appointment_image(
    appointment_id: int,
    image: UploadFile = File(...),
    current_patient: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    if appt.patient_id != current_patient.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only upload images to your own appointments.")

    img_filename, img_data_url = _validate_and_encode_image(image)
    appt.image_filename = img_filename
    appt.image_data_b64 = img_data_url
    appt.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(appt)
    return {"appointment": _serialize_appointment(appt, db, include_image=False)}


@router.get("/")
def list_appointments(
    status_filter: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    include_image: bool = False,
):
    """Role-scoped appointment list: patients see theirs, doctors see assigned, admins see triage metadata only."""
    query = db.query(Appointment)
    if current_user.role == "patient":
        query = query.filter(Appointment.patient_id == current_user.id)
    elif current_user.role == "doctor":
        query = query.filter(Appointment.assigned_doctor_id == current_user.id)
    elif current_user.role == "admin":
        include_image = False

    if status_filter:
        query = query.filter(Appointment.status == status_filter.strip().lower())

    rows = query.order_by(Appointment.created_at.desc(), Appointment.id.desc()).all()
    return {"appointments": [_serialize_appointment(a, db, include_image=include_image) for a in rows]}


@router.get("/{appointment_id}")
def get_appointment(
    appointment_id: int,
    include_image: bool = True,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    _assert_appointment_access(appt, current_user)
    if current_user.role == "admin":
        include_image = False
    return {"appointment": _serialize_appointment(appt, db, include_image=include_image)}


@router.patch("/{appointment_id}/assign")
def assign_doctor(
    appointment_id: int,
    payload: AssignDoctorRequest,
    current_admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """Admin assigns or reassigns an active doctor to a booking request."""
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")

    doctor = db.query(User).filter(
        User.id == payload.doctor_id,
        User.role == "doctor",
        User.is_active.is_(True),
    ).first()
    if not doctor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected active doctor account not found.")

    appt.assigned_doctor_id = doctor.id
    appt.assigned_by_admin_id = current_admin.id
    if appt.status in {"pending", "pending_assignment", "assigned"}:
        appt.status = "assigned"
    appt.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(appt)
    return {"appointment": _serialize_appointment(appt, db, include_image=False)}
