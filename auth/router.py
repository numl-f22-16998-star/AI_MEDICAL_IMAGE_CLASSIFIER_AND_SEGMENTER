"""
Authentication & Role-Based Access Control (RBAC) router for the HMS.

Supports:
- Patient self-registration (`POST /api/auth/register`)
- Login (`POST /api/auth/login`) returning a signed Bearer token (for Flutter/API)
  and setting an HttpOnly `hms_token` cookie (for browser panels)
- Logout (`POST /api/auth/logout`)
- Current user inspection (`GET /api/auth/me`)
- Doctor directory (`GET /api/auth/doctors`) and Admin doctor creation (`POST /api/auth/doctors`)
- Web login/registration page (`GET /auth/login`)
- Reusable `get_current_user` and `require_role` dependencies for route protection
"""

import os
from pathlib import Path
from typing import Callable, Optional

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from auth.models import User
from database import get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])
page_router = APIRouter(prefix="/auth", tags=["auth_pages"])

LOGIN_HTML = Path(__file__).resolve().parent / "login.html"

# Secret key for signing session tokens (override via HMS_SECRET_KEY in production)
SECRET_KEY = os.environ.get("HMS_SECRET_KEY", "fyp-hms-dev-secret-change-in-prod")
TOKEN_SALT = "hms-auth-session-v1"
TOKEN_MAX_AGE_SECONDS = 60 * 60 * 24  # 24 hours
COOKIE_NAME = "hms_token"

_password_hasher = PasswordHasher()
_serializer = URLSafeTimedSerializer(SECRET_KEY, salt=TOKEN_SALT)


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------
class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=6, max_length=128)


class CreateDoctorRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=6, max_length=128)
    specialty: str = Field(..., min_length=2, max_length=120)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=180)
    password: str = Field(..., min_length=1, max_length=128)


class UserPublic(BaseModel):
    id: int
    full_name: str
    email: str
    role: str
    specialty: Optional[str] = None


# ---------------------------------------------------------------------------
# Password & Token Helpers
# ---------------------------------------------------------------------------
def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2 hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False


def create_access_token(user: User) -> str:
    """Create a signed, time-limited token embedding user identity and role."""
    payload = {
        "sub": user.id,
        "email": user.email,
        "role": user.role,
    }
    return _serializer.dumps(payload)


def decode_access_token(token: str) -> dict:
    """Verify token signature and expiration; raise 401 if invalid or expired."""
    try:
        return _serializer.loads(token, max_age=TOKEN_MAX_AGE_SECONDS)
    except SignatureExpired as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
        ) from exc
    except BadSignature as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc


def _extract_token(request: Request) -> Optional[str]:
    """Read token from Authorization Bearer header first, falling back to HttpOnly cookie."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip()
    return None


def _user_to_dict(user: User) -> dict:
    return {
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
        "specialty": user.specialty,
    }


# ---------------------------------------------------------------------------
# FastAPI RBAC Dependencies
# ---------------------------------------------------------------------------
def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Resolve the authenticated User from Bearer token or session cookie."""
    token = _extract_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Sign in at /auth/login or provide a Bearer token.",
        )
    data = decode_access_token(token)
    user = db.query(User).filter(User.id == data.get("sub")).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found.",
        )
    return user


def require_role(*allowed_roles: str) -> Callable:
    """
    Dependency factory enforcing Role-Based Access Control (RBAC).

    Example: `user: User = Depends(require_role("doctor", "admin"))`
    """
    def _role_guard(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied for role '{current_user.role}'. Required role: {', '.join(allowed_roles)}.",
            )
        return current_user

    return _role_guard


# ---------------------------------------------------------------------------
# Startup Demo Seeder (Idempotent for FYP Viva & Testing)
# ---------------------------------------------------------------------------
def seed_default_users(db: Session) -> None:
    """Create initial Admin, specialist Doctors, and a demo Patient if not already present."""
    defaults = [
        ("System Admin", "admin@hms.local", "Admin123!", "admin", None),
        ("Dr. Ayesha Khan", "dr.gyne@hms.local", "Doctor123!", "doctor", "Gynecology & Ultrasound"),
        ("Dr. Bilal Raza", "dr.retina@hms.local", "Doctor123!", "doctor", "Ophthalmology (Retina)"),
        ("Dr. Sara Malik", "dr.chest@hms.local", "Doctor123!", "doctor", "Pulmonology & Radiology"),
        ("Demo Patient", "patient@hms.local", "Patient123!", "patient", None),
    ]
    created_any = False
    for full_name, email, raw_pw, role, specialty in defaults:
        exists = db.query(User).filter(User.email == email).first()
        if not exists:
            db.add(
                User(
                    full_name=full_name,
                    email=email,
                    password_hash=hash_password(raw_pw),
                    role=role,
                    specialty=specialty,
                )
            )
            created_any = True
    if created_any:
        try:
            db.commit()
        except IntegrityError:
            # Safe guard if two serverless cold-start instances seed concurrently
            db.rollback()


# ---------------------------------------------------------------------------
# Auth API Endpoints
# ---------------------------------------------------------------------------
@router.get("/health")
def auth_health():
    return {"module": "auth", "status": "ready"}


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_patient(payload: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    """Public self-registration endpoint. Always assigns role='patient'."""
    normalized_email = payload.email.strip().lower()
    if db.query(User).filter(User.email == normalized_email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered.")

    user = User(
        full_name=payload.full_name.strip(),
        email=normalized_email,
        password_hash=hash_password(payload.password),
        role="patient",
        specialty=None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=TOKEN_MAX_AGE_SECONDS,
    )
    return {"access_token": token, "token_type": "bearer", "user": _user_to_dict(user)}


@router.post("/login")
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    """Authenticate any user (patient, doctor, or admin) and issue a signed token."""
    normalized_email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(user)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=TOKEN_MAX_AGE_SECONDS,
    )
    return {"access_token": token, "token_type": "bearer", "user": _user_to_dict(user)}


@router.post("/logout")
def logout(response: Response):
    """Clear the browser session cookie."""
    response.delete_cookie(key=COOKIE_NAME)
    return {"status": "logged_out"}


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    """Return the profile of the currently authenticated user."""
    return {"user": _user_to_dict(current_user)}


@router.get("/doctors")
def list_doctors(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List available doctors (used by Admin assignment and Doctor/Patient views)."""
    doctors = db.query(User).filter(User.role == "doctor").order_by(User.full_name.asc()).all()
    return {"doctors": [_user_to_dict(d) for d in doctors]}


@router.post("/doctors", status_code=status.HTTP_201_CREATED)
def create_doctor(
    payload: CreateDoctorRequest,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """Admin-only endpoint to provision a new Doctor account."""
    normalized_email = payload.email.strip().lower()
    if db.query(User).filter(User.email == normalized_email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered.")

    doc = User(
        full_name=payload.full_name.strip(),
        email=normalized_email,
        password_hash=hash_password(payload.password),
        role="doctor",
        specialty=payload.specialty.strip(),
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return {"user": _user_to_dict(doc)}


# ---------------------------------------------------------------------------
# Web Login & Registration Page
# ---------------------------------------------------------------------------
@page_router.get("/login", response_class=HTMLResponse)
def login_page():
    return LOGIN_HTML.read_text(encoding="utf-8")
