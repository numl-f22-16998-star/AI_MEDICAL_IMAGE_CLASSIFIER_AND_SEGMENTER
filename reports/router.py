"""
Reports API, printable view, and server-side PDF generator.

Strict Separation & Role Enforcement:
- Patient: can ONLY view and download finalized official medical reports for their own account.
- Doctor: can ONLY view/download finalized reports for appointments assigned to them.
- Admin: strictly denied (403).
- Official Patient View & PDF contain ONLY physician-authored medical & clinical details
  (Hospital Header, Report ID, Issue Date/Time, Department, Patient Details, Final Clinical
  Diagnosis / Impression, Clinical Findings & Observations, Doctor's Remarks & Recommendations,
  Follow-Up Instructions, Verified By Physician/Signature/Timestamp, optional clean scan image,
  and standard medical verification footer).
- Strictly EXCLUDES all AI/technical details (confidence percentages, probability distributions,
  latency, Hugging Face endpoints, raw mask/JSON labels, or "Confirm AI Finding" wording).
"""

import base64
import io
import json
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import HTMLResponse
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

import reports.models  # noqa: F401 - register Report ORM model with Base.metadata
from admin.models import SystemSetting
from appointments.models import AIAnalysisRun, Appointment
from auth.models import User
from auth.router import require_page_role, require_role
from database import DEPARTMENTS, get_db
from reports.models import Report

router = APIRouter(prefix="/reports", tags=["reports"])
REPORT_HTML = Path(__file__).resolve().parent / "report_view.html"

OFFICIAL_VERIFICATION_FOOTER = (
    "MEDICAL VERIFICATION NOTICE: This official medical diagnostic report has been reviewed, "
    "verified, and digitally signed by the attending physician listed above. For clinical questions, "
    "treatment adjustments, or urgent symptoms, please contact your physician or hospital care team."
)


def _assert_report_access(appt: Appointment, user: User) -> None:
    """Only the owning patient or assigned doctor may access clinical reports (Admin excluded)."""
    if user.role == "patient" and appt.patient_id == user.id:
        return
    if user.role == "doctor" and appt.assigned_doctor_id == user.id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have permission to view this report.",
    )


def _get_hospital_name(db: Session) -> str:
    row = db.query(SystemSetting).filter(SystemSetting.key == "hospital_name").first()
    return (row.value.strip() if row and row.value else "") or "Hospital Diagnostic Center"


