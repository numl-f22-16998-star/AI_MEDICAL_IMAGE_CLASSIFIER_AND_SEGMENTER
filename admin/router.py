"""
Admin Panel router (RBAC protected).

Only authenticated users with `role == "admin"` can access `/admin/`.
"""

from pathlib import Path
from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from auth.models import User
from auth.router import require_role

router = APIRouter(prefix="/admin", tags=["admin"])
PANEL_HTML = Path(__file__).resolve().parent / "panel.html"


@router.get("/", response_class=HTMLResponse)
def admin_panel(current_user: User = Depends(require_role("admin"))):
    html = PANEL_HTML.read_text(encoding="utf-8")
    return html.replace("__ADMIN_NAME__", current_user.full_name)
