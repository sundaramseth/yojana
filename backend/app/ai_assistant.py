import base64
import json
import re
from typing import Any, Dict, List, Optional

import httpx

from . import config
from .logging_config import get_logger

logger = get_logger("ai")


def _gemini_endpoint() -> str:
    return f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"


def _gemini_headers() -> Dict[str, str]:
    # Pass API key via HTTP header rather than query string to prevent URL/proxy log exposure
    return {
        "Content-Type": "application/json",
        "x-goog-api-key": config.GEMINI_API_KEY,
    }


def _extract_gemini_error(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error")
        if isinstance(err, dict):
            return str(err.get("message") or "")[:200]
    except Exception:
        pass
    return ""


_NON_FILE_REQUIREMENTS = {"mobile_number", "mobile", "phone_number", "phone", "email"}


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

    docs = [
        d.replace("_", " ").title()
        for d in (scheme.get("required_documents") or [])
        if str(d).strip().lower() not in _NON_FILE_REQUIREMENTS
    ]
    steps = list(scheme.get("self_fill_steps_hi") or [])
    if not steps:
        steps = [
            f"आधिकारिक पोर्टल ({scheme['official_url']}) खोलें।",
            "ऊपर दिए गए हर बॉक्स के आगे 'Copy' बटन दबाकर विवरण पेस्ट करें।",
            "जरूरी डॉक्यूमेंट अपलोड करें, CAPTCHA और आधार OTP खुद डालकर सबमिट करें।",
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
            with httpx.Client(timeout=8.0) as client:
                r = client.post(
                    _gemini_endpoint(),
                    headers=_gemini_headers(),
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                )
                if r.status_code == 200:
                    text = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                    extra_tips = [ln.strip("-*• ").strip() for ln in text.splitlines() if ln.strip()]
                    if extra_tips:
                        steps.extend(extra_tips[:2])
                        powered_by = "Gemini AI + Yojana Guided Assistant"
                else:
                    logger.warning(
                        "Gemini tip generation non-200",
                        extra={"extra_fields": {"status_code": r.status_code, "model": config.GEMINI_MODEL, "error": _extract_gemini_error(r)}},
                    )
        except Exception:
            logger.warning("Gemini tip generation failed; returning guided fallback")

    return {
        "scheme_id": scheme["id"],
        "scheme_name": scheme_name,
        "official_url": scheme["official_url"],
        "prepared_fields": prepared_fields,
        "document_checklist": docs,
        "guided_steps": steps,
        "voice_script_hi": voice_script_hi,
        "captcha_otp_note_hi": "सुरक्षा नियम: सरकारी पोर्टल्स पर CAPTCHA और आधार OTP का अंतिम चरण हमेशा यूज़र को खुद दर्ज करना होता है—हमारा वेबसाइट-आधारित AI आपके लिए डेटा और गाइड तैयार करता है ताकि आप सुरक्षित रूप से फॉर्म भर सकें।",
        "captcha_otp_note_en": "Security notice: On official .gov.in portals, CAPTCHA and Aadhaar OTP must always be entered directly by the citizen. Our website-only AI prepares every field and guides you safely.",
        "powered_by": powered_by,
    }


def _extract_json_array(raw_text: str) -> List[Dict[str, Any]]:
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
        "automation_policy": "GUIDED_MANUAL_ONLY",
    }


def check_live_scheme_updates(existing_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    if not config.GEMINI_API_KEY:
        return {
            "ok": False,
            "configured": False,
            "fetched_count": 0,
            "saved_count": 0,
            "message": "GEMINI_API_KEY is not set in environment variables.",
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

    payload: Dict[str, Any] = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
    }
    if config.GEMINI_MODEL.startswith(("gemini-1.", "gemini-2.")):
        payload["generationConfig"] = {"temperature": 0.2}

    try:
        with httpx.Client(timeout=25.0) as client:
            r = client.post(_gemini_endpoint(), headers=_gemini_headers(), json=payload)
            if r.status_code != 200:
                err_msg = _extract_gemini_error(r)
                logger.warning(
                    "Gemini scheme sync returned non-200",
                    extra={"extra_fields": {"status_code": r.status_code, "model": config.GEMINI_MODEL, "error": err_msg}},
                )
                return {
                    "ok": False,
                    "configured": True,
                    "fetched_count": 0,
                    "saved_count": 0,
                    "message": f"Gemini API returned status {r.status_code}" + (f": {err_msg}" if err_msg else ". Please check API key / quota."),
                    "suggestions": [],
                }
            data = r.json()
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            raw_text = "\n".join(p.get("text", "") for p in parts if p.get("text"))
            raw_items = _extract_json_array(raw_text)
            valid = [c for item in raw_items if (c := _sanitize_scheme(item))]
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
    except Exception:
        logger.warning("AI scheme sync error")
        return {
            "ok": False,
            "configured": True,
            "fetched_count": 0,
            "saved_count": 0,
            "message": "AI scheme sync failed due to an upstream connection error.",
            "suggestions": [],
        }


DOC_DISPLAY_NAMES = {
    "aadhaar_front": "Aadhaar Card FRONT side (must clearly show photo, name, DOB, and Aadhaar number)",
    "aadhaar_back": "Aadhaar Card BACK side (must clearly show full address and QR code)",
    "aadhaar_card": "Indian Aadhaar Card",
    "passport_photo": "Passport-size face photograph of a single person",
    "previous_marksheet": "School/College Marksheet or academic grade sheet",
    "income_certificate": "Official Income Certificate (आय प्रमाण पत्र)",
    "caste_certificate": "Official Caste Certificate (जाति प्रमाण पत्र)",
    "domicile_certificate": "Official Domicile/Residence Certificate (निवास प्रमाण पत्र)",
    "bank_passbook": "Bank Passbook front page showing account holder name, account number, and IFSC code",
    "samagra_id": "MP Samagra ID card or printout",
}


def verify_document_with_ai(
    doc_type: str,
    content: bytes,
    content_type: str,
) -> Dict[str, Any]:
    if not content_type.startswith("image/"):
        return {
            "checked": False,
            "valid": True,
            "detected_type": "pdf_or_file",
            "message_hi": "PDF फाइल प्राप्त हुई। इमेज न होने के कारण ऑटो-विज़न जाँच स्किप की गई।",
            "powered_by": "basic_file_check",
        }
    if not config.GEMINI_API_KEY:
        return {
            "checked": False,
            "valid": True,
            "detected_type": "unverified",
            "message_hi": "फाइल वैध है। AI विज़न जाँच के लिए GEMINI_API_KEY सेट होना ज़रूरी है।",
            "powered_by": "basic_file_check",
        }

    expected = DOC_DISPLAY_NAMES.get(doc_type, doc_type.replace("_", " "))
    b64 = base64.b64encode(content).decode("ascii")
    prompt = (
        "You are a strict document checker for an Indian government-scheme helper app. "
        f"The user tried to upload: '{expected}'. "
        "Inspect the image carefully and respond ONLY with a JSON object:\n"
        '{"valid": true/false, "detected_type": "short name", "message_hi": "1 short Hindi sentence saying if it matches and is readable or what is wrong"}\n'
        "Do NOT repeat or transcribe any Aadhaar number, PAN number, or bank account number in your response. "
        "Mark valid=false if it is clearly a different document, blank, extremely blurry, or wrong side of Aadhaar."
    )
    payload: Dict[str, Any] = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": content_type, "data": b64}},
                ]
            }
        ],
    }
    if config.GEMINI_MODEL.startswith(("gemini-1.", "gemini-2.")):
        payload["generationConfig"] = {"temperature": 0.1}
    try:
        with httpx.Client(timeout=15.0) as client:
            r = client.post(_gemini_endpoint(), headers=_gemini_headers(), json=payload)
            if r.status_code != 200:
                err_msg = _extract_gemini_error(r)
                logger.warning(
                    "Gemini document check non-200",
                    extra={"extra_fields": {"status_code": r.status_code, "model": config.GEMINI_MODEL, "error": err_msg}},
                )
                return {
                    "checked": False,
                    "valid": True,
                    "detected_type": "api_error",
                    "message_hi": f"AI जाँच अभी उपलब्ध नहीं है (status {r.status_code})।",
                    "powered_by": "gemini_unavailable",
                }
            parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
            raw_text = "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()
            fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw_text)
            if fence:
                raw_text = fence.group(1).strip()
            start, end = raw_text.find("{"), raw_text.rfind("}")
            if start != -1 and end > start:
                parsed = json.loads(raw_text[start : end + 1])
                return {
                    "checked": True,
                    "valid": bool(parsed.get("valid", False)),
                    "detected_type": str(parsed.get("detected_type") or "unknown")[:60],
                    "message_hi": str(parsed.get("message_hi") or "डॉक्यूमेंट जाँचा गया।")[:220],
                    "powered_by": "gemini_vision",
                }
    except Exception:
        logger.warning("Gemini document check failed")
        return {
            "checked": False,
            "valid": True,
            "detected_type": "error",
            "message_hi": "AI जाँच में तकनीकी समस्या आई। कृपया फोटो साफ होने की पुष्टि करें।",
            "powered_by": "gemini_error",
        }
    return {
        "checked": False,
        "valid": True,
        "detected_type": "unparsed",
        "message_hi": "कृपया फोटो साफ और सही होने की पुष्टि करें।",
        "powered_by": "basic_file_check",
    }


