"""
Hospital Management System (HMS) — FastAPI Entrypoint.

Wires all domain modules (`auth`, `appointments`, `admin`, `doctor`, `reports`, `ai_modules`)
with RBAC route guards and CORS for the Flutter Patient Portal (`patient/`).
"""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from database import Base, SessionLocal, engine
import auth.models  # noqa: F401 - register ORM models before create_all
import appointments.models  # noqa: F401 - register ORM models before create_all

from auth.router import page_router as auth_page_router, router as auth_router, seed_default_users
from appointments.router import router as appointments_router
from admin.router import router as admin_router
from doctor.router import router as doctor_router
from reports.router import router as reports_router
from ai_modules.router import router as ai_modules_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_default_users(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="HMS Diagnostic & AI Workbench Platform",
    description="Final Year Project Hospital Management System integrating Ovarian, Retina DR, and Chest X-Ray AI modules.",
    version="0.2.0",
    lifespan=lifespan,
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
with SessionLocal() as _init_db:
    seed_default_users(_init_db)

# Mount domain routers
app.include_router(auth_router)
app.include_router(auth_page_router)
app.include_router(appointments_router)
app.include_router(admin_router)
app.include_router(doctor_router)
app.include_router(reports_router)
app.include_router(ai_modules_router)


@app.get("/", response_class=HTMLResponse)
def portal_home():
    """Landing portal linking Login/Registration, Admin, Doctor, Reports, and AI Workbenches."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>HMS Diagnostic Portal</title>
  <link rel="stylesheet" href="/ai/hms_theme.css" />
</head>
<body class="bg-slate-50 text-slate-900 font-sans antialiased min-h-screen flex flex-col">
  <main class="max-w-4xl w-full mx-auto px-4 sm:px-6 py-8 space-y-6">
    <div class="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-4">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-200 pb-4">
        <div>
          <h1 class="text-lg font-bold text-slate-900">Hospital Management System &amp; AI Diagnostic Portal</h1>
          <p class="text-xs text-slate-500 mt-1">Role-based access enabled. Patient app lives in <code class="font-mono">patient/</code> (Flutter); Admin, Doctor, and AI Workbenches require authentication.</p>
        </div>
        <a href="/auth/login" class="px-4 py-2 rounded-xl bg-tealmed-700 hover:bg-tealmed-800 text-white text-xs font-semibold text-center">
          Sign In / Register
        </a>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <a href="/admin/" class="p-4 rounded-xl border border-indigoMed-200 bg-indigoMed-50 hover:bg-indigoMed-100">
          <div class="text-xs font-mono font-semibold text-indigoMed-700">ADMIN ONLY</div>
          <div class="text-sm font-bold text-slate-900 mt-1">Admin Panel</div>
          <div class="text-xs text-slate-600 mt-1">Manage bookings, assign doctors &amp; launch AI</div>
        </a>
        <a href="/doctor/" class="p-4 rounded-xl border border-tealmed-200 bg-tealmed-50 hover:bg-tealmed-100">
          <div class="text-xs font-mono font-semibold text-tealmed-700">DOCTOR ONLY</div>
          <div class="text-sm font-bold text-slate-900 mt-1">Doctor Panel</div>
          <div class="text-xs text-slate-600 mt-1">Review cases, run AI &amp; sign off reports</div>
        </a>
        <a href="/reports/preview" class="p-4 rounded-xl border border-cobalt-200 bg-cobalt-50 hover:bg-cobalt-100">
          <div class="text-xs font-mono font-semibold text-cobalt-700">AUTHENTICATED</div>
          <div class="text-sm font-bold text-slate-900 mt-1">Report Preview</div>
          <div class="text-xs text-slate-600 mt-1">Patient-facing printable diagnostic report</div>
        </a>
      </div>
    </div>
  </main>
</body>
</html>"""


@app.get("/health")
def system_health():
    return {"status": "ok", "modules": ["auth", "appointments", "admin", "doctor", "reports", "ai_modules"]}
