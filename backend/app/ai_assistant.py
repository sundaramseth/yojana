import json
import re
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

    state_label = (
        "Uttar Pradesh"
        if state_code == "UP"
        else ("Madhya Pradesh" if state_code == "MP" else state_code)
    )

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
                    if extra_tips:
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


def _extract_json_array(raw_text: str) -> List[Dict[str, Any]]:
    """Safely extract a JSON array from Gemini output (handles markdown fences)."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    data = json.loads(cleaned[start : end + 1])
    return data if isinstance(data, list) else []


def _sanitize_scheme(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Validate an AI-discovered scheme before saving to the DB."""
    if not isinstance(item, dict):
        return None
    raw_id = str(item.get("id") or "").strip().lower()
    slug = re.sub(r"[^a-z0-9-]+", "-", raw_id).strip("-")
    if not slug or len(slug) < 4:
        return None

    state_code = str(item.get("state_code") or "").upper().strip()
    if state_code not in ("UP", "MP", "ALL"):
        return None

    official_url = str(item.get("official_url") or "").strip()
    if not official_url.startswith("https://") or (
        ".gov.in" not in official_url.lower() and ".nic.in" not in official_url.lower()
    ):
        return None

    name_en = str(item.get("name_en") or "").strip()
    name_hi = str(item.get("name_hi") or name_en).strip()
    if not name_en or not name_hi:
        return None

    benefit_en = str(item.get("benefit_en") or "").strip()
    benefit_hi = str(item.get("benefit_hi") or benefit_en).strip()
    desc_en = str(item.get("description_en") or benefit_en or name_en).strip()
    desc_hi = str(item.get("description_hi") or benefit_hi or name_hi).strip()
    elig_en = str(item.get("eligibility_text_en") or "Check official portal for eligibility.").strip()
    elig_hi = str(item.get("eligibility_text_hi") or "पात्रता की जानकारी आधिकारिक पोर्टल पर देखें।").strip()

    category = str(item.get("category") or "welfare").strip().lower()
    docs = item.get("required_documents")
    if not isinstance(docs, list) or not docs:
        docs = ["aadhaar_card", "bank_passbook"]
    steps = item.get("self_fill_steps_hi")
    if not isinstance(steps, list) or not steps:
        steps = [
            f"आधिकारिक पोर्टल ({official_url}) खोलें।",
            "आधार और मोबाइल नंबर से रजिस्ट्रेशन करें।",
            "जरूरी डॉक्यूमेंट अपलोड कर आवेदन सबमिट करें।",
        ]

    return {
        "id": slug[:64],
        "state_code": state_code,
        "category": category[:32],
        "name_en": name_en[:160],
        "name_hi": name_hi[:160],
        "benefit_en": benefit_en[:240] or name_en[:240],
        "benefit_hi": benefit_hi[:240] or name_hi[:240],
        "description_en": desc_en[:600],
        "description_hi": desc_hi[:600],
        "official_url": official_url,
        "eligibility_rules": item.get("eligibility_rules") if isinstance(item.get("eligibility_rules"), dict) else {},
        "eligibility_text_hi": elig_hi[:400],
        "eligibility_text_en": elig_en[:400],
        "required_documents": [str(d).strip().lower().replace(" ", "_") for d in docs[:8]],
        "self_fill_steps_hi": [str(s).strip() for s in steps[:6]],
        "agent_fee_inr": int(item.get("agent_fee_inr") or config.AGENT_ASSIST_FEE_INR),
    }


def check_live_scheme_updates(existing_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Fetch newly announced UP/MP/Central government schemes via Gemini + Google Search grounding."""
    if not config.GEMINI_API_KEY:
        return {
            "ok": False,
            "configured": False,
            "fetched_count": 0,
            "saved_count": 0,
            "message": "GEMINI_API_KEY is not set in environment variables. Add it in Render to enable daily AI scheme discovery.",
            "suggestions": [],
        }

    existing_preview = ", ".join((existing_ids or [])[:40])
    prompt = (
        "Search official Indian government portals (.gov.in and .nic.in) for active or newly launched "
        "welfare schemes in Uttar Pradesh (UP), Madhya Pradesh (MP), or Central India (ALL) that are NOT in this list: "
        f"[{existing_preview}].\n"
        "Return ONLY a valid JSON array of up to 5 verified schemes. Each object must have:\n"
        "id (lowercase kebab-case slug), state_code ('UP' | 'MP' | 'ALL'), "
        "category ('women'|'pension'|'student'|'farmer'|'ration'|'employment'|'health'|'housing'|'welfare'), "
        "name_en, name_hi, benefit_en, benefit_hi, description_en, description_hi, "
        "official_url (MUST be a real https:// .gov.in or .nic.in URL), "
        "eligibility_text_hi, eligibility_text_en, "
        "required_documents (array of snake_case strings like ['aadhaar_card','bank_passbook']), "
        "self_fill_steps_hi (array of 3 short Hindi strings)."
    )

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.0-flash:generateContent?key={config.GEMINI_API_KEY}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.2},
    }

    try:
        with httpx.Client(timeout=25.0) as client:
            r = client.post(url, json=payload)
            if r.status_code != 200:
                return {
                    "ok": False,
                    "configured": True,
                    "fetched_count": 0,
                    "saved_count": 0,
                    "message": f"Gemini API returned status {r.status_code}. Please check API key / quota.",
                    "suggestions": [],
                }
            data = r.json()
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            raw_text = "\n".join(p.get("text", "") for p in parts if p.get("text"))
            raw_items = _extract_json_array(raw_text)
            valid: List[Dict[str, Any]] = []
            for item in raw_items:
                cleaned = _sanitize_scheme(item)
                if cleaned:
                    valid.append(cleaned)
            return {
                "ok": True,
                "configured": True,
                "fetched_count": len(valid),
                "saved_count": 0,
                "message": (
                    f"Found {len(valid)} verified .gov.in/.nic.in schemes via Gemini AI."
                    if valid
                    else "Gemini completed search but returned no new valid .gov.in/.nic.in schemes."
                ),
                "suggestions": valid,
            }
    except Exception as exc:
        return {
            "ok": False,
            "configured": True,
            "fetched_count": 0,
            "saved_count": 0,
            "message": f"AI scheme sync error: {str(exc)}",
            "suggestions": [],
        }