def chat_with_scheme_ai(
    scheme: Dict[str, Any],
    message: str,
    missing_docs: Optional[List[str]] = None,
    profile: Optional[Dict[str, Any]] = None,
    lang: str = "hi",
) -> Dict[str, Any]:
    missing = missing_docs or []
    if not config.GEMINI_API_KEY:
        reply = (
            f"{scheme['name_hi']} के लिए आधिकारिक पोर्टल {scheme['official_url']} है। "
            + (
                f"आपके ये डॉक्यूमेंट अभी बाकी हैं: {', '.join(missing)}।"
                if missing
                else "आपके जरूरी डॉक्यूमेंट तैयार हैं — अब ऊपर Copy बटन से जानकारी पोर्टल पर पेस्ट करें।"
            )
        )
        return {"reply": reply, "powered_by": "guided_fallback"}

    # Minimize PII sent to LLM: exclude phone, raw IDs, tokens
    safe_profile = {
        k: v
        for k, v in (profile or {}).items()
        if k in ("state_code", "district", "age", "gender", "occupation", "annual_income_inr") and v is not None
    }
    prompt = (
        "You are Yojana Sahayak AI, a warm, concise Hindi/Hinglish helper for Indian citizens.\n"
        f"Scheme: {scheme['name_en']} ({scheme['name_hi']})\n"
        f"Benefit: {scheme['benefit_hi']}\n"
        f"Official URL: {scheme['official_url']}\n"
        f"Eligibility: {scheme['eligibility_text_hi']}\n"
        f"Required Docs: {', '.join(scheme.get('required_documents') or [])}\n"
        f"Missing Docs for this user: {', '.join(missing) if missing else 'None'}\n"
        f"User Eligibility Context: {json.dumps(safe_profile, ensure_ascii=False)}\n"
        f"Rules: Answer in 2-4 simple sentences in {'Hindi/Hinglish' if lang == 'hi' else 'English'}. "
        "Never claim you can bypass CAPTCHA, Aadhaar OTP, or auto-submit without user approval.\n"
        f"User question: {message[:1000]}"
    )
    try:
        with httpx.Client(timeout=12.0) as client:
            r = client.post(
                _gemini_endpoint(),
                headers=_gemini_headers(),
                json={"contents": [{"parts": [{"text": prompt}]}]},
            )
            if r.status_code == 200:
                parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                text = "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()
                if text:
                    return {"reply": text, "powered_by": "gemini"}
            else:
                logger.warning(
                    "Gemini chat non-200",
                    extra={"extra_fields": {"status_code": r.status_code, "model": config.GEMINI_MODEL, "error": _extract_gemini_error(r)}},
                )
    except Exception:
        logger.warning("Gemini chat request failed; returning fallback")
    return {
        "reply": f"{scheme['name_hi']} का आधिकारिक पोर्टल: {scheme['official_url']}। बाकी डॉक्यूमेंट: {', '.join(missing) if missing else 'कोई नहीं'}।",
        "powered_by": "guided_fallback",
    }
