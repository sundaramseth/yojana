"""Agent 6 — Form Filling Agent.

Builds a safe, validated fill plan combining mapped form fields (Agent 4) with
ONLY confirmed user data (Agent 1 + profile). Physically refuses to touch:
- OTP / CAPTCHA / password / PIN / auth fields (`BLOCKED_USER_ONLY`)
- Final submit / lock / confirm buttons
"""

from typing import Any, Dict, List

from . import AgentResult

_FORBIDDEN_SUBMIT_TOKENS = ("submit", "final", "lock", "confirm_pay", "pay_now", "delete")


class FormFillingAgent:
    name = "form_filling_agent"

    def build_fill_plan(
        self,
        *,
        mapped_fields: List[Dict[str, Any]],
        user_profile: Dict[str, Any],
        verified_fields: Dict[str, Dict[str, Any]],
    ) -> AgentResult:
        # Build canonical value map preferring confirmed Vault OCR fields over profile
        values: Dict[str, tuple[str, str, bool]] = {}  # key -> (display_value, source, is_sensitive)

        profile_map = {
            "full_name": user_profile.get("citizen_name") or user_profile.get("name"),
            "mobile": user_profile.get("citizen_phone") or user_profile.get("phone"),
            "state": (
                "Uttar Pradesh"
                if user_profile.get("state_code") == "UP"
                else "Madhya Pradesh"
                if user_profile.get("state_code") == "MP"
                else user_profile.get("state_code")
            ),
            "district": user_profile.get("district"),
            "age": str(user_profile["age"]) if user_profile.get("age") is not None else None,
            "gender": user_profile.get("gender") if user_profile.get("gender") not in (None, "all") else None,
            "occupation": user_profile.get("occupation") if user_profile.get("occupation") not in (None, "all") else None,
            "annual_income_inr": (
                str(user_profile["annual_income_inr"]) if user_profile.get("annual_income_inr") is not None else None
            ),
        }
        for k, v in profile_map.items():
            if v is not None and str(v).strip():
                values[k] = (str(v).strip(), "profile", False)

        for k, vf in (verified_fields or {}).items():
            val = vf.get("display_value")
            if val is not None and str(val).strip():
                values[k] = (
                    str(val).strip(),
                    f"verified_doc:{vf.get('source_category', 'vault')}",
                    bool(vf.get("is_sensitive", False)),
                )

        plan_items: List[Dict[str, Any]] = []
        user_action_items: List[Dict[str, Any]] = []
        missing_value_fields: List[str] = []
        warnings: List[str] = []

        for mf in mapped_fields:
            fid = str(mf.get("field_id", ""))
            action = mf.get("action")
            label = str(mf.get("label") or fid)

            # Hard guardrail: never fill blocked/security fields or submit buttons
            if action == "BLOCKED_USER_ONLY" or any(tok in fid.lower() for tok in _FORBIDDEN_SUBMIT_TOKENS):
                user_action_items.append({
                    "field_id": fid,
                    "label": label,
                    "reason": "USER_ONLY_SECURITY_OR_SUBMIT",
                    "note": "Citizen must complete this field/action directly.",
                })
                continue

            canon = mf.get("canonical_key")
            if not canon or action == "UNMAPPED":
                if mf.get("required"):
                    missing_value_fields.append(label)
                continue

            val_tuple = values.get(canon)
            if not val_tuple:
                missing_value_fields.append(f"{label} ({canon})")
                continue

            display_val, source, is_sens = val_tuple
            requires_confirm = is_sens or action == "USER_CONFIRM" or float(mf.get("confidence", 0)) < 0.80
            plan_items.append({
                "field_id": fid,
                "label": label,
                "canonical_key": canon,
                "value": display_val,
                "source": source,
                "is_sensitive": is_sens,
                "requires_user_confirm": requires_confirm,
                "auto_fill_permitted": not is_sens and not requires_confirm,
                "confidence": float(mf.get("confidence", 0.0)),
            })

        if missing_value_fields:
            warnings.append(f"Missing confirmed values for {len(missing_value_fields)} field(s).")
        if user_action_items:
            warnings.append(f"{len(user_action_items)} field(s)/button(s) reserved exclusively for user action.")

        return AgentResult(
            agent_name=self.name,
            status="NEEDS_REVIEW" if missing_value_fields or any(i["requires_user_confirm"] for i in plan_items) else "OK",
            confidence=round(len(plan_items) / max(1, len(plan_items) + len(missing_value_fields)), 2),
            used_ai=False,
            data={
                "planned_fills": plan_items,
                "user_only_actions": user_action_items,
                "missing_value_fields": missing_value_fields,
                "final_submit_blocked": True,
            },
            warnings=warnings,
        )


form_filler_agent = FormFillingAgent()
