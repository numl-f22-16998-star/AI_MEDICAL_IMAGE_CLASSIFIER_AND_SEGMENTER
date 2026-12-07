"""
Authentication & Role-Based Access Control (RBAC) router for the HMS.

Supports:
- Patient self-registration (`POST /api/auth/register`)
- Login (`POST /api/auth/login`) returning a signed Bearer token (for Flutter/API)
  and setting an HttpOnly `hms_token` cookie (for browser panels)
- Active-account verification (`user.is_active == True`)
- Dual response handling:
  - API routes (`require_role`) return clean HTTP 401/403 JSON errors.
  - HTML page routes (`require_page_role`) redirect unauthenticated browsers safely
    to `/auth/login` (303) and render a clean HTTP 403 Access Denied page for wrong roles,
    while still returning clean 401/403 JSON for API/header callers.
"""

import os
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from auth.models import User
from database import get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])
page_router = APIRouter(prefix="/auth", tags=["auth_pages"])

LOGIN_HTML = Path(__file__).resolve().parent / "login.html"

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
    phone: Optional[str] = Field(None, max_length=40)


class CreateDoctorRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=6, max_length=128)
    specialty: str = Field(..., min_length=2, max_length=120)
    department: Optional[str] = Field(None, max_length=50)
    phone: Optional[str] = Field(None, max_length=40)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=180)
    password: str = Field(..., min_length=1, max_length=128)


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
        "phone": user.phone,
        "role": user.role,
        "department": user.department,
        "specialty": user.specialty,
        "is_active": bool(user.is_active),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def _wants_html(request: Request) -> bool:
    """Detect interactive browser navigation (HTML page request without Bearer header)."""
    if request.headers.get("Authorization"):
        return False
    accept = request.headers.get("Accept", "")
    return "text/html" in accept


def _home_for_role(role: str) -> str:
    if role == "admin":
        return "/admin/"
    if role == "doctor":
        return "/doctor/"
    if role == "patient":
        return "/patient/"
    return "/auth/login"


def render_access_denied_html(user_role: str, required_roles: tuple[str, ...]) -> str:
    """Render a clean HTTP 403 Access Denied page for browser requests."""
    target_home = _home_for_role(user_role)
    req_label = ", ".join(required_roles)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>403 Access Denied — HMS</title>
  <link rel="stylesheet" href="/ai/hms_theme.css" />
</head>
<body class="bg-slate-50 text-slate-900 font-sans antialiased min-h-screen flex items-center justify-center p-4">
  <div class="max-w-md w-full bg-white rounded-2xl border border-rose-200 p-6 shadow-xs space-y-4">
    <div class="inline-flex px-2.5 py-1 rounded-full bg-rose-50 border border-rose-200 text-rose-800 text-xs font-mono font-semibold">
      HTTP 403 • ACCESS DENIED
    </div>
    <h1 class="text-lg font-bold text-slate-900">Restricted Role Area</h1>
    <p class="text-xs text-slate-600 leading-relaxed">
      You are currently signed in with role <strong class="font-mono">{user_role}</strong>, which does not have permission to view this page (requires: <strong class="font-mono">{req_label}</strong>).
    </p>
    <div class="flex items-center gap-2 pt-2">
      <a href="{target_home}" class="px-4 py-2 rounded-xl bg-tealmed-700 hover:bg-tealmed-800 text-white text-xs font-semibold">Go to My Workspace</a>
      <a href="/auth/login" class="px-4 py-2 rounded-xl border border-slate-300 bg-white text-slate-700 text-xs font-semibold hover:bg-slate-50">Switch Account</a>
    </div>
  </div>
</body>
</html>"""


class BrowserAuthRedirectException(Exception):
    """Raised by HTML route guards to redirect unauthenticated browsers safely to /auth/login."""

    def __init__(self, next_url: str):
        self.next_url = next_url


class BrowserForbiddenException(Exception):
    """Raised by HTML route guards to return a styled HTTP 403 Access Denied page."""

    def __init__(self, user_role: str, required_roles: tuple[str, ...]):
        self.user_role = user_role
        self.required_roles = required_roles


# ---------------------------------------------------------------------------
# FastAPI RBAC Dependencies
# ---------------------------------------------------------------------------
def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Resolve the active, authenticated User from Bearer token or session cookie."""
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
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Please contact hospital administration.",
        )
    return user


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    """Resolve authenticated user if a valid token is present; otherwise return None."""
    token = _extract_token(request)
    if not token:
        return None
    try:
        data = decode_access_token(token)
    except HTTPException:
        return None
    user = db.query(User).filter(User.id == data.get("sub")).first()
    if not user or not user.is_active:
        return None
    return user


