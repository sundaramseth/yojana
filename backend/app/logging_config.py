import contextvars
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

# Patterns redacted from structured log messages & fields
_SENSITIVE_KEY_SUBSTRINGS = (
    "authorization",
    "token",
    "secret",
    "password",
    "pin",
    "otp",
    "api_key",
    "apikey",
    "aadhaar",
    "pan",
    "utr",
    "signature",
    "cookie",
    "x-admin-key",
    "x-order-token",
    "x-razorpay-signature",
)

_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_PHONE_RE = re.compile(r"\b(?:\+91[\s-]?)?[6-9]\d{9}\b")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
_KEY_QS_RE = re.compile(r"(key|token|signature)=[^&\s]+", re.IGNORECASE)


def redact_text(value: str) -> str:
    if not value:
        return value
    s = _JWT_RE.sub("[REDACTED_JWT]", value)
    s = _KEY_QS_RE.sub(r"\1=[REDACTED]", s)
    s = _AADHAAR_RE.sub("[REDACTED_AADHAAR]", s)
    s = _PAN_RE.sub("[REDACTED_PAN]", s)
    s = _PHONE_RE.sub(lambda m: f"******{m.group(0)[-4:]}", s)
    return s


def redact_data(obj: Any) -> Any:
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(sub in kl for sub in _SENSITIVE_KEY_SUBSTRINGS):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_data(v)
        return cleaned
    if isinstance(obj, list):
        return [redact_data(i) for i in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


class StructuredJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_var.get("-"),
            "msg": redact_text(record.getMessage()),
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(redact_data(extra_fields))
        if record.exc_info:
            payload["exc"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO") -> None:
    root = logging.getLogger("yojana")
    if root.handlers:
        root.setLevel(getattr(logging, level, logging.INFO))
        return
    handler = logging.StreamHandler()
    handler.setFormatter(StructuredJsonFormatter())
    root.addHandler(handler)
    root.setLevel(getattr(logging, level, logging.INFO))
    root.propagate = False


def get_logger(name: str = "yojana") -> logging.Logger:
    return logging.getLogger(name if name.startswith("yojana") else f"yojana.{name}")
