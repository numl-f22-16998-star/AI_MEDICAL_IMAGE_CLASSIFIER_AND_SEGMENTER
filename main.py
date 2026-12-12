"""
Hospital Management System (HMS) — FastAPI Entrypoint.

Wires all domain modules (`auth`, `appointments`, `admin`, `doctor`, `reports`, `ai_modules`)
with strict Role-Based Access Control (RBAC) and browser-safe redirect/403 handlers.
"""

from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse

from database import Base, SessionLocal, engine, ensure_schema_columns
import auth.models  # noqa: F401 - register ORM models before create_all
import appointments.models  # noqa: F401 - register ORM models before create_all
import admin.models  # noqa: F401 - register SystemSetting ORM model before create_all
import reports.models  # noqa: F401 - register Report ORM model before create_all

from auth.router import (
    BrowserAuthRedirectException,
    BrowserForbiddenException,
    page_router as auth_page_router,
    render_access_denied_html,
    router as auth_router,
    seed_default_users,
)
from appointments.router import page_router as appointments_page_router, router as appointments_router
from admin.router import router as admin_router, seed_default_settings
from doctor.router import router as doctor_router
from patient.router import router as patient_router
from patient.chat_router import router as patient_chat_router
from reports.router import router as reports_router
from ai_modules.router import router as ai_modules_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_schema_columns(engine)
    db = SessionLocal()
    try:
        seed_default_users(db)
        seed_default_settings(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="Medaxis Clinical AI Platform",
    description="Medaxis clinical platform integrating Ovarian, Retina DR, and Chest X-Ray AI modules.",
    version="0.3.0",
    lifespan=lifespan,
)


@app.exception_handler(BrowserAuthRedirectException)
def _handle_browser_auth_redirect(_request: Request, exc: BrowserAuthRedirectException):
    return RedirectResponse(url=f"/auth/login?next={quote(exc.next_url)}", status_code=303)


@app.exception_handler(BrowserForbiddenException)
def _handle_browser_forbidden(_request: Request, exc: BrowserForbiddenException):
    return HTMLResponse(
        content=render_access_denied_html(exc.user_role, exc.required_roles),
        status_code=403,
    )


# Allow Flutter Web / mobile clients running on localhost dev ports to call the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Ensure tables and demo accounts exist even when imported directly in tests without lifespan
Base.metadata.create_all(bind=engine)
ensure_schema_columns(engine)
with SessionLocal() as _init_db:
    seed_default_users(_init_db)
    seed_default_settings(_init_db)

# Mount domain routers
app.include_router(auth_router)
app.include_router(auth_page_router)
app.include_router(appointments_router)
app.include_router(appointments_page_router)
app.include_router(admin_router)
app.include_router(doctor_router)
app.include_router(patient_router)
app.include_router(patient_chat_router)
app.include_router(reports_router)
app.include_router(ai_modules_router)


@app.get("/", response_class=HTMLResponse)
def portal_home():
    """Public MEDICARE landing page; protected workspaces remain on their existing routes."""
    landing_dir = Path(__file__).parent / "medaxis-landing" / "medaxis-landing"
    landing = (landing_dir / "index.html").read_text(encoding="utf-8")
    landing_css = (landing_dir / "styles.css").read_text(encoding="utf-8")
    # Keep the page self-contained so deployments cannot miss its stylesheet route.
    landing = landing.replace('<link rel="stylesheet" href="styles.css">', f"<style>{landing_css}</style>")
    landing = landing.replace('src="assets/', 'src="/ai/assets/')
    landing = landing.replace('href="#contact">Request a visit', 'href="/appointments/book">Request a visit')
    landing = landing.replace('href="#contact">Request an appointment', 'href="/appointments/book">Request an appointment')
    landing = landing.replace('href="#contact" aria-label="Enquire', 'href="/appointments/book" aria-label="Enquire')
    landing = landing.replace(
        "</body>",
        '<link rel="stylesheet" href="/api/patient/assistant.css"><script src="/api/patient/assistant.js" defer></script></body>',
    )
    return HTMLResponse(landing)
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>HMS Diagnostic &amp; Clinical AI Portal</title>
  <link rel="stylesheet" href="/ai/hms_theme.css" />
