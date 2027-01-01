"""FastAPI application entry point."""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.activity.service import log_activity  # noqa: F401
from backend.api.routes_admin import router as admin_router
from backend.api.routes_auth import router as auth_router
from backend.api.routes_conversations import router as conversations_router
from backend.api.routes_memory import router as memory_router
from backend.api.routes_tasks import router as tasks_router
from backend.api.routes_tools_skills import router as tools_skills_router
from backend.api.routes_user import router as user_router
from backend.auth.service import AuthError
from backend.cognition import cloud_ai as cloud_ai_service
from backend.core.config import get_settings
from backend.core.crypto import get_crypto
from backend.db import SessionLocal, init_db
from backend.monitoring.health import health_snapshot
from backend.models import KnowledgeRecord, User
from backend.skills.service import seed_skills
from backend.tools.service import seed_tools

logger = logging.getLogger("self_evolving_ai")

SEED_KNOWLEDGE = [
    "This platform has no artificial token, message, or hourly usage quotas. Administrators control infrastructure limits only.",
    "Private conversation and memory content is encrypted at rest with AES-256-GCM authenticated encryption.",
    "Users control learning consent. A conversation contributes to shared learning only after opt-in, and a record must pass administrator review before it enters a dataset.",
    "The local neural model is a small decoder-only transformer trained from scratch on approved data. General chat can optionally use a Cloud AI provider configured by an administrator, with native web search when the provider supports it.",
    "A candidate model is never promoted automatically. Promotion requires explicit administrator approval, and the previous model stays available for rollback.",
    "The assistant handles arithmetic, number summaries, private memory, approved knowledge search, workspace files, reports and task scheduling with deterministic tools.",
    "Personal memory is private to each user. Shared knowledge never exposes one user's private conversations or memories to another user.",
]


def seed_knowledge(db) -> None:
    crypto = get_crypto()
    if db.query(KnowledgeRecord).filter(KnowledgeRecord.source == "platform_seed").first():
        return
    for text in SEED_KNOWLEDGE:
        db.add(KnowledgeRecord(
            user_id=None, scope="global", content_enc=crypto.encrypt(text), category="verified_fact",
            verification_status="verified", confidence=0.95, source="platform_seed",
        ))
    db.commit()


def bootstrap_database() -> None:
    init_db()
    db = SessionLocal()
    try:
        seed_tools(db)
        seed_skills(db)
        seed_knowledge(db)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap_database()
    stop_event = None
    worker_thread = None
    if get_settings().enable_worker_in_app:
        from backend.workers.service import worker_loop

        stop_event = threading.Event()

        def _run():
            worker_loop(stop_event=stop_event)

        worker_thread = threading.Thread(target=_run, name="embedded-worker", daemon=True)
        worker_thread.start()
    yield
    if stop_event is not None:
        stop_event.set()
    if worker_thread is not None:
        worker_thread.join(timeout=10)


settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Independent, multi-user, self-evolving AI platform with an original trainable neural engine.",
    lifespan=lifespan,
    docs_url="/api/docs" if settings.docs_enabled else None,
    redoc_url="/api/redoc" if settings.docs_enabled else None,
    openapi_url="/api/openapi.json" if settings.docs_enabled else None,
)

allowed_origins = {settings.frontend_url, "http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000"}
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(allowed_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if settings.cookie_secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(AuthError)
async def auth_error_handler(_request: Request, exc: AuthError):
    return JSONResponse(status_code=exc.status_code, content={"detail": {"code": exc.code, "message": exc.message}})


@app.exception_handler(ValueError)
async def value_error_handler(_request: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": {"code": "bad_request", "message": str(exc)}})


@app.exception_handler(PermissionError)
async def permission_error_handler(_request: Request, exc: PermissionError):
    return JSONResponse(status_code=403, content={"detail": {"code": "permission_denied", "message": str(exc)}})


@app.get("/api/health", tags=["health"])
def health():
    db = SessionLocal()
    try:
        return health_snapshot(db)
    finally:
        db.close()


@app.get("/api/meta/policy", tags=["public"])
def policy():
    db = SessionLocal()
    try:
        cloud = cloud_ai_service.public_summary(db)
    finally:
        db.close()
    return {
        "application": settings.app_name, "version": settings.app_version,
        "unlimited_usage": {"token_quotas": False, "message_quotas": False, "hourly_quotas": False, "paid_credits_required": False, "subscription_required": False, "note": "Infrastructure resource limits and model context windows are technical limits, not commercial quotas."},
        "privacy": {"learning_requires_opt_in": True, "private_memory_isolated": True, "encryption_at_rest": "AES-256-GCM", "password_hashing": "Argon2id"},
        "intelligence": {
            "origin": "original local implementation in this repository",
            "local_engine": {"architecture": "tiny_transformer (decoder-only, from random initialization)", "pretrained_weights": False},
            "cloud_ai": cloud,
            "external_ai_services": cloud["enabled"],
            "pretrained_weights": False,
            "architecture": "hybrid: local tiny_transformer + optional Cloud AI provider",
            "privacy_note": "When Cloud AI is enabled by an administrator, the conversation text sent for that answer goes to the configured provider." if cloud["enabled"] else "No external AI service is active. Chat is answered by the local engine.",
        },
        "google_sign_in_configured": settings.google_enabled,
    }


app.include_router(auth_router)
app.include_router(user_router)
app.include_router(conversations_router)
app.include_router(memory_router)
app.include_router(tasks_router)
app.include_router(tools_skills_router)
app.include_router(admin_router)
