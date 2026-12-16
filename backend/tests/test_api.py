import os
import tempfile
import unittest
from fastapi.testclient import TestClient

# Use isolated temp DB for tests
_, TEMP_DB = tempfile.mkstemp(suffix=".db")
os.environ["SQLITE_DB_PATH"] = TEMP_DB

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

        up_res = self.client.get("/api/schemes?state=UP")
        self.assertEqual(len(up_res.json()), 5)

        mh_res = self.client.get("/api/schemes?state=MH")
        self.assertEqual(len(mh_res.json()), 5)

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

    def test_agent_paid_application_flow(self):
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
        app_data = create_res.json()
        code = app_data["tracking_code"]
        self.assertEqual(app_data["fee_inr"], 50)
        self.assertEqual(app_data["payment_status"], "PENDING")
        self.assertTrue(app_data["upi_intent_url"].startswith("upi://pay?"))

        pay_res = self.client.post(
            f"/api/applications/{code}/confirm-payment",
            json={"upi_utr": "432198765432"},
        )
        self.assertEqual(pay_res.status_code, 200)
        self.assertEqual(pay_res.json()["payment_status"], "PAID")

        agent_res = self.client.patch(
            f"/api/agent/orders/{code}/status",
            json={
                "status": "COMPLETED",
                "message_hi": "PM-KISAN e-KYC सफलतापूर्वक पूरा हुआ।",
                "agent_name": "अमित (साइबर कैफे)",
            },
        )
        self.assertEqual(agent_res.status_code, 200)
        self.assertEqual(agent_res.json()["status"], "COMPLETED")
        self.assertEqual(len(agent_res.json()["logs"]), 3)


if __name__ == "__main__":
    unittest.main()
