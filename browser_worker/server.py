"""Internal FastAPI HTTP server for the Yojana Sahayak Cloud Browser Worker.

Security notes:
- Bind to localhost / private Docker network ONLY; never expose publicly.
- Every operational endpoint requires `X-Worker-Secret` matching `BROWSER_WORKER_SECRET`.
- Browser remote debugging ports are NEVER opened or exposed.
"""

import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import config
from .manager import WorkerError, browser_manager
from .security import constant_time_equals

logger = logging.getLogger("yojana.browser_worker")


def require_worker_secret(x_worker_secret: Optional[str] = Header(default=None)) -> None:
    if not x_worker_secret or not constant_time_equals(x_worker_secret, config.WORKER_SECRET):
        raise HTTPException(status_code=403, detail="Unauthorized worker access.")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    warnings = config.validate_worker_config()
    for w in warnings:
        logger.warning(w)
    browser_manager.start()
    yield
    browser_manager.shutdown()


app = FastAPI(
    title="Yojana Sahayak Browser Worker (Internal)",
    version="1.0.0",
    docs_url=None if config.is_production() else "/docs",
    redoc_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def worker_structured_logging(request: Request, call_next):
    req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())[:12]
    start = time.perf_counter()
    response = await call_next(request)
    dur_ms = round((time.perf_counter() - start) * 1000, 1)
    response.headers["X-Request-Id"] = req_id
    # Never log request bodies, cookies, OTPs, CAPTCHA text, or screenshots
    logger.info(
        json.dumps({
            "service": "browser-worker",
            "request_id": req_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": dur_ms,
        })
    )
    return response


@app.exception_handler(WorkerError)
async def _handle_worker_error(_request, exc: WorkerError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
    )


class StartSessionRequest(BaseModel):
    owner_ref: str = Field(..., min_length=2, max_length=64)
    initial_url: Optional[str] = Field(default=None, max_length=2048)
    ttl_seconds: Optional[int] = Field(default=None, ge=5, le=1800)
    session_id: Optional[str] = Field(default=None, max_length=64)


class NavigateRequest(BaseModel):
    url: str = Field(..., min_length=4, max_length=2048)


class SafeFillItem(BaseModel):
    field_id: str = ""
    selector: str = ""
    value: str = Field(..., max_length=500)


class FillSafeRequest(BaseModel):
    fields: List[SafeFillItem] = Field(default_factory=list, max_length=50)


class UserInputRequest(BaseModel):
    selector: str = Field(..., min_length=1, max_length=200)
    value: str = Field(..., max_length=500)
    input_kind: Literal["OTP", "CAPTCHA", "MANUAL_CORRECTION"] = "MANUAL_CORRECTION"


class ClickRequest(BaseModel):
    selector: str = Field(..., min_length=1, max_length=200)
    explicit_user_approval: bool = False


class TypedAutofillItem(BaseModel):
    field_id: str = ""
    selector: str = ""
    control_type: Optional[str] = None
    value: object


class TypedAutofillRequest(BaseModel):
    fields: List[TypedAutofillItem] = Field(default_factory=list, max_length=60)


class UploadFileRequest(BaseModel):
    selector: str = Field(..., min_length=1, max_length=200)
    filename: str = Field(..., min_length=1, max_length=120)
    content_base64: str = Field(..., min_length=4, max_length=8_000_000)


class StepRequest(BaseModel):
    direction: Literal["next", "prev"] = "next"
    selector: Optional[str] = Field(default=None, max_length=200)


@app.get("/health", dependencies=[Depends(require_worker_secret)])
def worker_health() -> Dict:
    return browser_manager.health()


@app.post("/sessions", dependencies=[Depends(require_worker_secret)])
def start_session(payload: StartSessionRequest) -> Dict:
    return browser_manager.create_session(
        owner_ref=payload.owner_ref,
        initial_url=payload.initial_url,
        ttl_seconds=payload.ttl_seconds,
        session_id=payload.session_id,
    )


@app.get("/sessions/{session_id}", dependencies=[Depends(require_worker_secret)])
def session_status(session_id: str) -> Dict:
    return browser_manager.get_status(session_id)


@app.post("/sessions/{session_id}/navigate", dependencies=[Depends(require_worker_secret)])
def session_navigate(session_id: str, payload: NavigateRequest) -> Dict:
    return browser_manager.navigate(session_id, payload.url)


@app.get("/sessions/{session_id}/inspect", dependencies=[Depends(require_worker_secret)])
def session_inspect(session_id: str) -> Dict:
    return browser_manager.inspect(session_id)


@app.get("/sessions/{session_id}/screenshot", dependencies=[Depends(require_worker_secret)])
def session_screenshot(session_id: str) -> Response:
    png = browser_manager.screenshot(session_id)
    return Response(
        content=png,
        media_type="image/png",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "X-Content-Type-Options": "nosniff"},
    )


@app.post("/sessions/{session_id}/fill-safe", dependencies=[Depends(require_worker_secret)])
def session_fill_safe(session_id: str, payload: FillSafeRequest) -> Dict:
    return browser_manager.fill_safe_fields(session_id, [f.model_dump() for f in payload.fields])


@app.post("/sessions/{session_id}/autofill", dependencies=[Depends(require_worker_secret)])
def session_autofill(session_id: str, payload: TypedAutofillRequest) -> Dict:
    return browser_manager.autofill_typed_fields(session_id, [f.model_dump() for f in payload.fields])


@app.post("/sessions/{session_id}/upload-file", dependencies=[Depends(require_worker_secret)])
def session_upload_file(session_id: str, payload: UploadFileRequest) -> Dict:
    return browser_manager.upload_file(
        session_id,
        selector=payload.selector,
        filename=payload.filename,
        content_base64=payload.content_base64,
    )


@app.post("/sessions/{session_id}/step", dependencies=[Depends(require_worker_secret)])
def session_step(session_id: str, payload: StepRequest) -> Dict:
    return browser_manager.navigate_step(
        session_id,
        direction=payload.direction,
        selector=payload.selector,
    )


@app.post("/sessions/{session_id}/user-input", dependencies=[Depends(require_worker_secret)])
def session_user_input(session_id: str, payload: UserInputRequest) -> Dict:
    return browser_manager.submit_user_input(
        session_id,
        selector=payload.selector,
        value=payload.value,
        input_kind=payload.input_kind,
    )


@app.post("/sessions/{session_id}/click", dependencies=[Depends(require_worker_secret)])
def session_click(session_id: str, payload: ClickRequest) -> Dict:
    return browser_manager.click_element(
        session_id,
        selector=payload.selector,
        explicit_user_approval=payload.explicit_user_approval,
    )


@app.delete("/sessions/{session_id}", dependencies=[Depends(require_worker_secret)])
def session_close(session_id: str) -> Dict:
    return browser_manager.close_session(session_id)
