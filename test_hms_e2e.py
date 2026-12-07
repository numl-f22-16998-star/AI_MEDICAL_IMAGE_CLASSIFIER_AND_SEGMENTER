"""
End-to-End Test Suite for the Hospital Management System (Step 8).

Covers:
1. RBAC & Authentication (Patient registration, Admin/Doctor/Patient logins, route guards)
2. Full Appointment -> Admin Assignment -> AI Analysis -> Doctor Sign-Off -> Patient Printable Report
   lifecycle for ALL THREE AI modules (`ovarian`, `retina`, `chest_xray`)
3. Missing, empty, unsupported-extension, and corrupted-image error handling across both
   appointment uploads and AI inference endpoints.

Uses an isolated temporary SQLite database per test session so `hms.db` is never polluted.
"""

import base64
import io
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
from auth.router import seed_default_users
from database import Base, get_db


def _make_png_bytes(color=(30, 110, 160)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def client(tmp_path):
    """Create an isolated SQLite DB and FastAPI TestClient for clean E2E tests."""
    db_file = tmp_path / "test_hms.db"
    test_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    with TestingSessionLocal() as db:
        seed_default_users(db)

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[get_db] = _override_get_db
    with TestClient(main.app) as c:
        yield c
    main.app.dependency_overrides.clear()


def _login(client: TestClient, email: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.parametrize(
    "module_type,doctor_email,expected_upstream,mock_response,signoff_action,final_diag,doctor_notes",
    [
        (
            "ovarian",
            "dr.gyne@hms.local",
            "https://suleman87-ovarian-fastapi-backend.hf.space/predict",
            {
                "diagnosis": "Malignant",
                "confidence": 0.934,
                "probabilities": {"Malignant": 0.934, "Benign": 0.066},
                "original_b64": "",
                "overlay_base64": "",
                "mask_b64": "",
            },
            "confirm",
            "Malignant",
            "Pelvic ultrasound lesion confirmed; refer to gynecologic oncology.",
        ),
        (
            "retina",
            "dr.retina@hms.local",
            "https://suleman87-drr-fastapi-backend.hf.space/predict",
            {
                "diagnosis": "Moderate",
                "confidence": 88.5,
                "original_b64": "",
                "overlay_base64": "",
                "mask_0": "",
                "mask_1": "",
                "mask_2": "",
                "mask_3": "",
            },
            "amend",
            "Severe NPDR",
            "Amended from Moderate to Severe NPDR after reviewing macular hemorrhages.",
        ),
        (
            "chest_xray",
            "dr.chest@hms.local",
            "https://suleman87-ovarian-fastapi-backend.hf.space/predict_xray",
            {
                "diagnosis": "COVID-19",
                "confidence": 96.1,
                "normal_probability": 2.1,
                "covid19_probability": 96.1,
                "pneumothorax_probability": 1.8,
                "original_b64": "",
                "overlay_base64": "",
                "mask_b64": "",
                "covid19_mask_b64": "",
                "pneumothorax_mask_b64": "",
            },
            "confirm",
            "COVID-19",
            "Bilateral peripheral ground-glass opacities confirmed.",
        ),
    ],
)
def test_full_clinical_flow_per_module(
    client: TestClient,
    module_type: str,
    doctor_email: str,
    expected_upstream: str,
    mock_response: dict,
    signoff_action: str,
    final_diag: str,
    doctor_notes: str,
):
    """End-to-end test: Register/Login -> Book -> Assign -> Analyze -> Sign-off -> Printable Report."""
    png_bytes = _make_png_bytes()
    png_b64 = base64.b64encode(png_bytes).decode("ascii")
    png_data_url = f"data:image/png;base64,{png_b64}"

    # Fill base64 payloads inside mock_response
    populated_mock = {
        k: (png_b64 if k.endswith("_b64") or k.endswith("_base64") or k.startswith("mask_") else v)
        for k, v in mock_response.items()
    }

    # 1. Patient registers and logs in
    patient_email = f"e2e_{module_type}_patient@hms.local"
    reg = client.post(
        "/api/auth/register",
        json={"full_name": f"E2E Patient ({module_type})", "email": patient_email, "password": "Password123!"},
    )
    assert reg.status_code == 201
    p_tok = reg.json()["access_token"]
    p_id = reg.json()["user"]["id"]
    assert reg.json()["user"]["role"] == "patient"

    admin_login = _login(client, "admin@hms.local", "Admin123!")
    a_tok = admin_login["access_token"]

    doc_login = _login(client, doctor_email, "Doctor123!")
    d_tok = doc_login["access_token"]
    d_id = doc_login["user"]["id"]

    # 2. Patient books an appointment with sample medical image
    book = client.post(
        "/api/appointments/",
        headers={"Authorization": f"Bearer {p_tok}"},
        data={
            "module_type": module_type,
            "preferred_date": "2026-12-28",
            "symptoms_notes": f"Sample clinical notes for {module_type}",
        },
        files={"image": (f"{module_type}_sample.png", png_bytes, "image/png")},
    )
    assert book.status_code == 201, book.text
    appt = book.json()["appointment"]
    appt_id = appt["id"]
    assert appt["status"] == "pending"
    assert appt["patient_id"] == p_id
    assert appt["has_image"] is True

    # 3. Admin views pending queue & assigns specialist doctor
    pending = client.get("/api/appointments/?status_filter=pending", headers={"Authorization": f"Bearer {a_tok}"})
    assert pending.status_code == 200
    assert any(item["id"] == appt_id for item in pending.json()["appointments"])

    assigned = client.patch(
        f"/api/appointments/{appt_id}/assign",
        headers={"Authorization": f"Bearer {a_tok}"},
        json={"doctor_id": d_id},
    )
    assert assigned.status_code == 200
    assert assigned.json()["appointment"]["status"] == "assigned"
    assert assigned.json()["appointment"]["doctor_id"] == d_id

    # Patient & assigned doctor both see 'assigned' status
    p_view = client.get(f"/api/appointments/{appt_id}", headers={"Authorization": f"Bearer {p_tok}"})
    assert p_view.status_code == 200 and p_view.json()["appointment"]["status"] == "assigned"
    d_view = client.get(f"/api/appointments/{appt_id}", headers={"Authorization": f"Bearer {d_tok}"})
    assert d_view.status_code == 200 and d_view.json()["appointment"]["status"] == "assigned"

    # 4. ONLY assigned Doctor can open the workbench HTML; Admin and Patient get 403
    assert client.get(f"/ai/{module_type}", headers={"Authorization": f"Bearer {d_tok}"}).status_code == 200
    assert client.get(f"/ai/{module_type}", headers={"Authorization": f"Bearer {a_tok}"}).status_code == 403
    assert client.get(f"/ai/{module_type}", headers={"Authorization": f"Bearer {p_tok}"}).status_code == 403

    # 5. Doctor runs AI prediction proxy (mocked upstream HTTP) & saves run linked to patient & appointment
    class FakeUpstreamResponse:
        status_code = 200
        text = ""

        def json(self):
            return populated_mock

    with patch("ai_modules.router.httpx.AsyncClient.post", new=AsyncMock(return_value=FakeUpstreamResponse())) as m_post:
        pred = client.post(
            f"/ai/{module_type}/predict",
            headers={"Authorization": f"Bearer {d_tok}"},
            data={"appointment_id": str(appt_id)},
        )
        assert pred.status_code == 200
        assert pred.json()["diagnosis"] == populated_mock["diagnosis"]
        assert m_post.call_args.args[0] == expected_upstream

    conf_val = populated_mock["confidence"]
    conf_pct = conf_val * 100 if conf_val <= 1 else conf_val
    save_run = client.post(
        f"/ai/{module_type}/runs",
        headers={"Authorization": f"Bearer {d_tok}"},
        json={
            "appointment_id": appt_id,
            "ai_diagnosis": populated_mock["diagnosis"],
            "ai_confidence": conf_pct,
            "metrics": {"source_module": module_type, "raw_confidence": conf_val},
            "original_b64": png_data_url,
            "overlay_b64": png_data_url,
            "masks": {"primary_mask": png_data_url},
        },
    )
    assert save_run.status_code == 201
    run = save_run.json()["run"]
    assert run["patient_id"] == p_id
    assert run["appointment_id"] == appt_id
    assert save_run.json()["appointment_status"] == "analyzed"

    # Report is blocked before doctor sign-off
    pre_report = client.get(f"/reports/api/by-appointment/{appt_id}", headers={"Authorization": f"Bearer {p_tok}"})
    assert pre_report.status_code == 409

    # 6. Assigned doctor confirms or amends with structured clinical report fields
    findings_text = f"Detailed radiological/clinical observation for {module_type}."
    followup_text = "Follow up in 4 weeks with specialist review."
    signoff = client.patch(
        f"/ai/runs/{run['id']}/signoff",
        headers={"Authorization": f"Bearer {d_tok}"},
        json={
            "action": signoff_action,
            "diagnosis_category": "Abnormal — Specific Condition",
            "final_diagnosis": final_diag,
            "clinical_findings": findings_text,
            "doctor_notes": doctor_notes,
            "recommended_followup": followup_text,
        },
    )
    assert signoff.status_code == 200
    s_data = signoff.json()
    assert s_data["run"]["signoff_status"] == ("confirmed" if signoff_action == "confirm" else "amended")
    assert s_data["run"]["final_diagnosis"] == final_diag
    assert s_data["run"]["clinical_findings"] == findings_text
    assert s_data["run"]["recommended_followup"] == followup_text
    assert s_data["appointment_status"] == "signed_off"

    # Doctor workbench still retains raw AI decision-support outputs
    d_runs = client.get(f"/ai/runs/by-appointment/{appt_id}", headers={"Authorization": f"Bearer {d_tok}"}).json()["runs"]
    assert d_runs[0]["ai_confidence"] == conf_pct
    assert d_runs[0]["overlay_b64"] == png_data_url

    # 7. Patient views official medical report (NO raw AI confidence/telemetry exposed)
    rep_json = client.get(f"/reports/api/by-appointment/{appt_id}", headers={"Authorization": f"Bearer {p_tok}"})
    assert rep_json.status_code == 200
    rep = rep_json.json()["report"]
    assert rep["patient"]["id"] == p_id
    assert "ai_results" not in rep
    cr = rep["clinical_report"]
    assert cr["diagnosis_category"] == "Abnormal — Specific Condition"
    assert cr["final_diagnosis"] == final_diag
    assert cr["clinical_findings"] == findings_text
    assert cr["doctor_remarks"] == doctor_notes
    assert cr["recommended_followup"] == followup_text
    assert cr["medical_image_b64"] == png_data_url
    assert "MEDICAL VERIFICATION NOTICE" in rep["medical_disclaimer"]
    assert cr["verification_status"] == "Verified & Signed by Attending Physician"
    assert "signoff_status" not in cr

    rep_html = client.get(f"/reports/appointment/{appt_id}", headers={"Authorization": f"Bearer {p_tok}"})
    assert rep_html.status_code == 200
    assert "window.print()" in rep_html.text
    assert "Download PDF" in rep_html.text
    assert final_diag in rep_html.text
    assert findings_text in rep_html.text
    assert doctor_notes in rep_html.text
    assert followup_text in rep_html.text
    assert "Medical verification" in rep_html.text
    page_lower = rep_html.text.lower()
    for banned in ("huggingface", "softmax", "confirm ai", "hf.space", f"{conf_pct}"):
        assert banned not in page_lower

    # Patient downloads a real PDF (both /download and /pdf aliases); Admin cannot view the clinical report (403)
    from pypdf import PdfReader
    import io as _io

    for suffix in ("download", "pdf"):
        rep_dl = client.get(f"/reports/appointment/{appt_id}/{suffix}", headers={"Authorization": f"Bearer {p_tok}"})
        assert rep_dl.status_code == 200
        assert rep_dl.headers.get("content-type", "").startswith("application/pdf")
        disposition = rep_dl.headers.get("content-disposition", "")
        assert "attachment;" in disposition
        assert "Medical_Report_" in disposition
        assert disposition.endswith('.pdf"')
        assert rep_dl.content.startswith(b"%PDF-")
        pdf_text = "\n".join((page.extract_text() or "") for page in PdfReader(_io.BytesIO(rep_dl.content)).pages)
        pdf_norm = " ".join(pdf_text.split())
        assert final_diag in pdf_norm
        assert findings_text in pdf_norm
        assert doctor_notes in pdf_norm
        assert followup_text in pdf_norm
        assert "MEDICAL VERIFICATION NOTICE" in pdf_norm
        assert "Verified & Signed by Attending Physician" in pdf_norm
        assert "<b>" not in pdf_norm
        assert "&amp;" not in pdf_norm
        pdf_lower = pdf_norm.lower()
        for banned in ("huggingface", "softmax", "confirm ai", "hf.space", f"{conf_pct}"):
            assert banned not in pdf_lower
    assert client.get(f"/reports/api/by-appointment/{appt_id}", headers={"Authorization": f"Bearer {a_tok}"}).status_code == 403


def test_missing_and_invalid_image_error_handling(client: TestClient):
    """Verify clear 400 error responses for missing, empty, invalid-type, and corrupted images."""
    p_tok = _login(client, "patient@hms.local", "Patient123!")["access_token"]
    d_tok = _login(client, "dr.chest@hms.local", "Doctor123!")["access_token"]
    a_tok = _login(client, "admin@hms.local", "Admin123!")["access_token"]
    d_id = _login(client, "dr.chest@hms.local", "Doctor123!")["user"]["id"]

    # 1. Booking with non-image text file -> 400
    r_txt = client.post(
        "/api/appointments/",
        headers={"Authorization": f"Bearer {p_tok}"},
        data={"module_type": "chest_xray", "preferred_date": "2026-12-30"},
        files={"image": ("notes.txt", b"plain text", "text/plain")},
    )
    assert r_txt.status_code == 400

    # 2. Booking with empty 0-byte PNG -> 400
    r_empty = client.post(
        "/api/appointments/",
        headers={"Authorization": f"Bearer {p_tok}"},
        data={"module_type": "chest_xray", "preferred_date": "2026-12-30"},
        files={"image": ("empty.png", b"", "image/png")},
    )
    assert r_empty.status_code == 400

    # 3. Booking with corrupted PNG bytes -> 400
    r_corrupt = client.post(
        "/api/appointments/",
        headers={"Authorization": f"Bearer {p_tok}"},
        data={"module_type": "ovarian", "preferred_date": "2026-12-30"},
        files={"image": ("corrupt.png", b"\x89PNG\r\n\x1a\nCORRUPT", "image/png")},
    )
    assert r_corrupt.status_code == 400

    # 4. Booking without image succeeds, then running AI prediction without uploading an image -> 400
    r_no_img_book = client.post(
        "/api/appointments/",
        headers={"Authorization": f"Bearer {p_tok}"},
        data={"module_type": "chest_xray", "preferred_date": "2026-12-30"},
    )
    assert r_no_img_book.status_code == 201
    appt_id = r_no_img_book.json()["appointment"]["id"]
    client.patch(f"/api/appointments/{appt_id}/assign", headers={"Authorization": f"Bearer {a_tok}"}, json={"doctor_id": d_id})

    r_missing_pred = client.post(
        "/ai/chest_xray/predict",
        headers={"Authorization": f"Bearer {d_tok}"},
        data={"appointment_id": str(appt_id)},
    )
    assert r_missing_pred.status_code == 400
    assert "No medical image" in r_missing_pred.json()["detail"]

    # 5. Direct /predict with no file and no appointment_id -> 400
    r_empty_pred = client.post("/ai/ovarian/predict", headers={"Authorization": f"Bearer {d_tok}"})
    assert r_empty_pred.status_code == 400

    # 6. Direct /predict with corrupted bytes -> 400
    r_bad_pred = client.post(
        "/ai/retina/predict",
        headers={"Authorization": f"Bearer {d_tok}"},
        files={"file": ("broken.jpg", b"not-a-jpeg", "image/jpeg")},
    )
    assert r_bad_pred.status_code == 400

    # 7. Upload invalid file via separate image upload endpoint -> 400
    r_bad_upload = client.post(
        f"/api/appointments/{appt_id}/image",
        headers={"Authorization": f"Bearer {p_tok}"},
        files={"image": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert r_bad_upload.status_code == 400


def test_strict_rbac_separation_and_admin_crud(client: TestClient):
    """Verify strict separation of Admin, Doctor, and Patient responsibilities + HTML/API 401/403 handling."""
    a_tok = _login(client, "admin@hms.local", "Admin123!")["access_token"]
    d_tok = _login(client, "dr.gyne@hms.local", "Doctor123!")["access_token"]
    d_other_tok = _login(client, "dr.chest@hms.local", "Doctor123!")["access_token"]
    p_tok = _login(client, "patient@hms.local", "Patient123!")["access_token"]
    client.cookies.clear()  # Ensure anonymous checks below don't carry login cookies

    # 1. Browser HTML routes redirect unauthenticated users (303) & render 403 Access Denied for wrong roles
    r_anon_html = client.get("/admin/", headers={"Accept": "text/html"}, follow_redirects=False)
    assert r_anon_html.status_code == 303
    assert "/auth/login" in r_anon_html.headers["location"]

    r_anon_api = client.get("/admin/api/doctors")
    assert r_anon_api.status_code == 401

    # Browser cookie wrong-role -> 403 HTML Access Denied
    client.cookies.set("hms_token", client.post("/api/auth/login", json={"email": "patient@hms.local", "password": "Patient123!"}).json()["access_token"])
    r_pat_admin_html = client.get("/admin/", headers={"Accept": "text/html"})
    assert r_pat_admin_html.status_code == 403
    assert "ACCESS DENIED" in r_pat_admin_html.text
    client.cookies.clear()

    # 2. Doctor & Patient are blocked from ALL Admin-only endpoints (403)
    for tok in (d_tok, p_tok):
        hdr = {"Authorization": f"Bearer {tok}"}
        assert client.get("/admin/", headers=hdr).status_code == 403
        assert client.get("/admin/api/doctors", headers=hdr).status_code == 403
        assert client.get("/admin/api/patients", headers=hdr).status_code == 403
        assert client.get("/admin/api/settings", headers=hdr).status_code == 403
        assert client.put("/admin/api/settings", headers=hdr, json={"settings": {"hospital_name": "Hacked"}}).status_code == 403
        assert client.post("/admin/api/doctors", headers=hdr, json={
            "full_name": "Bad", "email": "bad@hms.local", "password": "Password123!", "department": "chest_xray"
        }).status_code == 403

    # 3. Admin is blocked from Doctor clinical routes & AI workbenches (403)
    a_hdr = {"Authorization": f"Bearer {a_tok}"}
    assert client.get("/doctor/", headers=a_hdr).status_code == 403
    for mod in ("ovarian", "retina", "chest_xray"):
        assert client.get(f"/ai/{mod}", headers=a_hdr).status_code == 403
        assert client.post(f"/ai/{mod}/predict", headers=a_hdr).status_code == 403
        assert client.post(f"/ai/{mod}/runs", headers=a_hdr, json={"appointment_id": 1, "ai_diagnosis": "Normal"}).status_code == 403
    assert client.get("/reports/preview", headers=a_hdr).status_code == 403

    # 4. Admin Doctor CRUD: create, edit department, deactivate (blocks login), reactivate, delete
    c_doc = client.post("/admin/api/doctors", headers=a_hdr, json={
        "full_name": "Dr. New Eye",
        "email": "dr.neweye@hms.local",
        "password": "Password123!",
        "department": "diabetic_retinopathy",
        "phone": "+92-300-1111111",
    })
    assert c_doc.status_code == 201
    new_doc_id = c_doc.json()["doctor"]["id"]

    u_doc = client.patch(f"/admin/api/doctors/{new_doc_id}", headers=a_hdr, json={
        "department": "chest_xray", "full_name": "Dr. Updated Chest"
    })
    assert u_doc.status_code == 200
    assert u_doc.json()["doctor"]["department"] == "chest_xray"

    deact = client.patch(f"/admin/api/doctors/{new_doc_id}/status", headers=a_hdr, json={"is_active": False})
    assert deact.status_code == 200 and deact.json()["doctor"]["is_active"] is False
    assert client.post("/api/auth/login", json={"email": "dr.neweye@hms.local", "password": "Password123!"}).status_code == 403

    # 5. Admin Patient CRUD + intake booking & doctor reassignment
    c_pat = client.post("/admin/api/patients", headers=a_hdr, json={
        "full_name": "Managed Patient", "email": "managed_p@hms.local", "password": "Password123!"
    })
    assert c_pat.status_code == 201
    new_pat_id = c_pat.json()["patient"]["id"]
    assert client.patch(f"/admin/api/patients/{new_pat_id}", headers=a_hdr, json={"phone": "03009999999"}).status_code == 200

    # Unauthenticated walk-in intake booking -> pending_assignment -> Admin assigns dr.gyne
    intake = client.post("/api/appointments/intake", data={
        "patient_full_name": "Walkin Intake",
        "patient_age": "35",
        "patient_gender": "Female",
        "patient_contact": "0321-5555555",
        "department": "ovarian_tumor",
        "preferred_date": "2026-12-31",
        "chief_complaint": "Pelvic screening",
    })
    assert intake.status_code == 201
    intake_id = intake.json()["appointment"]["id"]
    assert intake.json()["appointment"]["status"] == "pending_assignment"

    gyne_id = _login(client, "dr.gyne@hms.local", "Doctor123!")["user"]["id"]
    chest_id = _login(client, "dr.chest@hms.local", "Doctor123!")["user"]["id"]
    assert client.patch(f"/admin/api/appointments/{intake_id}/assign", headers=a_hdr, json={"doctor_id": gyne_id}).status_code == 200
    # Reassign to chest doctor and verify dr.gyne loses access while dr.chest gains access
    assert client.patch(f"/admin/api/appointments/{intake_id}/assign", headers=a_hdr, json={"doctor_id": chest_id}).status_code == 200
    assert client.get(f"/api/appointments/{intake_id}", headers={"Authorization": f"Bearer {d_tok}"}).status_code == 403
    assert client.get(f"/api/appointments/{intake_id}", headers={"Authorization": f"Bearer {d_other_tok}"}).status_code == 200

    # Admin updates settings & deletes test doctor/patient cleanly
    s_upd = client.put("/admin/api/settings", headers=a_hdr, json={"settings": {"hospital_name": "City AI Hospital"}})
    assert s_upd.status_code == 200
    assert any(s["key"] == "hospital_name" and s["value"] == "City AI Hospital" for s in s_upd.json()["settings"])
    assert client.delete(f"/admin/api/doctors/{new_doc_id}", headers=a_hdr).status_code == 200
    assert client.delete(f"/admin/api/patients/{new_pat_id}", headers=a_hdr).status_code == 200


def test_book_appointment_intake_and_admin_doctor_flow(client: TestClient):
    """Verify Book an Appointment page, new-patient account creation, Admin filtering, and Doctor isolation."""
    # 1. Book an Appointment page and public doctors endpoint work
    r_page = client.get("/appointments/book")
    assert r_page.status_code == 200
    assert "diabetic_retinopathy" in r_page.text
    assert "ovarian_tumor" in r_page.text
    assert "chest_xray" in r_page.text

    r_docs = client.get("/api/appointments/doctors?department=diabetic_retinopathy")
    assert r_docs.status_code == 200
    docs = r_docs.json()["doctors"]
    assert any(d["department"] == "diabetic_retinopathy" for d in docs)

    # 2. New patient submits intake form without an account -> creates patient user + pending_assignment
    png_bytes = _make_png_bytes()
    r_intake = client.post(
        "/api/appointments/intake",
        data={
            "patient_full_name": "Zainab Tariq",
            "patient_age": "54",
            "patient_gender": "Female",
            "patient_contact": "+92-300-7777777",
            "patient_email": "zainab_new@example.com",
            "patient_password": "MyPassword123!",
            "department": "diabetic_retinopathy",
            "preferred_date": "2026-12-29",
            "chief_complaint": "Blurry vision and floaters for 2 weeks",
        },
        files={"image": ("retina_intake.png", png_bytes, "image/png")},
    )
    assert r_intake.status_code == 201, r_intake.text
    body = r_intake.json()
    assert body["patient_account_created"] is True
    appt = body["appointment"]
    assert appt["status"] == "pending_assignment"
    assert appt["department"] == "diabetic_retinopathy"
    assert appt["module_type"] == "retina"
    assert appt["patient_id"] is not None

    # Newly created patient can sign in with their chosen password and see ONLY their appointment
    p_login = _login(client, "zainab_new@example.com", "MyPassword123!")
    assert p_login["user"]["role"] == "patient"
    p_tok = p_login["access_token"]
    client.cookies.clear()

    # Subsequent booking with existing email links cleanly without creating duplicate user or leaking data
    r_repeat = client.post(
        "/api/appointments/intake",
        data={
            "patient_full_name": "Zainab Tariq",
            "patient_age": "54",
            "patient_gender": "Female",
            "patient_contact": "+92-300-7777777",
            "patient_email": "zainab_new@example.com",
            "department": "chest_xray",
            "preferred_date": "2026-12-30",
            "chief_complaint": "Mild cough",
        },
    )
    assert r_repeat.status_code == 201
    assert r_repeat.json()["patient_account_created"] is False

    # 3. Admin filters queue by department & status, then assigns specialist doctor -> assigned
    a_tok = _login(client, "admin@hms.local", "Admin123!")["access_token"]
    client.cookies.clear()
    a_hdr = {"Authorization": f"Bearer {a_tok}"}

    r_filtered = client.get(
        "/admin/api/appointments?department=diabetic_retinopathy&status=pending_assignment",
        headers=a_hdr,
    )
    assert r_filtered.status_code == 200
    assert any(x["id"] == appt["id"] for x in r_filtered.json()["appointments"])

    retina_doc_id = _login(client, "dr.retina@hms.local", "Doctor123!")["user"]["id"]
    client.cookies.clear()
    r_assign = client.patch(
        f"/admin/api/appointments/{appt['id']}/assign",
        headers=a_hdr,
        json={"doctor_id": retina_doc_id},
    )
    assert r_assign.status_code == 200
    assert r_assign.json()["appointment"]["status"] == "assigned"

    # 4. Doctor Panel API shows ONLY appointments assigned to dr.retina (not Zainab's chest_xray case)
    d_ret_tok = _login(client, "dr.retina@hms.local", "Doctor123!")["access_token"]
    d_chest_tok = _login(client, "dr.chest@hms.local", "Doctor123!")["access_token"]
    client.cookies.clear()

    ret_appts = client.get("/api/appointments/", headers={"Authorization": f"Bearer {d_ret_tok}"}).json()["appointments"]
    chest_appts = client.get("/api/appointments/", headers={"Authorization": f"Bearer {d_chest_tok}"}).json()["appointments"]
    assert any(x["id"] == appt["id"] for x in ret_appts)
    assert not any(x["id"] == appt["id"] for x in chest_appts)

    # Patient sees updated assigned status & can open /patient/ workspace (Admin/Doctor blocked with 403)
    assert client.get("/patient/", headers={"Authorization": f"Bearer {p_tok}"}).status_code == 200
    assert client.get("/patient/", headers=a_hdr).status_code == 403
    assert client.get("/patient/", headers={"Authorization": f"Bearer {d_ret_tok}"}).status_code == 403
    p_appts = client.get("/api/appointments/", headers={"Authorization": f"Bearer {p_tok}"}).json()["appointments"]
    mine = [x for x in p_appts if x["id"] == appt["id"]][0]
    assert mine["status"] == "assigned"
    assert mine["doctor_name"] == "Dr. Bilal Raza"


