import os
import shutil
import tempfile
import unittest
from fastapi.testclient import TestClient

_, TEMP_DB = tempfile.mkstemp(suffix=".db")
TEMP_UPLOADS = tempfile.mkdtemp(prefix="yojana_uploads_")
os.environ["SQLITE_DB_PATH"] = TEMP_DB
os.environ["UPLOAD_DIR"] = TEMP_UPLOADS
os.environ["AGENT_PIN"] = "1234"

from app.main import app  # noqa: E402
from app import db  # noqa: E402


class TestYojanaAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(TEMP_DB):
            os.remove(TEMP_DB)
        if os.path.exists(TEMP_UPLOADS):
            shutil.rmtree(TEMP_UPLOADS, ignore_errors=True)

    def test_root_has_disclaimer(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["agent_fee_inr"], 50)
        self.assertIn("सरकारी ऐप", data["disclaimer_hi"])

    def test_schemes_seeded_10_up_and_mh(self):
        all_res = self.client.get("/api/schemes")
        self.assertEqual(all_res.status_code, 200)
        self.assertEqual(len(all_res.json()), 10)

    def test_eligibility_ladki_bahin(self):
        res = self.client.post(
            "/api/eligibility",
            json={
                "state": "MH",
                "age": 28,
                "annual_income_inr": 150000,
                "gender": "FEMALE",
                "occupation": "WOMAN_HOMEMAKER",
            },
        )
        self.assertEqual(res.status_code, 200)
        ids = [s["id"] for s in res.json()]
        self.assertIn("mh-ladki-bahin", ids)

    def test_full_real_form_document_and_receipt_flow(self):
        # 1. Create ₹50 Agent order
        create_res = self.client.post(
            "/api/applications",
            json={
                "scheme_id": "up-pm-kisan",
                "citizen_name": "रमेश कुमार",
                "citizen_phone": "9876543210",
                "state": "UP",
                "district": "लखनऊ",
                "mode": "AGENT_PAID",
                "notes_hi": "e-KYC करवाना है",
                "dpdp_consent": True,
            },
        )
        self.assertEqual(create_res.status_code, 201)
        code = create_res.json()["tracking_code"]

        # 2. Citizen uploads Aadhaar JPG
        doc_res = self.client.post(
            f"/api/applications/{code}/documents",
            data={"doc_type": "आधार कार्ड"},
            files={"file": ("aadhaar.jpg", b"fake-jpeg-bytes", "image/jpeg")},
        )
        self.assertEqual(doc_res.status_code, 200)
        self.assertEqual(len(doc_res.json()["documents"]), 1)

        # 3. Citizen confirms UPI UTR
        pay_res = self.client.post(
            f"/api/applications/{code}/confirm-payment",
            json={"upi_utr": "432198765432"},
        )
        self.assertEqual(pay_res.status_code, 200)
        self.assertEqual(pay_res.json()["payment_status"], "PAID")

        # 4. Agent endpoint without PIN should return 401
        unauth_res = self.client.get("/api/agent/orders")
        self.assertEqual(unauth_res.status_code, 401)

        # 5. Agent updates status & uploads receipt PDF with valid PIN
        headers = {"X-Agent-Pin": "1234"}
        agent_res = self.client.patch(
            f"/api/agent/orders/{code}/status",
            headers=headers,
            json={
                "status": "COMPLETED",
                "message_hi": "PM-KISAN e-KYC सफलतापूर्वक पूरा हुआ।",
                "agent_name": "अमित (साइबर कैफे)",
            },
        )
        self.assertEqual(agent_res.status_code, 200)

        receipt_res = self.client.post(
            f"/api/agent/orders/{code}/receipt",
            headers=headers,
            files={"file": ("receipt.pdf", b"%PDF-1.4 test", "application/pdf")},
        )
        self.assertEqual(receipt_res.status_code, 200)
        self.assertIsNotNone(receipt_res.json()["receipt"])

        # 6. Citizen downloads receipt
        dl_url = receipt_res.json()["receipt"]["download_url"]
        dl_res = self.client.get(dl_url)
        self.assertEqual(dl_res.status_code, 200)
        self.assertEqual(dl_res.content, b"%PDF-1.4 test")

        # 7. Citizen deletes uploaded docs (DPDP privacy)
        del_res = self.client.delete(f"/api/applications/{code}/documents")
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(len(del_res.json()["documents"]), 0)


if __name__ == "__main__":
    unittest.main()
