# Yojana Sahayak (योजना सहायक) — Zero-Cost MVP

> **Disclaimer:** यह कोई सरकारी ऐप या वेबसाइट नहीं है। यह एक प्राइवेट सुविधा (facilitation) प्लेटफॉर्म है जो नागरिकों को सरकारी योजनाओं की जानकारी और फॉर्म भरने में मदद करता है। सभी आधिकारिक लिंक `.gov.in` पोर्टल्स पर जाते हैं।

## Project Structure (Monorepo)
- `supabase/` — PostgreSQL database schema (`schema.sql`) for Supabase Free Tier
- `backend/` — Python + FastAPI API server (Step 1 ✅)
- `web/` — React + Vite + Tailwind Citizen Portal & Agent Dashboard (Step 2 ✅)
- `mobile/` — React Native + Expo Android APK (Step 3 — Upcoming)

---

## Step 1: Run Backend Locally (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --port 8000
```

Open API Docs: `http://127.0.0.1:8000/docs`

---

## Step 2: Run Website + Agent Dashboard Locally (New PowerShell Terminal)

```powershell
cd web
Copy-Item .env.example .env
npm install
npm run dev
```

Open Web App: `http://localhost:5173`