</head>
<body class="bg-slate-50 text-slate-900 font-sans antialiased min-h-screen flex flex-col">
  <header class="hms-header sticky top-0 z-30">
    <div class="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div class="flex items-center gap-3 min-w-0">
        <div class="hms-brand-mark">
          <svg class="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M12 5v14M5 12h14" stroke-linecap="round"/>
            <rect x="3" y="3" width="18" height="18" rx="4" stroke-opacity="0.4"/>
          </svg>
        </div>
        <div class="min-w-0">
          <h1 class="text-sm sm:text-base font-bold text-slate-900 tracking-tight truncate">
            Hospital Management &amp; Clinical AI Portal
          </h1>
          <p class="text-xs text-slate-500 truncate">
            Unified clinical diagnostic platform with strict role separation
          </p>
        </div>
      </div>

      <nav class="flex items-center gap-2.5 shrink-0">
        <a href="/appointments/book" class="hms-btn hms-btn-primary">
          <svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <rect x="3" y="4" width="18" height="18" rx="2"/>
            <path d="M16 2v4M8 2v4M3 10h18" stroke-linecap="round"/>
          </svg>
          <span>Book an Appointment</span>
        </a>
        <a href="/auth/login" class="hms-btn hms-btn-secondary">
          <svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M15 3h4a2 2 0 012 2v14a2 2 0 01-2 2h-4M10 17l5-5-5-5M15 12H3" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
          <span>Sign In / Register</span>
        </a>
      </nav>
    </div>
  </header>

  <main class="flex-1 max-w-6xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
    <!-- Hero Overview Card -->
    <section class="hms-card p-6 sm:p-8 space-y-6">
      <div class="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-200 pb-5">
        <div class="space-y-1.5">
          <span class="hms-badge hms-badge-cobalt">CLINICAL DIAGNOSTIC SUITE</span>
          <h2 class="text-xl sm:text-2xl font-bold text-slate-900 tracking-tight">
            Specialized Imaging Screening &amp; Physician Reporting
          </h2>
          <p class="text-xs sm:text-sm text-slate-500 max-w-xl">
            Streamlined patient intake, administrator triage, clinician-assisted diagnostic imaging, and verified physician report delivery across dedicated workspaces.
          </p>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <span class="hms-badge hms-badge-emerald">RBAC Protected</span>
          <span class="hms-badge hms-badge-slate">3 Clinical Specialties</span>
        </div>
      </div>

      <!-- Three Role Workspaces -->
      <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
        <a href="/admin/" class="hms-role-card" style="--role-accent: #6366F1;">
          <div class="space-y-3">
            <div class="flex items-center justify-between gap-2">
              <span class="hms-badge hms-badge-indigo">ADMIN ONLY</span>
              <span class="w-9 h-9 rounded-lg bg-indigoMed-50 border border-indigoMed-200 text-indigoMed-700 flex items-center justify-center shrink-0">
                <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M12 2l7 4v6c0 5-3.5 9.5-7 10-3.5-.5-7-5-7-10V6l7-4z" stroke-linejoin="round"/>
                </svg>
              </span>
            </div>
            <div>
              <h3 class="text-base font-bold text-slate-900">Admin Operations</h3>
              <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                Manage doctors, patients, incoming appointment triage, specialist assignments &amp; hospital settings.
              </p>
            </div>
          </div>
          <div class="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between text-xs font-semibold text-cobalt-700">
            <span>Open Admin Console</span>
            <span>&rarr;</span>
          </div>
        </a>

        <a href="/doctor/" class="hms-role-card" style="--role-accent: #3A86FF;">
          <div class="space-y-3">
            <div class="flex items-center justify-between gap-2">
              <span class="hms-badge hms-badge-cobalt">DOCTOR ONLY</span>
              <span class="w-9 h-9 rounded-lg bg-cobalt-50 border border-cobalt-200 text-cobalt-700 flex items-center justify-center shrink-0">
                <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M22 12h-4l-3 9L9 3l-3 9H2" stroke-linecap="round" stroke-linejoin="round"/>
                </svg>
              </span>
            </div>
            <div>
              <h3 class="text-base font-bold text-slate-900">Doctor Workstation</h3>
              <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                Review assigned cases, run matching AI diagnostic workbenches, and sign official clinical reports.
              </p>
            </div>
          </div>
          <div class="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between text-xs font-semibold text-cobalt-700">
            <span>Open Clinical Desk</span>
            <span>&rarr;</span>
          </div>
        </a>

        <a href="/patient/" class="hms-role-card" style="--role-accent: #10B981;">
          <div class="space-y-3">
            <div class="flex items-center justify-between gap-2">
              <span class="hms-badge hms-badge-emerald">PATIENT ONLY</span>
              <span class="w-9 h-9 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 flex items-center justify-center shrink-0">
                <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z" stroke-linejoin="round"/>
                  <path d="M14 2v6h6M9 15h6M12 12v6" stroke-linecap="round"/>
                </svg>
              </span>
            </div>
            <div>
              <h3 class="text-base font-bold text-slate-900">Patient Portal</h3>
              <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                Track appointment assignments, inspect verified physician findings &amp; download official Medical PDF reports.
              </p>
            </div>
          </div>
          <div class="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between text-xs font-semibold text-emerald-700">
            <span>Open Patient Portal</span>
            <span>&rarr;</span>
          </div>
        </a>
      </div>

      <!-- 3-Department Clinical Scope Overview Strip -->
      <div class="pt-2 space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-xs font-bold uppercase tracking-wider text-slate-400">
            Active Diagnostic Departments
          </h3>
          <span class="text-[11px] text-slate-500">Select a specialty during appointment intake</span>
        </div>
        <div class="hms-dept-strip">
          <div class="hms-dept-chip">
            <span class="w-8 h-8 rounded-lg bg-cobalt-50 border border-cobalt-200 text-cobalt-700 flex items-center justify-center shrink-0">
              <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/>
              </svg>
            </span>
            <div class="min-w-0">
              <div class="text-xs font-bold text-slate-900">Diabetic Retinopathy</div>
              <p class="text-[11px] text-slate-500 mt-0.5">Retinal fundus ICDR grading &amp; 4-class lesion mapping</p>
            </div>
          </div>
          <div class="hms-dept-chip">
            <span class="w-8 h-8 rounded-lg bg-tealmed-50 border border-tealmed-200 text-tealmed-700 flex items-center justify-center shrink-0">
              <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M4 12a8 8 0 0116 0c0 4.4-3.6 8-8 8s-8-3.6-8-8z"/>
                <circle cx="12" cy="12" r="2.5"/>
              </svg>
            </span>
            <div class="min-w-0">
              <div class="text-xs font-bold text-slate-900">Ovarian Tumor</div>
              <p class="text-[11px] text-slate-500 mt-0.5">Pelvic ultrasound classification &amp; lesion segmentation</p>
            </div>
          </div>
          <div class="hms-dept-chip">
            <span class="w-8 h-8 rounded-lg bg-indigoMed-50 border border-indigoMed-200 text-indigoMed-700 flex items-center justify-center shrink-0">
              <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <rect x="4" y="4" width="16" height="16" rx="3"/>
                <path d="M12 7v10M8.5 10.5c1.2 0 2.2.7 3.5.7s2.3-.7 3.5-.7" stroke-linecap="round"/>
              </svg>
            </span>
            <div class="min-w-0">
              <div class="text-xs font-bold text-slate-900">Chest X-Ray</div>
              <p class="text-[11px] text-slate-500 mt-0.5">CLAHE thoracic screening &amp; pathology segmentation</p>
            </div>
          </div>
        </div>
      </div>
    </section>
  </main>
</body>
</html>"""


@app.get("/health")
def system_health():
    return {"status": "ok", "modules": ["auth", "appointments", "admin", "doctor", "reports", "ai_modules"]}
