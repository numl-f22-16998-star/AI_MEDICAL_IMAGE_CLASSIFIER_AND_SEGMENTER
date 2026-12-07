"""
Doctor Panel router (Strictly Doctor-only).

Only authenticated active users with `role == "doctor"` can access `/doctor/`.
"""

from pathlib import Path
from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from auth.models import User
from auth.router import require_page_role
from database import DEPARTMENTS

router = APIRouter(prefix="/doctor", tags=["doctor"])
PANEL_HTML = Path(__file__).resolve().parent / "panel.html"


@router.get("/", response_class=HTMLResponse)
def doctor_panel(current_user: User = Depends(require_page_role("doctor"))):
    html = PANEL_HTML.read_text(encoding="utf-8")
    dept_label = DEPARTMENTS.get(current_user.department or "", current_user.specialty or "General Physician")
    return (
        html.replace("__DOCTOR_NAME__", current_user.full_name)
        .replace("__DOCTOR_SPECIALTY__", dept_label)
    )