def _build_report_payload(appt: Appointment, run: AIAnalysisRun, db: Session, report_row: Report | None = None) -> dict:
    patient = db.query(User).filter(User.id == appt.patient_id).first() if appt.patient_id else None
    doctor = db.query(User).filter(User.id == (run.doctor_id or appt.assigned_doctor_id)).first()
    dept_key = (report_row.department if report_row else None) or appt.department
    dept_label = DEPARTMENTS.get(dept_key, dept_key)
    signer_name = (
        (report_row.signing_doctor_name if report_row else None)
        or (doctor.full_name if doctor else "Attending Physician")
    )

    final_diag = (
        (report_row.final_diagnosis if report_row else None)
        or run.final_diagnosis
        or run.ai_diagnosis
    )
    diag_cat = (report_row.diagnosis_category if report_row else None) or run.diagnosis_category
    findings = (report_row.clinical_findings if report_row else None) or run.clinical_findings
    remarks = (report_row.doctor_notes if report_row else None) or run.doctor_notes
    followup = (report_row.recommended_followup if report_row else None) or run.recommended_followup
    signed_dt = (
        report_row.signed_off_at
        if (report_row and report_row.signed_off_at)
        else run.signed_off_at
    )
    issued_dt = (
        report_row.created_at
        if (report_row and report_row.created_at)
        else signed_dt
    )
    signed_at = signed_dt.isoformat() if signed_dt else None
    issued_at = issued_dt.isoformat() if issued_dt else signed_at
    signed_at_display = signed_dt.strftime("%Y-%m-%d %H:%M UTC") if signed_dt else "Not recorded"
    issued_at_display = issued_dt.strftime("%Y-%m-%d %H:%M UTC") if issued_dt else signed_at_display

    age_gender_parts = []
    if appt.patient_age is not None:
        age_gender_parts.append(f"{appt.patient_age} yrs")
    if appt.patient_gender:
        age_gender_parts.append(appt.patient_gender)
    age_gender_str = " / ".join(age_gender_parts) or "Not recorded"
    patient_id_num = patient.id if patient else appt.patient_id
    patient_code = f"PAT-{patient_id_num:04d}" if patient_id_num else f"APT-{appt.id:04d}"

    return {
        "hospital_name": _get_hospital_name(db),
        "report_id": (report_row.report_code if report_row else None) or f"RPT-{appt.id:04d}-{run.id:04d}",
        "issued_at": issued_at,
        "issued_at_display": issued_at_display,
        "generated_at": issued_at,
        "patient": {
            "id": patient_id_num,
            "patient_code": patient_code,
            "full_name": appt.patient_full_name or (patient.full_name if patient else "Walk-in Patient"),
            "email": appt.patient_email or (patient.email if patient else None),
            "age": appt.patient_age,
            "gender": appt.patient_gender,
            "age_gender": age_gender_str,
            "contact": appt.patient_contact or appt.patient_email or (patient.phone or patient.email if patient else None),
        },
        "doctor": {
            "id": doctor.id if doctor else None,
            "full_name": signer_name,
            "specialty": doctor.specialty if doctor else dept_label,
            "department": dept_key,
            "department_label": dept_label,
        },
        "appointment": {
            "id": appt.id,
            "department": dept_key,
            "department_label": dept_label,
            "preferred_date": appt.preferred_date,
            "chief_complaint": appt.chief_complaint or appt.symptoms_notes,
            "status": "Verified & Signed",
        },
        "clinical_report": {
            "verification_status": "Verified & Signed by Attending Physician",
            "diagnosis_category": diag_cat,
            "final_diagnosis": final_diag,
            "clinical_findings": findings,
            "doctor_notes": remarks,
            "doctor_remarks": remarks,
            "recommended_followup": followup,
            "signed_by_name": signer_name,
            "signed_off_at": signed_at,
            "signed_at_display": signed_at_display,
            "medical_image_b64": (report_row.original_image_b64 if report_row else None) or appt.image_data_b64,
        },
        "medical_disclaimer": OFFICIAL_VERIFICATION_FOOTER,
    }


def _get_signed_off_run(appointment_id: int, db: Session) -> tuple[Appointment, AIAnalysisRun, Report | None]:
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")

    run = (
        db.query(AIAnalysisRun)
        .filter(
            AIAnalysisRun.appointment_id == appointment_id,
            AIAnalysisRun.signoff_status.in_(["confirmed", "amended"]),
        )
        .order_by(AIAnalysisRun.signed_off_at.desc(), AIAnalysisRun.id.desc())
        .first()
    )
    if not run:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Report is not ready yet. Physician evaluation and sign-off are required.",
        )
    report_row = db.query(Report).filter(Report.appointment_id == appointment_id).first()
    return appt, run, report_row


def _decode_scan_for_pdf(data_url: str | None) -> io.BytesIO | None:
    """Decode clean patient diagnostic scan image into PNG bytes for ReportLab Image embedding."""
    if not data_url:
        return None
    raw_b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
    try:
        raw_bytes = base64.b64decode(raw_b64)
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            out = io.BytesIO()
            rgb.save(out, format="PNG")
            out.seek(0)
            return out
    except Exception:
        return None


