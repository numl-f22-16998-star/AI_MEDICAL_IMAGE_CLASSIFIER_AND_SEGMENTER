"""
Patient Portal web router (Strictly Patient-only).

Serves the authenticated Patient Workspace (`/patient/`) where patients view
their own appointment statuses and view/download finalized doctor-signed reports.
"""

from pathlib import Path
from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from auth.models import User
from auth.router import require_page_role

router = APIRouter(prefix="/patient", tags=["patient"])
PORTAL_HTML = Path(__file__).resolve().parent / "portal.html"


@router.get("/", response_class=HTMLResponse)
def patient_portal(current_patient: User = Depends(require_page_role("patient"))):
    html = PORTAL_HTML.read_text(encoding="utf-8")
    return (
        html.replace("__PATIENT_NAME__", current_patient.full_name)
        .replace("__PATIENT_EMAIL__", current_patient.email)
    )