def require_role(*allowed_roles: str) -> Callable:
    """API dependency enforcing strict Role-Based Access Control (returns 401/403 JSON)."""
    def _role_guard(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied for role '{current_user.role}'. Required role: {', '.join(allowed_roles)}.",
            )
        return current_user

    return _role_guard


def require_page_role(*allowed_roles: str) -> Callable:
    """
    HTML page dependency:
    - Browser requests without session -> safe 303 redirect to `/auth/login?next=...`
    - Browser requests with wrong role -> HTTP 403 Access Denied HTML page
    - API / TestClient requests -> clean 401 / 403 JSON responses
    """
    def _page_guard(request: Request, db: Session = Depends(get_db)) -> User:
        wants_html = _wants_html(request)
        try:
            user = get_current_user(request, db)
        except HTTPException as exc:
            if wants_html and exc.status_code == status.HTTP_401_UNAUTHORIZED:
                raise BrowserAuthRedirectException(str(request.url.path)) from exc
            if wants_html and exc.status_code == status.HTTP_403_FORBIDDEN:
                raise BrowserForbiddenException("inactive", allowed_roles) from exc
            raise

        if user.role not in allowed_roles:
            if wants_html:
                raise BrowserForbiddenException(user.role, allowed_roles)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied for role '{user.role}'. Required role: {', '.join(allowed_roles)}.",
            )
        return user

    return _page_guard


# ---------------------------------------------------------------------------
# Startup Demo Seeder (Idempotent for FYP Viva & Testing)
# ---------------------------------------------------------------------------
def seed_default_users(db: Session) -> None:
    """Create initial Admin, department-linked Doctors, and a demo Patient if missing."""
    defaults = [
        ("System Admin", "admin@hms.local", "Admin123!", "admin", None, None),
        ("Dr. Ayesha Khan", "dr.gyne@hms.local", "Doctor123!", "doctor", "ovarian_tumor", "Gynecology & Ultrasound"),
        ("Dr. Bilal Raza", "dr.retina@hms.local", "Doctor123!", "doctor", "diabetic_retinopathy", "Ophthalmology (Retina)"),
        ("Dr. Sara Malik", "dr.chest@hms.local", "Doctor123!", "doctor", "chest_xray", "Pulmonology & Radiology"),
        ("Demo Patient", "patient@hms.local", "Patient123!", "patient", None, None),
    ]
    changed = False
    for full_name, email, raw_pw, role, department, specialty in defaults:
        existing = db.query(User).filter(User.email == email).first()
        if not existing:
            db.add(
                User(
                    full_name=full_name,
                    email=email,
                    password_hash=hash_password(raw_pw),
                    role=role,
                    department=department,
                    specialty=specialty,
                    is_active=True,
                )
            )
            changed = True
        elif existing.role == "doctor" and not existing.department and department:
            existing.department = department
            changed = True

    if changed:
        try:
            db.commit()
        except IntegrityError:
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
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        role="patient",
        department=None,
        specialty=None,
        is_active=True,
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
    """Authenticate an active user (patient, doctor, or admin) and issue a signed token."""
    normalized_email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Contact hospital administration.",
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
def list_active_doctors(
    department: Optional[str] = None,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List active doctors (used for intake/booking preferences and Admin triage)."""
    query = db.query(User).filter(User.role == "doctor", User.is_active.is_(True))
    if department:
        query = query.filter(User.department == department.strip().lower())
    doctors = query.order_by(User.full_name.asc()).all()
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

    try:
        doc = User(
            full_name=payload.full_name.strip(),
            email=normalized_email,
            phone=payload.phone.strip() if payload.phone else None,
            password_hash=hash_password(payload.password),
            role="doctor",
            department=payload.department,
            specialty=payload.specialty.strip(),
            is_active=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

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
