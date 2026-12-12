"""Secure, patient-scoped Medaxis Assistant API with deterministic fallback."""

from __future__ import annotations

import html
import os
import re
from collections import defaultdict, deque
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from appointments.models import Appointment
from auth.models import User
from auth.router import get_optional_user
from database import DEPARTMENTS, get_db
from reports.models import Report
from patient.chatbot_kb import DISCLAIMERS, HANDOFF, retrieve


router = APIRouter(prefix="/api/patient", tags=["patient_assistant"])
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
MAX_MESSAGE_LENGTH = 800
MAX_HISTORY_TURNS = 6
_histories: dict[str, deque[dict[str, str]]] = defaultdict(lambda: deque(maxlen=MAX_HISTORY_TURNS))
_SESSION_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
_URGENT_PATTERN = re.compile(r"\b(chest pain|trouble breathing|difficulty breathing|unconscious|severe bleeding|suicid|overdose|emergency)\b", re.I)
_CLINICAL_PATTERN = re.compile(r"\b(diagnos\w*|what (?:do|does) (?:my|this)|interpret\w*|read (?:my|this) scan|medication\w*|dose\w*|prescri\w*|treatment change)\b", re.I)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=MAX_MESSAGE_LENGTH)
    session_id: str = Field(..., min_length=8, max_length=80)


def _clean_text(value: str, limit: int = 1800) -> str:
    value = re.sub(r"<[^>]*>", "", html.unescape(value or ""))
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", value)
    return re.sub(r"\s+", " ", value).strip()[:limit]


def _patient_context(patient: User, db: Session) -> dict:
    """Read only the current patient's minimal appointment/report context."""
    appointments = (
        db.query(Appointment)
        .filter(Appointment.patient_id == patient.id)
        .order_by(Appointment.updated_at.desc(), Appointment.id.desc())
        .limit(8)
        .all()
    )
    appointment_ids = [item.id for item in appointments]
    reports = []
    if appointment_ids:
        reports = (
            db.query(Report)
            .filter(
                Report.appointment_id.in_(appointment_ids),
                Report.signoff_status.in_(["confirmed", "amended"]),
            )
            .order_by(Report.signed_off_at.desc(), Report.id.desc())
            .limit(6)
            .all()
        )
    by_id = {item.id: item for item in appointments}
    doctors = {
        item.assigned_doctor_id: item.assigned_doctor_id
        for item in appointments
        if item.assigned_doctor_id
    }
    doctor_names = {}
    if doctors:
        for doctor in db.query(User).filter(User.id.in_(doctors)).all():
            doctor_names[doctor.id] = doctor.full_name

    appointment_summary = [
        {
            "id": item.id,
            "department": DEPARTMENTS.get(item.department, item.department),
            "status": item.status,
            "doctor": doctor_names.get(item.assigned_doctor_id, "Awaiting Admin Assignment"),
        }
        for item in appointments
    ]
    report_summary = [
        {
            "appointment_id": item.appointment_id,
            "department": DEPARTMENTS.get(item.department, item.department),
            "final_diagnosis": item.final_diagnosis,
            "doctor_remarks": item.doctor_notes,
            "recommended_followup": item.recommended_followup,
            "doctor": item.signing_doctor_name,
        }
        for item in reports
        if item.appointment_id in by_id
    ]
    return {"appointments": appointment_summary, "reports": report_summary}


def _suggestions() -> list[str]:
    return [
        "Check my appointment status",
        "How do I download my medical report PDF?",
        "How do I prepare for a Chest X-Ray?",
        "What are Medaxis clinic hours and booking rules?",
    ]


