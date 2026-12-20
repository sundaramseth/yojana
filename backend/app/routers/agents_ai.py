from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from .. import db
from ..agents import gemini_client
from ..agents.document_agent import document_agent
from ..agents.eligibility_agent import eligibility_agent
from ..agents.form_agent import form_agent
from ..agents.orchestrator import orchestrator
from ..deps import authorize_order_access, bearer_scheme, get_optional_user, require_admin_or_cron_key
from ..security import get_client_ip, hash_ip, rate_limit

router = APIRouter(prefix="/api", tags=["AI Agents & Orchestration"])


class EligibilityAssessBody(BaseModel):
    scheme_id: str = Field(..., min_length=2, max_length=64)
    state_code: Optional[Literal["UP", "MP", "ALL"]] = None
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Optional[Literal["male", "female", "other", "all"]] = None
    occupation: Optional[str] = Field(default=None, max_length=60)
    annual_income_inr: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    use_ai_explanation: bool = False


class FormUnderstandBody(BaseModel):
    scheme_id: str = Field(..., min_length=2, max_length=64)
    fields: List[Dict[str, Any]] = Field(..., max_length=80)
    use_ai_fallback: bool = True


class WorkflowStartBody(BaseModel):
    tracking_code: str = Field(..., min_length=4, max_length=32)
    execution_mode: Literal["GUIDED_MANUAL", "CLOUD_ASSISTED"] = "GUIDED_MANUAL"


class WorkflowRunBody(BaseModel):
    form_fields: Optional[List[Dict[str, Any]]] = None
    requested_mode: Literal["GUIDED_MANUAL", "CLOUD_ASSISTED"] = "GUIDED_MANUAL"
    use_ai: bool = False


class WorkflowApproveBody(BaseModel):
    snapshot_hash: str = Field(..., min_length=16, max_length=128)
    statement_accepted: bool = False


class SubmissionStatusBody(BaseModel):
    portal_reference_no: Optional[str] = Field(default=None, max_length=64)


