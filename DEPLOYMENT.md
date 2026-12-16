# Yojana Sahayak — Zero-Cost Cloud Deployment Guide (₹0/month)

यह गाइड **Supabase (Free)** + **Render (Free)** + **Vercel (Free)** पर पूरा सिस्टम लाइव करने के लिए है।

---

## 1. Supabase Setup (Database + Private Storage)
1. [supabase.com](https://supabase.com) पर नया फ्री प्रोजेक्ट बनाएं (`yojana-sahayak`, Region: **Mumbai / ap-south-1**)।
2. **SQL Editor** खोलें और `supabase/schema.sql` का पूरा कोड पेस्ट करके **Run** करें।
3. **Storage -> Buckets** में जाएं और **2 Private Buckets** बनाएं (Public toggle **OFF** रखें):
   - `citizen-docs`
   - `official-receipts`
4. **Project Settings -> Database** से `Connection string (URI)` कॉपी करें (`DATABASE_URL`, `[YOUR-PASSWORD]` को अपने DB पासवर्ड से बदलें)।
5. **Project Settings -> API** से कॉपी करें:
   - `Project URL` (`SUPABASE_URL`)
   - `service_role` secret key (`SUPABASE_SERVICE_KEY`)

---

## 2. Backend Deploy on Render (Free Tier)
1. [render.com](https://render.com) पर GitHub से लॉगिन करें -> **New + -> Blueprint** (या **Web Service** चुनें, Root Directory: `backend`, Runtime: `Docker`)।
2. `render.yaml` अपने आप सर्विस `yojana-sahayak-api` सेट कर देगा। Environment Variables में ये मान भरें:
   - `DATABASE_URL`: Supabase Postgres URI
   - `SUPABASE_URL`: आपका Supabase URL
   - `SUPABASE_SERVICE_KEY`: Supabase `service_role` key
   - `DEFAULT_AGENT_PHONE`: आपका 10-अंक का एडमिन मोबाइल नंबर
   - `DEFAULT_AGENT_PASSWORD`: मजबूत पासवर्ड
   - `MERCHANT_UPI_ID`: आपकी UPI ID (जैसे `name@okicici`)
   - `ALLOWED_ORIGINS`: अभी `*` रखें, Vercel URL मिलने के बाद `https://your-app.vercel.app` कर दें।
3. Deploy होने के बाद `https://<your-render-app>.onrender.com/health` खोलकर चेक करें:
   ```json
   {"ok": true, "db_mode": "postgresql", "storage_mode": "supabase"}
   ```

---

## 3. Frontend + PWA Deploy on Vercel (Free Tier)
1. [vercel.com](https://vercel.com) पर GitHub से लॉगिन करें -> **Add New Project -> `sundaramseth/yojana` चुनें**।
2. **Root Directory** को `web` सेट करें (Framework Preset: `Vite`)।
3. **Environment Variables** में जोड़ें:
   - `VITE_API_BASE_URL` = `https://<your-render-app>.onrender.com`
4. **Deploy** पर क्लिक करें (`web/vercel.json` SPA रूटिंग संभालेगा)।
5. Vercel URL मिलने के बाद Render पर `ALLOWED_ORIGINS` को अपडेट करके `https://<your-vercel-app>.vercel.app` कर दें।

---

## 4. DPDP 15-Day Auto-Cleanup Cron (Optional Free)
[cron-job.org](https://cron-job.org) (फ्री) पर रोज़ रात 2 बजे एक `POST` कॉल सेट करें:
- URL: `https://<your-render-app>.onrender.com/api/admin/cleanup-expired-docs`
- Header: `X-Admin-Key: <आपकी ADMIN_CRON_KEY>`

---

## 5. Live End-to-End Smoke Test Checklist
- [ ] `https://<vercel-url>` पर UP और MP चुनने पर 12-12 योजनाएँ (कुल 20) दिख रही हैं।
- [ ] मोबाइल पर "Add to Home Screen" (PWA) विकल्प आ रहा है।
- [ ] एक डमी ₹50 आवेदन बनाकर फोटो अपलोड करें (कम्प्रैस होकर Supabase `citizen-docs` में सेव होनी चाहिए)।
- [ ] एजेंट पोर्टल में `DEFAULT_AGENT_PHONE` व पासवर्ड से लॉगिन करें, डॉक्यूमेंट Signed URL से खुलना चाहिए।
- [ ] UTR वेरिफाई करें, `WhatsApp Citizen for OTP` लिंक चेक करें, और टेस्ट रसीद PDF अपलोड करें।
- [ ] नागरिक `Track Status` टैब में `Phone + Tracking Code` से रसीद डाउनलोड कर सके।
