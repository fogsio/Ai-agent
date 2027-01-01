"""Health check and server metrics helpers."""
from __future__ import annotations

import time

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.cognition import cloud_ai as cloud_ai_service
from backend.core.config import get_settings
from backend.learning.model_service import get_active_model
from backend.models import Job, utcnow

START_TIME = time.time()


def health_snapshot(db: Session) -> dict:
    settings = get_settings()
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - failure path
        db_status = f"error: {exc}"
    active = get_active_model(db)
    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "app": settings.app_name, "version": settings.app_version, "environment": settings.env,
        "time": utcnow().isoformat() + "Z", "uptime_seconds": round(time.time() - START_TIME, 2),
        "database": db_status, "active_model": active.version if active else None,
        "cloud_ai": cloud_ai_service.public_summary(db),
        "queued_jobs": db.query(Job).filter(Job.status == "queued").count(),
        "unlimited_usage": True,
    }
