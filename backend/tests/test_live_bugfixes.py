"""Regression tests for live Render/Vercel fixes (OCR diagnostics, Gemini 3.5+, Razorpay error surfacing, workflow_status sync, mobile_number filtering, guided browser mode)."""

import importlib
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import ai_assistant, config, db  # noqa: E402
from app.agents.gemini_client import GeminiService  # noqa: E402
from app.main import app  # noqa: E402
from app.services import payments_service  # noqa: E402
from pydantic import BaseModel  # noqa: E402


class _TinySchema(BaseModel):
    ok: bool


def test_config_gemini_default_and_clean_env(monkeypatch):
    assert config.DEFAULT_GEMINI_MODEL == "gemini-3.5-flash-lite"
    assert config.GEMINI_MODEL != "gemini-2.0-flash"

    monkeypatch.setenv("TEST_QUOTED_VAL", '  "rzp_test_abc123"  ')
    assert config._clean_env("TEST_QUOTED_VAL") == "rzp_test_abc123"

    monkeypatch.setenv("TEST_SINGLE_QUOTED", "'secret-value'")
    assert config._clean_env("TEST_SINGLE_QUOTED") == "secret-value"

    assert config._RETIRED_GEMINI_MODELS["gemini-2.0-flash"] == "gemini-3.5-flash-lite"
    assert config._RETIRED_GEMINI_MODELS["gemini-2.0-flash-lite"] == "gemini-3.5-flash-lite"


def test_gemini_client_omits_temperature_for_gemini_3_and_logs_error(monkeypatch):
    captured = {}

    def fake_transport(payload, _timeout):
        captured["payload"] = payload
        return 400, {"error": {"message": "API key not valid."}}

    monkeypatch.setattr(config, "GEMINI_MODEL", "gemini-3.5-flash-lite")
    svc = GeminiService(transport=fake_transport)
    parsed, meta = svc.generate_structured(
        agent_name="test_agent",
        operation="test_op",
        prompt="Return {\"ok\": true}",
        response_model=_TinySchema,
    )
    assert parsed is None
    assert meta["status"] == "HTTP_400"
    assert "API key not valid." in meta.get("error", "")
    gen_cfg = captured["payload"].get("generationConfig", {})
    assert "temperature" not in gen_cfg
    assert gen_cfg.get("responseMimeType") == "application/json"


def test_ai_assistant_filters_mobile_number_from_doc_checklist():
    scheme = {
        "id": "test-mobile-filter",
        "name_en": "Test Scheme",
        "name_hi": "टेस्ट योजना",
        "state_code": "UP",
        "official_url": "https://example.gov.in",
        "required_documents": ["aadhaar_card", "mobile_number", "bank_passbook"],
        "self_fill_steps_hi": ["Step 1"],
    }
    plan = ai_assistant.build_form_assistant_plan(scheme, {"citizen_name": "Test User"}, lang="en")
    joined = " ".join(plan["document_checklist"]).lower()
    assert "mobile" not in joined
    assert "aadhaar card" in joined
    assert "bank passbook" in joined


def test_health_exposes_non_secret_diagnostics(monkeypatch):
    monkeypatch.setattr(config, "RAZORPAY_KEY_ID", "rzp_test_dummy123")
    monkeypatch.setattr(config, "RAZORPAY_KEY_SECRET", "super-secret-do-not-expose")
    client = TestClient(app)

    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["razorpay_mode"] == "test"
    assert "tesseract_available" in body
    assert "tesseract_languages" in body
    assert "gemini_model" in body
    assert "browser_worker_configured" in body
    assert "super-secret-do-not-expose" not in r.text

    r_ready = client.get("/health/ready")
    assert r_ready.status_code == 200
    checks = r_ready.json()["checks"]
    assert "ocr_tesseract" in checks
    assert "gemini" in checks
    assert checks["razorpay"] == "test"
    assert "browser_worker" in checks


def test_razorpay_error_surfacing_without_secret_leak(monkeypatch):
    monkeypatch.setattr(config, "RAZORPAY_KEY_ID", "rzp_test_dummy123")
    monkeypatch.setattr(config, "RAZORPAY_KEY_SECRET", "super-secret-key-xyz")

    mock_resp = MagicMock()
    mock_resp.status_code = 401
    mock_resp.json.return_value = {"error": {"code": "BAD_REQUEST_ERROR", "description": "Authentication failed"}}

    order = {
        "id": "ord-test-1",
        "tracking_code": "YS-UP-TEST1",
        "mode": "AGENT_PAID",
        "fee_inr": 50,
        "payment_status": "PENDING",
    }
    with patch("app.services.phase7_db.find_reusable_created_transaction", return_value=None), patch(
        "app.services.payments_service.httpx.post", return_value=mock_resp
    ):
        with pytest.raises(Exception) as exc_info:
            payments_service.create_razorpay_order_for_application(order)
    msg = str(getattr(exc_info.value, "detail", exc_info.value))
    assert "HTTP 401" in msg
    assert "Authentication failed" in msg
    assert "super-secret-key-xyz" not in msg


def test_workflow_status_sync_and_legacy_draft_hydration(monkeypatch):
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    monkeypatch.setattr(config, "DATABASE_URL", "")
    monkeypatch.setattr(config, "SQLITE_DB_PATH", tmp.name)
    try:
        db.init_db()
        agent = db.get_agent_by_phone(config.DEFAULT_AGENT_PHONE)
        scheme = db.list_schemes()[0]

        paid_order = db.create_order(
            {
                "scheme_id": scheme["id"],
                "citizen_name": "Synthetic Tester",
                "citizen_phone": "9876500001",
                "state_code": "UP",
                "district": "Lucknow",
                "mode": "AGENT_PAID",
                "dpdp_consent": True,
            }
        )
        assert paid_order["workflow_status"] == "PAYMENT_PENDING"

        verified = db.verify_order_payment(paid_order["tracking_code"], agent["id"], True)
        assert verified["payment_status"] == "PAID"
        assert verified["workflow_status"] == "PAYMENT_SUCCESSFUL"

        filling = db.update_order_status(paid_order["tracking_code"], "FILLING", "Filling", agent["id"], agent["name"])
        assert filling["workflow_status"] == "FORM_FILLING"

        # Simulate legacy pre-migration-0005 row with workflow_status stuck at 'DRAFT' despite PAID + FILLING
        with db._ConnCtx() as conn:
            db._execute(
                conn,
                "UPDATE orders SET workflow_status = 'DRAFT' WHERE tracking_code = ?",
                (paid_order["tracking_code"],),
            )
            conn.commit()
        hydrated = db.get_order_by_tracking(paid_order["tracking_code"])
        assert hydrated["workflow_status"] == "FORM_FILLING"

        # Free mode should initialize as READY_FOR_APPLICATION
        free_order = db.create_order(
            {
                "scheme_id": scheme["id"],
                "citizen_name": "Synthetic Free",
                "citizen_phone": "9876500002",
                "state_code": "UP",
                "mode": "SELF_FREE",
                "dpdp_consent": True,
            }
        )
        assert free_order["workflow_status"] == "READY_FOR_APPLICATION"

        # Guided manual browser session returns guided_steps and official_url
        client = TestClient(app)
        from app.security import create_guest_order_token

        tok = create_guest_order_token(free_order["tracking_code"], free_order["citizen_phone"])
        r = client.post(
            "/api/browser/sessions",
            json={"tracking_code": free_order["tracking_code"], "requested_mode": "GUIDED_MANUAL"},
            headers={"X-Order-Token": tok},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["worker_used"] is False
        assert "official_url" in data
        assert isinstance(data.get("guided_steps"), list)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
