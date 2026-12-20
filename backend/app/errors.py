from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .logging_config import get_logger, request_id_var

logger = get_logger("errors")


class AppError(Exception):
    def __init__(
        self,
        message: str,
        status_code: int = 400,
        code: str = "BAD_REQUEST",
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


def error_payload(
    message: str,
    code: str,
    status_code: int,
    details: Optional[Any] = None,
) -> Dict[str, Any]:
    """Return backward-compatible `detail` plus structured `error` envelope."""
    return {
        "ok": False,
        "detail": message,
        "error": {
            "code": code,
            "message": message,
            "status_code": status_code,
            "request_id": request_id_var.get("-"),
            **({"details": details} if details else {}),
        },
    }


def _code_from_status(status_code: int) -> str:
    return {
        400: "BAD_REQUEST",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
        423: "ACCOUNT_LOCKED",
        429: "RATE_LIMITED",
        502: "UPSTREAM_ERROR",
        503: "SERVICE_UNAVAILABLE",
    }.get(status_code, "INTERNAL_ERROR" if status_code >= 500 else "HTTP_ERROR")


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.message, exc.code, exc.status_code, exc.details),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_request: Request, exc: HTTPException):
        msg = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(msg, _code_from_status(exc.status_code), exc.status_code),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        msg = f"{loc}: {first.get('msg', 'Invalid input')}" if loc else first.get("msg", "Invalid input")
        return JSONResponse(
            status_code=422,
            content=error_payload(
                msg,
                "VALIDATION_ERROR",
                422,
                [{"field": ".".join(str(p) for p in e.get("loc", [])), "msg": e.get("msg")} for e in exc.errors()],
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception):
        logger.exception(
            "Unhandled server exception",
            extra={"extra_fields": {"path": request.url.path, "method": request.method, "error_type": type(exc).__name__}},
        )
        return JSONResponse(
            status_code=500,
            content=error_payload(
                "आंतरिक सर्वर त्रुटि हुई। कृपया थोड़ी देर बाद पुनः प्रयास करें।",
                "INTERNAL_ERROR",
                500,
            ),
        )