def _fallback_reply(question: str, context: dict) -> tuple[str, bool]:
    """Return safe, predictable guidance when no LLM is configured."""
    if _URGENT_PATTERN.search(question):
        return f"If this may be urgent, seek emergency care immediately. {HANDOFF}", True
    if _CLINICAL_PATTERN.search(question):
        return (
            "I can help with clinic and portal guidance, but I cannot diagnose, interpret scans, or recommend medication changes. "
            f"Please rely on your physician-signed report and {HANDOFF.lower()}"
        ), True

    chunks = retrieve(question)
    lowered = question.lower()
    details: list[str] = []
    if any(term in lowered for term in ("status", "appointment", "assigned", "pending")) and context["appointments"]:
        rows = [
            f"Appointment #{a['id']} for {a['department']}: {a['status'].replace('_', ' ')}; doctor: {a['doctor']}."
            for a in context["appointments"][:4]
        ]
        details.append(" ".join(rows))
    if any(term in lowered for term in ("report", "pdf", "download", "result")) and context["reports"]:
        rows = [
            f"A signed {r['department']} report is available for appointment #{r['appointment_id']}. "
            "Use My Official Medical Reports to view it or Download PDF to save it."
            for r in context["reports"][:2]
        ]
        details.append(" ".join(rows))

    if chunks:
        details.extend(chunk["answer"] for chunk in chunks)
    if not details:
        details.append(
            "I can help with appointment status, scan preparation, report downloads, and Medaxis booking guidance. "
            "Try one of the quick prompts below."
        )
    return " ".join(details), False


async def _llm_reply(question: str, context: dict, history: list[dict[str, str]]) -> Optional[str]:
    """Optional OpenAI-compatible response; deterministic fallback remains the source of reliability."""
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key:
        return None
    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")
    retrieved = retrieve(question)
    safe_context = {
        "knowledge": [item["answer"] for item in retrieved],
        "patient_context": context,
    }
    system = (
        "You are Medaxis Assistant for a patient portal. Give concise, calm clinic and portal guidance only. "
        "Never diagnose, interpret scans, recommend medications, or override a clinician. For urgent symptoms or clinical questions, say: "
        f"'{HANDOFF}' Use only the supplied knowledge and patient context. Do not mention AI probabilities, telemetry, or other patients."
    )
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            response = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "temperature": 0.2,
                    "max_tokens": 300,
                    "messages": [
                        {"role": "system", "content": system},
                        *history,
                        {"role": "user", "content": f"Context: {safe_context}\n\nQuestion: {question}"},
                    ],
                },
            )
        if response.is_success:
            content = response.json().get("choices", [{}])[0].get("message", {}).get("content", "")
            return _clean_text(content)
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        pass
    return None


@router.get("/assistant.css", include_in_schema=False)
def assistant_stylesheet():
    return FileResponse(os.path.join(STATIC_DIR, "assistant.css"), media_type="text/css")


@router.get("/assistant.js", include_in_schema=False)
def assistant_script():
    return FileResponse(os.path.join(STATIC_DIR, "assistant.js"), media_type="application/javascript")


@router.post("/chat")
async def patient_chat(
    payload: ChatRequest,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """Public clinic FAQ plus strictly patient-scoped private portal guidance."""
    if not _SESSION_PATTERN.fullmatch(payload.session_id):
        raise HTTPException(status_code=422, detail="Invalid chat session identifier.")
    question = _clean_text(payload.message, MAX_MESSAGE_LENGTH)
    if not question:
        raise HTTPException(status_code=422, detail="Please enter a question.")

    current_patient = current_user if current_user and current_user.role == "patient" else None
    session_key = f"{current_patient.id if current_patient else 'public'}:{payload.session_id}"
    history = list(_histories[session_key])
    context = _patient_context(current_patient, db) if current_patient else {"appointments": [], "reports": []}
    reply, escalated = _fallback_reply(question, context)
    if not escalated:
        llm_response = await _llm_reply(question, context, history)
        if llm_response:
            reply = llm_response
    reply = _clean_text(reply)
    _histories[session_key].append({"role": "user", "content": question})
    _histories[session_key].append({"role": "assistant", "content": reply})
    return {"reply": reply, "quick_suggestions": _suggestions(), "escalated": escalated, "disclaimer": DISCLAIMERS}
