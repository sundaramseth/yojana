from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

from .. import db
from ..schemas import EligibilityRequest, SchemeOut

router = APIRouter(prefix="/api", tags=["Schemes"])


@router.get("/schemes", response_model=List[SchemeOut])
def get_schemes(
    state: Optional[str] = Query(default=None, pattern="^(UP|MP|ALL)$"),
    category: Optional[str] = None,
    age: Optional[int] = Query(default=None, ge=0, le=120),
    gender: Optional[str] = None,
    income: Optional[int] = Query(default=None, ge=0),
    occupation: Optional[str] = None,
):
    return db.list_schemes(
        state=state,
        category=category,
        age=age,
        gender=gender,
        income=income,
        occupation=occupation,
    )


@router.get("/schemes/{scheme_id}", response_model=SchemeOut)
def get_scheme_detail(scheme_id: str):
    scheme = db.get_scheme(scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली (Scheme not found)")
    return scheme


@router.post("/eligibility", response_model=List[SchemeOut])
def check_scheme_eligibility(payload: EligibilityRequest):
    return db.list_schemes(
        state=payload.state,
        category=payload.category,
        age=payload.age,
        gender=payload.gender,
        income=payload.annual_income_inr,
        occupation=payload.occupation,
    )
