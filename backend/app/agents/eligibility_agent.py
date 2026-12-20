"""Agent 3 — Eligibility Assessment Agent.

Compares ONLY confirmed user profile + confirmed/corrected Vault OCR fields against
structured scheme criteria and returns one of 4 strict verdicts:
  ELIGIBLE | POTENTIALLY_ELIGIBLE | NOT_ELIGIBLE | MORE_INFO_REQUIRED

Never guarantees approval by the government.
"""

from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel

from . import AgentResult
from .gemini_client import GeminiService, gemini_service

VerdictType = Literal["ELIGIBLE", "POTENTIALLY_ELIGIBLE", "NOT_ELIGIBLE", "MORE_INFO_REQUIRED"]

DISCLAIMER_EN = "This assessment is informational only and does NOT guarantee approval by the government."
DISCLAIMER_HI = "यह पात्रता जाँच केवल मार्गदर्शन के लिए है और सरकारी स्वीकृति की गारंटी नहीं देती।"


class EligibilityCheckItem(BaseModel):
    criterion: str
    status: Literal["PASS", "FAIL", "MISSING", "CHECK_REQUIRED"]
    reason_en: str
    reason_hi: str
    source: str = "profile"


class EligibilityExplanation(BaseModel):
    summary_en: str
    summary_hi: str


def _age_from_dob(dob_str: Optional[str]) -> Optional[int]:
    if not dob_str:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            d = datetime.strptime(dob_str.strip(), fmt).date()
            today = date.today()
            return today.year - d.year - ((today.month, today.day) < (d.month, d.day))
        except ValueError:
            continue
    return None


