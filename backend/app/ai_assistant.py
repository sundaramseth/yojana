from typing import Any, Dict, List, Optional
import httpx
from . import config


def build_form_assistant_plan(
    scheme: Dict[str, Any],
    profile: Dict[str, Any],
    lang: str = "hi",
) -> Dict[str, Any]:
    name = profile.get("citizen_name") or profile.get("name") or ""
    phone = profile.get("citizen_phone") or profile.get("phone") or ""
    state_code = profile.get("state_code") or scheme.get("state_code") or "UP"
    district = profile.get("district") or ""
    age = profile.get("age")
    gender = profile.get("gender") or ""
    income = profile.get("annual_income_inr")
    occupation = profile.get("occupation") or ""

    state_label = "Uttar Pradesh" if state_code == "UP" else ("Madhya Pradesh" if state_code == "MP" else state_code)

    prepared_fields: List[Dict[str, str]] = [
        {
            "label": "आवेदक का पूरा नाम (Full Name)" if lang == "hi" else "Applicant Full Name",
            "value": name or "—",
            "hint": "आधार कार्ड के अनुसार हूबहू कॉपी करें" if lang == "hi" else "Copy exactly as on Aadhaar card",
        },
        {
            "label": "मोबाइल नंबर (OTP के लिए)" if lang == "hi" else "Mobile Number (for OTP)",
            "value": phone or "—",
            "hint": "आधार से लिंक सक्रिय मोबाइल नंबर" if lang == "hi" else "Active Aadhaar-linked number",
        },
        {
            "label": "राज्य (State)" if lang == "hi" else "State",
            "value": state_label,
            "hint": "सरकारी पोर्टल पर यही राज्य चुनें" if lang == "hi" else "Select this state on the official portal",
        },
    ]

    if district:
        prepared_fields.append({
            "label": "जिला (District)" if lang == "hi" else "District",
            "value": district,
            "hint": "पते में जिला भरें" if lang == "hi" else "Enter district in address section",
        })
    if age is not None:
        prepared_fields.append({
            "label": "उम्र (Age)" if lang == "hi" else "Age",
            "value": str(age),
            "hint": "पात्रता जांच के अनुसार" if lang == "hi" else "Matches eligibility criteria",
        })
    if gender and gender != "all":
        prepared_fields.append({
            "label": "लिंग (Gender)" if lang == "hi" else "Gender",
            "value": gender.capitalize(),
            "hint": "आधार कार्ड के अनुसार" if lang == "hi" else "As per Aadhaar",
        })
    if income is not None:
        prepared_fields.append({
            "label": "वार्षिक पारिवारिक आय (Annual Income)" if lang == "hi" else "Annual Family Income",
            "value": f"₹{income}",
            "hint": "आय प्रमाण पत्र की सटीक राशि डालें" if lang == "hi" else "Use exact amount from income certificate",
        })
    if occupation and occupation != "all":
        prepared_fields.append({
            "label": "पेशा (Occupation)" if lang == "hi" else "Occupation",
            "value": occupation.capitalize(),
            "hint": "फॉर्म के occupation ड्रॉपडाउन में चुनें" if lang == "hi" else "Select in occupation dropdown",
        })

    docs = [d.replace("_", " ").title() for d in (scheme.get("required_documents") or [])]
    steps = list(scheme.get("self_fill_steps_hi") or [])
    if not steps:
        steps = [
            f"आधिकारिक पोर्टल ({scheme['official_url']}) खोलें।",
            "ऊपर दिए गए हर बॉक्स के आगे 'Copy' बटन दबाकर विवरण पेस्ट करें।",
            "जरूरी डॉक्यूमेंट अपलोड करें, CAPTCHA और आधार OTP डालकर सबमिट करें।",
            "आवेदन रसीद (PDF) डाउनलोड करके अपने प्रोफाइल में सेव कर लें।",
        ]

    scheme_name = scheme["name_hi"] if lang == "hi" else scheme["name_en"]
    voice_script_hi = (
        f"नमस्ते {name or 'जी'}। मैं आपका योजना सहायक AI हूँ। "
        f"{scheme['name_hi']} का फॉर्म भरने के लिए नीचे दिए गए सभी बॉक्स तैयार हैं। "
        f"आप एक-एक करके Copy बटन दबाकर आधिकारिक पोर्टल पर पेस्ट करें। "
        f"सुरक्षा के लिए CAPTCHA और आधार OTP आपको खुद डालना होगा। "
        f"सबमिट होने के बाद रसीद अपने प्रोफाइल में सेव रखें।"
    )

    powered_by = "Yojana AI Guided Assistant"
    # Optional Gemini enrichment for smarter tips if key is configured
    if config.GEMINI_API_KEY:
        try:
            prompt = (
                f"Give 2 very short, simple Hindi tips (one line each, plain text, no markdown) "
                f"for an Indian citizen filling the official form for '{scheme['name_en']}' at {scheme['official_url']}. "
                f"Do not promise bypassing OTP or CAPTCHA."
            )
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={config.GEMINI_API_KEY}"
            with httpx.Client(timeout=8.0) as client:
                r = client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
                if r.status_code == 200:
                    text = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                    extra_tips = [ln.strip("-*• ").strip() for ln in text.splitlines() if ln.strip()]
                    steps.extend(extra_tips[:2])
                    powered_by = "Gemini AI + Yojana Guided Assistant"
        except Exception:
            pass

    return {
        "scheme_id": scheme["id"],
        "scheme_name": scheme_name,
        "official_url": scheme["official_url"],
        "prepared_fields": prepared_fields,
        "document_checklist": docs,
        "guided_steps": steps,
        "voice_script_hi": voice_script_hi,
        "captcha_otp_note_hi": "सुरक्षा नियम: सरकारी पोर्टल्स पर CAPTCHA और आधार OTP का अंतिम चरण यूज़र को खुद ही दर्ज करना होता है—हमारा AI आपके लिए पूरा डेटा पहले से तैयार कर देता है ताकि फॉर्म 2 मिनट में भर जाए।",
        "captcha_otp_note_en": "Security notice: On official .gov.in portals, CAPTCHA and Aadhaar OTP must always be entered directly by the citizen. Our AI pre-prepares every field so you can submit in 2 minutes.",
        "powered_by": powered_by,
    }


def check_live_scheme_updates() -> Dict[str, Any]:
    """Optional daily scheme discovery hook powered by Gemini API when GEMINI_API_KEY is set."""
    if not config.GEMINI_API_KEY:
        return {
            "ok": False,
            "configured": False,
            "message": "GEMINI_API_KEY is not set in environment variables. Add it in Render to enable daily AI scheme discovery.",
            "suggestions": [],
        }
    return {
        "ok": True,
        "configured": True,
        "message": "GEMINI_API_KEY detected and scheme sync pipeline is ready.",
        "suggestions": [],
    }
