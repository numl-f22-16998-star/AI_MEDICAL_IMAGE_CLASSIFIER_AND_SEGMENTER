"""Small, deterministic knowledge base for the Medaxis Patient Assistant."""

from __future__ import annotations

import re


DISCLAIMERS = (
    "Medaxis Assistant provides general clinic and portal guidance only and does not offer medical diagnoses."
)
HANDOFF = "Contact your assigned doctor or clinic desk."


KNOWLEDGE = [
    {
        "id": "clinic-hours",
        "title": "Clinic overview and booking policy",
        "keywords": {"hours", "open", "close", "contact", "phone", "desk", "referral", "book", "booking", "clinic"},
        "answer": (
            "Medaxis Diagnostic & Medical Center accepts appointment requests without a referral. "
            "Use Book Appointment to choose a department and preferred date; the clinic desk confirms availability. "
            "For exact current opening hours or helpline details, contact the clinic desk."
        ),
    },
    {
        "id": "appointment-status",
        "title": "Appointment assignment and statuses",
        "keywords": {"appointment", "status", "pending", "assigned", "completed", "triage", "doctor", "specialist"},
        "answer": (
            "After you submit a request, it is pending assignment while the admin team reviews it. "
            "Assigned means a specialist doctor has been linked to the appointment. Completed or signed-off means the clinical workflow is finished; "
            "a report is available only after physician sign-off."
        ),
    },
    {
        "id": "reports",
        "title": "View and download signed reports",
        "keywords": {"report", "pdf", "download", "view", "signed", "findings", "remarks", "follow", "result"},
        "answer": (
            "In the Patient Portal, open My Official Medical Reports. Select View Report to read the physician-signed report, "
            "or Download PDF to save the clean medical PDF. Reports appear after your doctor has completed and signed them."
        ),
    },
    {
        "id": "retina-prep",
        "title": "Diabetic Retinopathy screening preparation",
        "keywords": {"retina", "retinal", "eye", "fundus", "dilation", "glare", "diabetic", "retinopathy"},
        "answer": (
            "Retinal fundus screening is a non-invasive eye imaging visit. Pupil dilation may be used, which can cause temporary light sensitivity or glare. "
            "Bring your glasses and arrange assistance with travel if your vision is affected. Your doctor will advise on follow-up timing."
        ),
    },
    {
        "id": "ovarian-prep",
        "title": "Ovarian imaging preparation",
        "keywords": {"ovarian", "pelvic", "ultrasound", "bladder", "hydration", "tumor"},
        "answer": (
            "For pelvic or ovarian diagnostic imaging, wear comfortable clothing and bring prior imaging or records if you have them. "
            "Preparation can vary, including hydration or bladder instructions, so follow the instructions supplied by the clinic desk for your appointment."
        ),
    },
    {
        "id": "xray-prep",
        "title": "Chest X-Ray preparation",
        "keywords": {"chest", "xray", "x-ray", "radiograph", "jewelry", "metal", "thoracic"},
        "answer": (
            "A chest X-ray is usually quick and painless. Remove metal objects and jewelry around the chest and neck when asked, and tell staff about pregnancy or any relevant concerns. "
            "Your physician-signed report becomes available in the portal after clinical review."
        ),
    },
]


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def retrieve(question: str, limit: int = 2) -> list[dict]:
    """Return keyword-ranked knowledge chunks without an embedding dependency."""
    tokens = _tokens(question)
    ranked = []
    for item in KNOWLEDGE:
        score = len(tokens & item["keywords"])
        if score:
            ranked.append((score, item))
    ranked.sort(key=lambda entry: entry[0], reverse=True)
    return [item for _, item in ranked[:limit]]