def _norm_state(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    low = val.strip().lower()
    if low in ("up", "uttar pradesh", "उत्तर प्रदेश"):
        return "UP"
    if low in ("mp", "madhya pradesh", "मध्य प्रदेश"):
        return "MP"
    return val.strip().upper()


class EligibilityAssessmentAgent:
    name = "eligibility_assessment_agent"

    def __init__(self, llm: Optional[GeminiService] = None):
        self._llm = llm or gemini_service

    def assess(
        self,
        *,
        scheme: Dict[str, Any],
        user_profile: Dict[str, Any],
        verified_fields: Optional[Dict[str, Dict[str, Any]]] = None,
        use_ai_explanation: bool = False,
    ) -> AgentResult:
        vf = verified_fields or {}
        rules = scheme.get("eligibility_rules") or {}

        # Merge confirmed profile + confirmed Vault OCR provenance (OCR only overrides when confirmed!)
        def _pick(profile_key: str, ocr_key: Optional[str] = None):
            if ocr_key and ocr_key in vf and vf[ocr_key].get("display_value"):
                return vf[ocr_key]["display_value"], f"verified_doc:{vf[ocr_key].get('source_category', 'vault')}"
            val = user_profile.get(profile_key)
            if val is not None and str(val).strip() != "" and str(val).lower() != "all":
                return val, "profile"
            return None, "missing"

        checks: List[EligibilityCheckItem] = []

        # 1. State residency check
        scheme_state = scheme.get("state_code", "ALL")
        raw_state, state_src = _pick("state_code", "state")
        user_state = _norm_state(str(raw_state)) if raw_state else None
        if scheme_state in ("UP", "MP"):
            if not user_state:
                checks.append(EligibilityCheckItem(
                    criterion="state",
                    status="MISSING",
                    reason_en=f"Requires {scheme_state} residency; please confirm your state.",
                    reason_hi=f"यह योजना केवल {scheme_state} निवासियों के लिए है; कृपया अपना राज्य पुष्टि करें।",
                    source=state_src,
                ))
            elif user_state != scheme_state:
                checks.append(EligibilityCheckItem(
                    criterion="state",
                    status="FAIL",
                    reason_en=f"Scheme is for {scheme_state} residents, but your state is {user_state}.",
                    reason_hi=f"यह योजना {scheme_state} के लिए है, जबकि आपका राज्य {user_state} है।",
                    source=state_src,
                ))
            else:
                checks.append(EligibilityCheckItem(
                    criterion="state",
                    status="PASS",
                    reason_en=f"Matches {scheme_state} residency.",
                    reason_hi=f"{scheme_state} राज्य मानदंड पूरा होता है।",
                    source=state_src,
                ))

        # 2. Age check (profile age OR confirmed DOB)
        min_age = rules.get("min_age")
        max_age = rules.get("max_age")
        raw_age, age_src = _pick("age", None)
        age: Optional[int] = None
        if raw_age is not None:
            try:
                age = int(raw_age)
            except (TypeError, ValueError):
                age = None
        if age is None and "date_of_birth" in vf:
            age = _age_from_dob(vf["date_of_birth"].get("display_value"))
            if age is not None:
                age_src = f"verified_doc:{vf['date_of_birth'].get('source_category', 'vault')}"

        if min_age is not None or max_age is not None:
            lo = int(min_age) if min_age is not None else 0
            hi = int(max_age) if max_age is not None else 120
            if age is None:
                checks.append(EligibilityCheckItem(
                    criterion="age",
                    status="MISSING",
                    reason_en=f"Requires age between {lo} and {hi}; please provide age or verified DOB.",
                    reason_hi=f"आयु सीमा {lo}–{hi} वर्ष है; कृपया अपनी उम्र या सत्यापित जन्म तिथि जोड़ें।",
                    source=age_src,
                ))
            elif age < lo or age > hi:
                checks.append(EligibilityCheckItem(
                    criterion="age",
                    status="FAIL",
                    reason_en=f"Age {age} is outside allowed range {lo}–{hi}.",
                    reason_hi=f"आयु {age} वर्ष निर्धारित सीमा ({lo}–{hi} वर्ष) से बाहर है।",
                    source=age_src,
                ))
            else:
                checks.append(EligibilityCheckItem(
                    criterion="age",
                    status="PASS",
                    reason_en=f"Age {age} is within {lo}–{hi}.",
                    reason_hi=f"आयु {age} वर्ष निर्धारित सीमा ({lo}–{hi}) के भीतर है।",
                    source=age_src,
                ))

        # 3. Gender check
        rule_gender = str(rules.get("gender") or "all").lower()
        if rule_gender != "all":
            raw_g, g_src = _pick("gender", "gender")
            ug = str(raw_g).strip().lower() if raw_g else None
            if not ug:
                checks.append(EligibilityCheckItem(
                    criterion="gender",
                    status="MISSING",
                    reason_en=f"Scheme is restricted to '{rule_gender}'; please confirm your gender.",
                    reason_hi=f"यह योजना '{rule_gender}' श्रेणी के लिए है; कृपया लिंग पुष्टि करें।",
                    source=g_src,
                ))
            elif ug != rule_gender:
                checks.append(EligibilityCheckItem(
                    criterion="gender",
                    status="FAIL",
                    reason_en=f"Requires '{rule_gender}', profile has '{ug}'.",
                    reason_hi=f"आवश्यकता '{rule_gender}' है, जबकि प्रोफाइल में '{ug}' दर्ज है।",
                    source=g_src,
                ))
            else:
                checks.append(EligibilityCheckItem(
                    criterion="gender",
                    status="PASS",
                    reason_en=f"Matches '{rule_gender}' criterion.",
                    reason_hi=f"लिंग मानदंड ('{rule_gender}') पूरा होता है।",
                    source=g_src,
                ))

        # 4. Annual income check
        max_income = rules.get("max_income")
        if max_income is not None:
            raw_inc, inc_src = _pick("annual_income_inr", "annual_income_inr")
            inc: Optional[int] = None
            if raw_inc is not None:
                try:
                    inc = int(str(raw_inc).replace(",", "").strip())
                except ValueError:
                    inc = None
            if inc is None:
                checks.append(EligibilityCheckItem(
                    criterion="annual_income_inr",
                    status="MISSING",
                    reason_en=f"Requires annual income ≤ ₹{max_income}; please provide income or verified certificate.",
                    reason_hi=f"वार्षिक आय ₹{max_income} से कम होनी चाहिए; कृपया आय विवरण या प्रमाण पत्र जोड़ें।",
                    source=inc_src,
                ))
            elif inc > int(max_income):
                checks.append(EligibilityCheckItem(
                    criterion="annual_income_inr",
                    status="FAIL",
                    reason_en=f"Annual income ₹{inc} exceeds maximum ₹{max_income}.",
                    reason_hi=f"वार्षिक आय ₹{inc} अधिकतम सीमा ₹{max_income} से अधिक है।",
                    source=inc_src,
                ))
            else:
                checks.append(EligibilityCheckItem(
                    criterion="annual_income_inr",
                    status="PASS",
                    reason_en=f"Annual income ₹{inc} is within limit ₹{max_income}.",
                    reason_hi=f"वार्षिक आय ₹{inc} सीमा ₹{max_income} के भीतर है।",
                    source=inc_src,
                ))

        # 5. Occupation check
        rule_occ = rules.get("occupation")
        if rule_occ:
            raw_occ, occ_src = _pick("occupation", None)
            uocc = str(raw_occ).strip().lower() if raw_occ else None
            if not uocc:
                checks.append(EligibilityCheckItem(
                    criterion="occupation",
                    status="MISSING",
                    reason_en=f"Scheme targets '{rule_occ}'; please confirm your occupation.",
                    reason_hi=f"यह योजना '{rule_occ}' वर्ग के लिए है; कृपया अपना पेशा चुनें।",
                    source=occ_src,
                ))
            elif uocc != str(rule_occ).lower():
                checks.append(EligibilityCheckItem(
                    criterion="occupation",
                    status="FAIL",
                    reason_en=f"Requires occupation '{rule_occ}', profile has '{uocc}'.",
                    reason_hi=f"आवश्यक पेशा '{rule_occ}' है, जबकि प्रोफाइल में '{uocc}' दर्ज है।",
                    source=occ_src,
                ))
            else:
                checks.append(EligibilityCheckItem(
                    criterion="occupation",
                    status="PASS",
                    reason_en=f"Matches occupation '{rule_occ}'.",
                    reason_hi=f"पेशा मानदंड ('{rule_occ}') पूरा होता है।",
                    source=occ_src,
                ))

        # 6. Additional portal-only eligibility conditions (non-taxpayer, landholding, BPL, etc.)
        extra_text = (scheme.get("eligibility_text_en") or "").lower()
        if any(k in extra_text for k in ("tax", "bpl", "secc", "land", "death certificate", "daughter", "marriage", "epfo", "domicile")):
            checks.append(EligibilityCheckItem(
                criterion="official_additional_criteria",
                status="CHECK_REQUIRED",
                reason_en="Additional official conditions apply (e.g., BPL/non-taxpayer/land/family limit); verify on the .gov.in portal.",
                reason_hi="अतिरिक्त आधिकारिक शर्तें लागू होती हैं (जैसे BPL/आयकरदाता न होना/भूमि/परिवार सीमा); कृपया आधिकारिक पोर्टल पर पुष्टि करें।",
                source="scheme_rules",
            ))

        # Determine strict 4-way verdict
        fails = [c for c in checks if c.status == "FAIL"]
        missing = [c for c in checks if c.status == "MISSING"]
        extra_checks = [c for c in checks if c.status == "CHECK_REQUIRED"]

        if fails:
            verdict: VerdictType = "NOT_ELIGIBLE"
            confidence = 0.92
            summary_en = f"Not eligible based on {len(fails)} unmet criterion/criteria."
            summary_hi = f"{len(fails)} मानदंड पूरे न होने के कारण आप इस योजना के लिए पात्र नहीं दिखते।"
        elif missing:
            verdict = "MORE_INFO_REQUIRED"
            confidence = 0.55
            summary_en = f"More information required ({len(missing)} field(s) missing)."
            summary_hi = f"सटीक जाँच के लिए {len(missing)} जानकारी अभी आवश्यक है।"
        elif extra_checks:
            verdict = "POTENTIALLY_ELIGIBLE"
            confidence = 0.78
            summary_en = "Potentially eligible — core rules passed; verify additional official conditions on the portal."
            summary_hi = "संभवतः पात्र — मुख्य मानदंड पूरे हैं; अतिरिक्त आधिकारिक शर्तों की पुष्टि पोर्टल पर करें।"
        else:
            verdict = "ELIGIBLE"
            confidence = 0.88
            summary_en = "Eligible based on the confirmed criteria provided."
            summary_hi = "दी गई सत्यापित जानकारी के अनुसार आप पात्र दिखते हैं।"

        used_ai = False
        cache_hit = False
        if use_ai_explanation and self._llm.is_configured():
            # Send ONLY non-PII criterion results to Gemini
            safe_ctx = {
                "scheme": scheme["name_en"],
                "verdict": verdict,
                "checks": [{"c": c.criterion, "s": c.status, "r": c.reason_en} for c in checks],
            }
            exp, meta = self._llm.generate_structured(
                agent_name=self.name,
                operation="explain_eligibility",
                prompt='Summarize the eligibility verdict in 1-2 short clear sentences each for English and Hindi. Never guarantee approval. Output JSON: {"summary_en": "...", "summary_hi": "..."}.',
                response_model=EligibilityExplanation,
                untrusted_context=str(safe_ctx),
                cache_key=f"{scheme['id']}:{verdict}:{','.join(f'{c.criterion}={c.status}' for c in checks)}",
            )
            used_ai = meta.get("used_ai", False)
            cache_hit = meta.get("cache_hit", False)
            if exp:
                summary_en = exp.summary_en
                summary_hi = exp.summary_hi

        return AgentResult(
            agent_name=self.name,
            status="OK" if verdict in ("ELIGIBLE", "NOT_ELIGIBLE") else "NEEDS_REVIEW",
            confidence=confidence,
            used_ai=used_ai,
            cache_hit=cache_hit,
            data={
                "scheme_id": scheme["id"],
                "verdict": verdict,
                "summary_en": summary_en,
                "summary_hi": summary_hi,
                "checks": [c.model_dump() for c in checks],
                "disclaimer_en": DISCLAIMER_EN,
                "disclaimer_hi": DISCLAIMER_HI,
            },
            warnings=[DISCLAIMER_EN],
        )


eligibility_agent = EligibilityAssessmentAgent()