class SchemeReviewDecisionBody(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    review_note: Optional[str] = Field(default=None, max_length=500)


@router.post(
    "/agents/eligibility/assess",
    dependencies=[Depends(rate_limit(20, 60))],
)
def assess_eligibility(
    payload: EligibilityAssessBody,
    current_user: Optional[Dict] = Depends(get_optional_user),
):
    scheme = db.get_scheme(payload.scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली।")

    profile: Dict[str, Any] = {
        "state_code": payload.state_code,
        "age": payload.age,
        "gender": payload.gender,
        "occupation": payload.occupation,
        "annual_income_inr": payload.annual_income_inr,
    }
    verified_fields: Dict[str, Dict[str, Any]] = {}
    if current_user:
        u = db.get_user_by_id(current_user["user_id"]) or {}
        for k in ("state_code", "age", "gender", "occupation", "annual_income_inr"):
            if profile.get(k) is None and u.get(k) is not None:
                profile[k] = u[k]
        doc_res = document_agent.run(user_id=current_user["user_id"], scheme=scheme)
        verified_fields = doc_res.data.get("verified_fields", {})

    res = eligibility_agent.assess(
        scheme=scheme,
        user_profile=profile,
        verified_fields=verified_fields,
        use_ai_explanation=payload.use_ai_explanation,
    )
    return res.model_dump()


@router.post(
    "/agents/forms/understand",
    dependencies=[Depends(rate_limit(15, 60))],
)
def understand_form(payload: FormUnderstandBody):
    scheme = db.get_scheme(payload.scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली।")
    res = form_agent.analyze(
        scheme_id=scheme["id"],
        form_fields=payload.fields,
        use_ai_fallback=payload.use_ai_fallback,
    )
    return res.model_dump()


@router.post("/agents/workflow/start")
def start_workflow(
    payload: WorkflowStartBody,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    order = authorize_order_access(
        payload.tracking_code,
        credentials=credentials,
        x_order_token=x_order_token,
    )
    return orchestrator.start_or_get(order, execution_mode=payload.execution_mode)


@router.post("/agents/workflow/{tracking_code}/run")
def run_workflow(
    tracking_code: str,
    payload: WorkflowRunBody,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    order = authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)
    user_profile = db.get_user_by_id(order["user_id"]) if order.get("user_id") else {}
    try:
        return orchestrator.run_pipeline(
            order=order,
            user_profile=user_profile or {},
            form_fields=payload.form_fields,
            requested_mode=payload.requested_mode,
            use_ai=payload.use_ai,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/agents/workflow/{tracking_code}")
def get_workflow(
    tracking_code: str,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)
    wf = orchestrator.get_workflow(tracking_code)
    if not wf:
        raise HTTPException(status_code=404, detail="इस आवेदन के लिए अभी कोई AI वर्कफ़्लो शुरू नहीं हुआ है।")
    return wf


@router.post("/agents/workflow/{tracking_code}/approve")
def approve_workflow(
    tracking_code: str,
    payload: WorkflowApproveBody,
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    order = authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)
    try:
        return orchestrator.approve(
            tracking_code=tracking_code,
            user_id=order.get("user_id"),
            snapshot_hash=payload.snapshot_hash,
            statement_accepted=payload.statement_accepted,
            ip_hash=hash_ip(get_client_ip(request)),
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/agents/workflow/{tracking_code}/submission-status")
def record_workflow_submission(
    tracking_code: str,
    payload: SubmissionStatusBody,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)
    try:
        return orchestrator.record_submission_status(
            tracking_code=tracking_code,
            portal_reference_no=payload.portal_reference_no,
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ================= ADMIN: SCHEME REVIEWS & AI USAGE =================
@router.get("/admin/scheme-reviews")
def admin_list_scheme_reviews(
    status: Optional[str] = Query(default=None),
    _admin: Dict = Depends(require_admin_or_cron_key),
):
    with db._ConnCtx() as conn:
        if status and status != "ALL":
            rows = db._query_all(
                conn,
                "SELECT * FROM scheme_reviews WHERE status = ? ORDER BY created_at DESC LIMIT 100",
                (status,),
            )
        else:
            rows = db._query_all(conn, "SELECT * FROM scheme_reviews ORDER BY created_at DESC LIMIT 100")
    return [
        {
            "id": str(r["id"]),
            "scheme_slug": r["scheme_slug"],
            "official_url": r["official_url"],
            "payload": db._parse_json(r.get("payload_json"), {}),
            "source_note": r.get("source_note"),
            "status": r["status"],
            "reviewed_by": r.get("reviewed_by"),
            "review_note": r.get("review_note"),
            "created_at": str(r["created_at"]),
            "reviewed_at": str(r["reviewed_at"]) if r.get("reviewed_at") else None,
        }
        for r in rows
    ]


@router.post("/admin/scheme-reviews/{review_id}/decision")
def admin_decide_scheme_review(
    review_id: str,
    payload: SchemeReviewDecisionBody,
    admin: Dict = Depends(require_admin_or_cron_key),
):
    now = db._now_iso()
    with db._ConnCtx() as conn:
        row = db._query_one(conn, "SELECT * FROM scheme_reviews WHERE id = ?", (review_id,))
        if not row:
            raise HTTPException(status_code=404, detail="Scheme review record not found.")
        if row["status"] != "PENDING_REVIEW":
            raise HTTPException(status_code=409, detail="This scheme review has already been processed.")

        new_status = "APPROVED" if payload.decision == "APPROVE" else "REJECTED"
        db._execute(
            conn,
            "UPDATE scheme_reviews SET status = ?, reviewed_by = ?, review_note = ?, reviewed_at = ? WHERE id = ?",
            (new_status, admin.get("agent_id"), payload.review_note, now, review_id),
        )
        conn.commit()

    published = False
    if payload.decision == "APPROVE":
        cand = db._parse_json(row.get("payload_json"), {})
        if cand and cand.get("id"):
            cand["publication_status"] = "VERIFIED"
            db.upsert_schemes([cand])
            published = True
    return {"ok": True, "review_id": review_id, "status": new_status, "published": published}


@router.get("/admin/ai-usage")
def admin_ai_usage(_admin: Dict = Depends(require_admin_or_cron_key)):
    return gemini_client.get_usage_summary()
