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

    # 4. Doctor & Admin can open the workbench HTML; Patient cannot
    assert client.get(f"/ai/{module_type}", headers={"Authorization": f"Bearer {d_tok}"}).status_code == 200
    assert client.get(f"/ai/{module_type}", headers={"Authorization": f"Bearer {a_tok}"}).status_code == 200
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

    # 6. Assigned doctor confirms or amends AI findings
    signoff = client.patch(
        f"/ai/runs/{run['id']}/signoff",
        headers={"Authorization": f"Bearer {d_tok}"},
        json={"action": signoff_action, "final_diagnosis": final_diag, "doctor_notes": doctor_notes},
    )
    assert signoff.status_code == 200
    assert signoff.json()["run"]["signoff_status"] == ("confirmed" if signoff_action == "confirm" else "amended")
    assert signoff.json()["run"]["final_diagnosis"] == final_diag
    assert signoff.json()["appointment_status"] == "signed_off"

    # 7. Patient views JSON report & printable HTML report with disclaimer
    rep_json = client.get(f"/reports/api/by-appointment/{appt_id}", headers={"Authorization": f"Bearer {p_tok}"})
    assert rep_json.status_code == 200
    rep = rep_json.json()["report"]
    assert rep["patient"]["id"] == p_id
    assert rep["ai_results"]["ai_diagnosis"] == populated_mock["diagnosis"]
    assert rep["ai_results"]["overlay_b64"] == png_data_url
    assert rep["doctor_signoff"]["final_diagnosis"] == final_diag
    assert "MEDICAL DISCLAIMER" in rep["medical_disclaimer"]

    rep_html = client.get(f"/reports/appointment/{appt_id}", headers={"Authorization": f"Bearer {p_tok}"})
    assert rep_html.status_code == 200
    assert "window.print()" in rep_html.text
    assert final_diag in rep_html.text
    assert doctor_notes in rep_html.text
    assert "Medical Disclaimer" in rep_html.text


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
