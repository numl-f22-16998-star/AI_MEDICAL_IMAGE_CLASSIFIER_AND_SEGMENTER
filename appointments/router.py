"""
Appointments & Image Upload router for the Hospital Management System.

Workflow:
1. Patient books an appointment (`POST /api/appointments/`) with optional medical image upload.
2. Admin inspects pending bookings (`GET /api/appointments/?status=pending`) and suggests/assigns
   a doctor (`PATCH /api/appointments/{id}/assign`), moving status to `assigned`.
3. Patient and assigned Doctor view live appointment status and uploaded scan previews.
"""

import base64
import io
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel
from sqlalchemy.orm import Session

from appointments.models import Appointment
from auth.models import User
from auth.router import get_current_user, require_role
from database import get_db

router = APIRouter(prefix="/api/appointments", tags=["appointments"])

ALLOWED_MODULES = {"ovarian", "retina", "chest_xray"}
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
ALLOWED_MIME_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/bmp"}
MAX_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB safeguard


class AssignDoctorRequest(BaseModel):
    doctor_id: int


def _validate_and_encode_image(upload: UploadFile) -> tuple[str, str]:
    """
    Validate an uploaded medical image (type, size, and actual PIL image readability)
    and return `(filename, data_url_base64)`.
    """
    filename = (upload.filename or "scan.png").strip()
    ext = ""
    if "." in filename:
        ext = "." + filename.rsplit(".", 1)[-1].lower()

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
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image file is empty.",
        )
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image exceeds the 15 MB size limit.",
        )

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
    patient = db.query(User).filter(User.id == appt.patient_id).first()
    doctor = db.query(User).filter(User.id == appt.doctor_id).first() if appt.doctor_id else None
    data = {
        "id": appt.id,
        "patient_id": appt.patient_id,
        "patient_name": patient.full_name if patient else "Unknown Patient",
        "patient_email": patient.email if patient else None,
        "doctor_id": appt.doctor_id,
        "doctor_name": doctor.full_name if doctor else None,
        "doctor_specialty": doctor.specialty if doctor else None,
        "assigned_by_admin_id": appt.assigned_by_admin_id,
        "module_type": appt.module_type,
        "preferred_date": appt.preferred_date,
        "symptoms_notes": appt.symptoms_notes,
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
    """Ensure only the owning patient, assigned doctor, or an admin can view an appointment."""
    if user.role == "admin":
        return
    if user.role == "patient" and appt.patient_id == user.id:
        return
    if user.role == "doctor" and appt.doctor_id == user.id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have permission to access this appointment.",
    )


@router.get("/health")
def appointments_health():
    return {"module": "appointments", "status": "ready"}


@router.post("/", status_code=status.HTTP_201_CREATED)
def create_appointment(
    module_type: str = Form(...),
    preferred_date: str = Form(...),
    symptoms_notes: Optional[str] = Form(None),
    image: Optional[UploadFile] = File(None),
    current_patient: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    """Patient creates an appointment booking with an optional medical image upload."""
    mod = module_type.strip().lower()
    if mod not in ALLOWED_MODULES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid module_type '{module_type}'. Choose from: ovarian, retina, chest_xray.",
        )

    date_clean = preferred_date.strip()
    if not date_clean:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="preferred_date is required.",
        )

    img_filename = None
    img_data_url = None
    if image is not None and image.filename:
        img_filename, img_data_url = _validate_and_encode_image(image)

    now = datetime.now(timezone.utc)
    appt = Appointment(
        patient_id=current_patient.id,
        module_type=mod,
        preferred_date=date_clean,
        symptoms_notes=symptoms_notes.strip() if symptoms_notes else None,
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
    """Upload or update the medical scan image attached to a patient's appointment."""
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
    include_image: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Role-scoped appointment list: patients see theirs, doctors see assigned, admins see all."""
    query = db.query(Appointment)
    if current_user.role == "patient":
        query = query.filter(Appointment.patient_id == current_user.id)
    elif current_user.role == "doctor":
        query = query.filter(Appointment.doctor_id == current_user.id)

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
    return {"appointment": _serialize_appointment(appt, db, include_image=include_image)}


@router.patch("/{appointment_id}/assign")
def assign_doctor(
    appointment_id: int,
    payload: AssignDoctorRequest,
    current_admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """
    Admin suggests/assigns a doctor to a booking request.

    Per HMS workflow, the admin's suggestion immediately assigns the doctor
    and updates the appointment status to `assigned`.
    """
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")

    doctor = db.query(User).filter(User.id == payload.doctor_id, User.role == "doctor").first()
    if not doctor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected doctor account not found.")

    appt.doctor_id = doctor.id
    appt.assigned_by_admin_id = current_admin.id
    if appt.status == "pending":
        appt.status = "assigned"
    appt.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(appt)
    return {"appointment": _serialize_appointment(appt, db, include_image=False)}
