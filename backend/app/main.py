import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from . import config, db
from .errors import register_exception_handlers
from .logging_config import get_logger, request_id_var, setup_logging
from .routers import admin_ops, agents, agents_ai, ai, applications, browser_sessions, files, form_automation, health, payments, schemes, support, users, vault

setup_logging(config.LOG_LEVEL)
logger = get_logger("app")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    warnings = config.validate_runtime_config()
    for w in warnings:
        logger.warning(w)
    db.init_db()
    logger.info(
        "Yojana Sahayak API started",
        extra={
            "extra_fields": {
                "version": config.APP_VERSION,
                "environment": config.ENVIRONMENT,
                "db_mode": "postgresql" if db.is_postgres() else "sqlite",
            }
        },
    )
    yield
    db.close_pool()
    logger.info("Yojana Sahayak API shutdown complete")


app = FastAPI(
    title=config.APP_NAME,
    version=config.APP_VERSION,
    description="Stabilized API for Yojana Sahayak (Website-Only AI Platform Ready)",
    docs_url="/docs" if config.ENABLE_DOCS else None,
    redoc_url="/redoc" if config.ENABLE_DOCS else None,
    lifespan=lifespan,
)

allow_wildcard = "*" in config.ALLOWED_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=not allow_wildcard,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Order-Token", "X-Admin-Key", "X-Request-Id"],
)


@app.middleware("http")
async def request_context_and_security_headers(request: Request, call_next):
    req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())[:12]
    token = request_id_var.set(req_id)
    start = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        duration_ms = round((time.perf_counter() - start) * 1000, 1)
        request_id_var.reset(token)

    from .observability import metrics_store

    response.headers["X-Request-Id"] = req_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if config.is_production():
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

    metrics_store.record_request(response.status_code, duration_ms)

    if not request.url.path.startswith("/health"):
        logger.info(
            "http_request",
            extra={
                "extra_fields": {
                    "request_id": req_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                }
            },
        )
    return response


register_exception_handlers(app)

app.include_router(health.router)
app.include_router(schemes.router)
app.include_router(users.router)
app.include_router(vault.router)
app.include_router(applications.router)
app.include_router(payments.router)
app.include_router(ai.router)
app.include_router(agents_ai.router)
app.include_router(browser_sessions.router)
app.include_router(form_automation.router)
app.include_router(support.router)
app.include_router(admin_ops.router)
app.include_router(files.router)
app.include_router(agents.router)