def _build_report_pdf_bytes(report: dict) -> bytes:
    """Generate a formal clinical diagnostic report PDF in memory using ReportLab."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title=f"Medical Diagnostic Report {report['report_id']}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "HospitalTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "HospitalSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        textColor=colors.HexColor("#475569"),
        spaceAfter=6,
    )
    section_hdr = ParagraphStyle(
        "SectionHeader",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        textColor=colors.HexColor("#0F766E"),
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "ClinicalBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13.5,
        textColor=colors.HexColor("#1E293B"),
    )
    bold_body = ParagraphStyle(
        "ClinicalBold",
        parent=body_style,
        fontName="Helvetica-Bold",
        fontSize=10.5,
        textColor=colors.HexColor("#0F172A"),
    )
    footer_style = ParagraphStyle(
        "FooterNote",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#475569"),
    )

    def p(text_val: str | None, st=body_style) -> Paragraph:
        safe = xml_escape(str(text_val or "Not recorded")).replace("\n", "<br/>")
        return Paragraph(safe, st)

    def p_kv(label: str, text_val: str | None = None, st=body_style) -> Paragraph:
        label_safe = xml_escape(label)
        if text_val is None:
            return Paragraph(f"<b>{label_safe}</b>", st)
        val_safe = xml_escape(str(text_val or "Not recorded")).replace("\n", "<br/>")
        return Paragraph(f"<b>{label_safe}</b> {val_safe}", st)

    cr = report["clinical_report"]
    pat = report["patient"]
    doc_info = report["doctor"]
    appt = report["appointment"]

    story = []
    # Header
    story.append(p(report["hospital_name"], title_style))
    story.append(
        p(
            f"Official Medical Diagnostic Report  |  Department: {appt['department_label']}",
            subtitle_style,
        )
    )
    story.append(HRFlowable(width="100%", thickness=1.2, color=colors.HexColor("#0F766E"), spaceAfter=8))

    # Report & Patient Metadata Table
    age_gender = pat.get("age_gender") or "Not recorded"
    patient_id_str = pat.get("patient_code") or (f"PAT-{pat['id']:04d}" if pat.get("id") else "Intake Patient")
    contact_str = pat.get("contact") or pat.get("email") or "Not recorded"
    issued_display = report.get("issued_at_display") or report.get("issued_at") or "Not recorded"
    signed_display = cr.get("signed_at_display") or cr.get("signed_off_at") or "Not recorded"

    meta_rows = [
        [p_kv("Report ID:"), p(report["report_id"]), p_kv("Date & Time of Issue:"), p(issued_display)],
        [p_kv("Department:"), p(appt["department_label"]), p_kv("Appointment Date:"), p(appt["preferred_date"])],
        [p_kv("Patient Name:"), p(pat["full_name"]), p_kv("Patient ID:"), p(patient_id_str)],
        [p_kv("Age / Gender:"), p(age_gender), p_kv("Contact:"), p(contact_str)],
        [p_kv("Chief Complaint:"), p(appt.get("chief_complaint")), p_kv("Status:"), p(cr["verification_status"])],
    ]
    meta_table = Table(meta_rows, colWidths=[1.25 * inch, 2.25 * inch, 1.45 * inch, 2.0 * inch])
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(meta_table)
    story.append(Spacer(1, 10))

    # Final Clinical Diagnosis / Impression
    story.append(p("Final Clinical Diagnosis / Impression", section_hdr))
    diag_box_rows = []
    if cr.get("diagnosis_category"):
        diag_box_rows.append([p_kv("Clinical Category:", cr["diagnosis_category"])])
    diag_box_rows.append([p(cr.get("final_diagnosis") or "Not recorded", bold_body)])
    diag_table = Table(diag_box_rows, colWidths=[6.95 * inch])
    diag_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ECFDF5")),
                ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#6EE7B7")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(diag_table)

    # Clinical Findings & Observations
    story.append(p("Clinical Findings & Observations", section_hdr))
    story.append(p(cr.get("clinical_findings") or "Clinical findings reviewed and documented by attending physician."))

    # Doctor's Remarks & Recommendations
    story.append(p("Doctor's Remarks & Clinical Advice", section_hdr))
    story.append(p(cr.get("doctor_remarks") or "Follow standard medical guidance provided during consultation."))

    # Follow-Up Instructions
    story.append(p("Recommended Follow-Up / Next Steps", section_hdr))
    story.append(p(cr.get("recommended_followup") or "Schedule follow-up consultation as advised by your physician."))

    # Optional clean diagnostic scan image (no AI overlays or telemetry labels)
    img_buf = _decode_scan_for_pdf(cr.get("medical_image_b64"))
    if img_buf is not None:
        story.append(p("Diagnostic Scan Image", section_hdr))
        rl_img = RLImage(img_buf, width=2.4 * inch, height=2.4 * inch, kind="proportional")
        story.append(rl_img)

    story.append(Spacer(1, 14))
    story.append(HRFlowable(width="100%", thickness=0.75, color=colors.HexColor("#CBD5E1"), spaceAfter=8))

    # Verified By / Physician Signature Block
    spec_text = doc_info["department_label"] + (f" ({doc_info['specialty']})" if doc_info.get("specialty") else "")
    sig_rows = [
        [
            p_kv("Verified By:", cr["signed_by_name"]),
            p_kv("Department / Specialization:", spec_text),
        ],
        [
            p_kv("Digital Signature Status:", cr["verification_status"]),
            p_kv("Sign-Off Timestamp:", signed_display),
        ],
    ]
    sig_table = Table(sig_rows, colWidths=[3.475 * inch, 3.475 * inch])
    sig_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(sig_table)
    story.append(Spacer(1, 10))
    story.append(p(report["medical_disclaimer"], footer_style))

    doc.build(story)
    return buf.getvalue()


@router.get("/health")
def reports_health():
    return {"module": "reports", "status": "ready"}


@router.get("/api/my")
def list_my_reports(
    current_patient: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    """Patient-only: list all finalized official medical reports belonging to the logged-in patient."""
    appts = (
        db.query(Appointment)
        .filter(Appointment.patient_id == current_patient.id, Appointment.status == "signed_off")
        .order_by(Appointment.updated_at.desc())
        .all()
    )
    reports_list = []
    for appt in appts:
        run = (
            db.query(AIAnalysisRun)
            .filter(
                AIAnalysisRun.appointment_id == appt.id,
                AIAnalysisRun.signoff_status.in_(["confirmed", "amended"]),
            )
            .order_by(AIAnalysisRun.signed_off_at.desc(), AIAnalysisRun.id.desc())
            .first()
        )
        if run:
            report_row = db.query(Report).filter(Report.appointment_id == appt.id).first()
            reports_list.append(_build_report_payload(appt, run, db, report_row))
    return {"reports": reports_list}


@router.get("/api/by-appointment/{appointment_id}")
def get_report_json(
    appointment_id: int,
    current_user: User = Depends(require_role("patient", "doctor")),
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    _assert_report_access(appt, current_user)
    appt, run, report_row = _get_signed_off_run(appointment_id, db)
    return {"report": _build_report_payload(appt, run, db, report_row)}


@router.get("/appointment/{appointment_id}", response_class=HTMLResponse)
def view_printable_report(
    appointment_id: int,
    current_user: User = Depends(require_page_role("patient", "doctor")),
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    _assert_report_access(appt, current_user)
    appt, run, report_row = _get_signed_off_run(appointment_id, db)

    report_payload = _build_report_payload(appt, run, db, report_row)
    html = REPORT_HTML.read_text(encoding="utf-8")
    safe_json = json.dumps(report_payload).replace("</", "<\\/")
    return html.replace("__REPORT_JSON__", safe_json)


@router.get("/appointment/{appointment_id}/pdf")
@router.get("/appointment/{appointment_id}/download")
def download_report_pdf(
    appointment_id: int,
    current_user: User = Depends(require_page_role("patient", "doctor")),
    db: Session = Depends(get_db),
):
    """Generate and download the finalized official medical diagnostic report as a PDF."""
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    _assert_report_access(appt, current_user)
    appt, run, report_row = _get_signed_off_run(appointment_id, db)

    report_payload = _build_report_payload(appt, run, db, report_row)
    pdf_bytes = _build_report_pdf_bytes(report_payload)
    filename = f"Medical_Report_{report_payload['report_id']}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/preview", response_class=HTMLResponse)
def preview_report(_user: User = Depends(require_page_role("patient", "doctor"))):
    html = REPORT_HTML.read_text(encoding="utf-8")
    return html.replace("__REPORT_JSON__", "null")
