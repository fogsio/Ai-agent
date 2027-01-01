"""Persistent job queue, retry handling and job handlers."""
from __future__ import annotations

import time
import traceback
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from backend.activity.service import log_auth_event
from backend.core.config import get_settings
from backend.core.controls import get_control
from backend.models import (
    ApprovalRequest,
    AuthenticationEvent,
    DataExport,
    Dataset,
    Job,
    LearningRecord,
    Session as AuthSession,
    User,
    VerificationToken,
    utcnow,
)
from backend.tasks.service import task_out  # noqa: F401  (keeps task module initialized for handlers)


def enqueue_job(db: Session, job_type: str, payload: dict | None = None, *, created_by: str | None = None,
                max_attempts: int = 3, timeout_seconds: int | None = None, run_after=None, commit: bool = True) -> Job:
    job = Job(
        type=job_type, payload=payload or {}, status="queued", created_by=created_by,
        max_attempts=max_attempts, timeout_seconds=timeout_seconds or get_settings().worker_timeout_seconds,
        run_after=run_after,
    )
    db.add(job)
    if commit:
        db.commit()
    else:
        db.flush()
    return job


def job_out(job: Job) -> dict:
    return {
        "id": job.id, "type": job.type, "status": job.status, "progress": job.progress,
        "attempts": job.attempts, "max_attempts": job.max_attempts, "error": job.error,
        "result": job.result or {}, "created_by": job.created_by,
        "created_at": job.created_at.isoformat() + "Z",
        "started_at": job.started_at.isoformat() + "Z" if job.started_at else None,
        "finished_at": job.finished_at.isoformat() + "Z" if job.finished_at else None,
        "run_after": job.run_after.isoformat() + "Z" if job.run_after else None,
        "cancel_requested": job.cancel_requested,
    }


def recover_stale_jobs(db: Session) -> int:
    """Re-queue jobs abandoned by a crashed worker once their timeout has elapsed."""
    now = utcnow()
    count = 0
    for job in db.query(Job).filter(Job.status == "running").all():
        timeout = job.timeout_seconds or 900
        started = job.started_at or job.created_at
        if started and (now - started).total_seconds() > timeout:
            if job.attempts < job.max_attempts:
                job.status = "queued"
                job.error = "Worker stopped before completion; job automatically re-queued."
                job.run_after = now
                job.started_at = None
            else:
                job.status = "failed"
                job.finished_at = now
                job.error = (job.error or "") + " Worker stopped and retry limit was reached."
            count += 1
    if count:
        db.commit()
    return count


def _job_analyze_learning(db: Session, job: Job) -> dict:
    records = db.query(LearningRecord).all()
    by_category: dict[str, int] = {}
    by_review: dict[str, int] = {}
    low_confidence = []
    for r in records:
        by_category[r.category] = by_category.get(r.category, 0) + 1
        by_review[r.review_status] = by_review.get(r.review_status, 0) + 1
        if r.confidence < 0.5 and r.review_status == "pending":
            low_confidence.append(r.id)
    patterns = {
        "most_common_category": max(by_category, key=by_category.get) if by_category else None,
        "categories": by_category,
        "review_states": by_review,
        "low_confidence_pending": len(low_confidence),
        "recommendation": "Review low-confidence and corrective records before building the next dataset." if low_confidence else "No urgent review queue.",
    }
    return {"record_count": len(records), "patterns": patterns}


def _job_prepare_dataset(db: Session, job: Job) -> dict:
    from backend.learning.service import dataset_out, prepare_dataset

    payload = job.payload or {}
    dataset = prepare_dataset(db, name=payload.get("name", "central-learning"), created_by=job.created_by, include_seed=bool(payload.get("include_seed", True)))
    db.commit()
    return {"dataset": dataset_out(dataset)}


def _job_train_candidate(db: Session, job: Job) -> dict:
    from backend.learning.model_service import train_candidate

    return train_candidate(db, job)


def _job_consolidate_memory(db: Session, job: Job) -> dict:
    from backend.memory.service import consolidate_user_memories

    payload = job.payload or {}
    if payload.get("user_id"):
        users = [db.get(User, payload["user_id"])]
    else:
        users = db.query(User).all()
    results = {}
    for user in users:
        if user:
            results[user.id] = consolidate_user_memories(db, user.id)
    db.commit()
    return {"users": len(results), "results": results}


def _job_retention_cleanup(db: Session, job: Job) -> dict:
    from backend.approvals.service import expire_stale_approvals

    now = utcnow()
    settings = get_settings()
    expired_approvals = expire_stale_approvals(db)
    deleted_exports = 0
    for export in db.query(DataExport).filter(DataExport.expires_at < now).all():
        try:
            Path(export.path).unlink(missing_ok=True)
        except OSError:
            pass
        db.delete(export)
        deleted_exports += 1
    expired_sessions = 0
    for session in db.query(AuthSession).filter(AuthSession.revoked_at.is_(None), AuthSession.expires_at < now).all():
        session.revoked_at = now
        log_auth_event(
            db, "session_expired", user_id=session.user_id, session_ref=session.id, method=session.auth_method,
            duration_seconds=max(0, int((now - session.created_at).total_seconds())),
        )
        expired_sessions += 1
    old_tokens = db.query(VerificationToken).filter(VerificationToken.created_at < now - timedelta(days=7)).delete(synchronize_session=False)
    auth_retention_days = max(1, settings.auth_event_retention_days)
    old_auth_events = db.query(AuthenticationEvent).filter(
        AuthenticationEvent.timestamp < now - timedelta(days=auth_retention_days)
    ).delete(synchronize_session=False)
    db.commit()
    return {
        "expired_approvals": expired_approvals, "deleted_exports": deleted_exports,
        "expired_sessions": expired_sessions, "deleted_verification_tokens": old_tokens,
        "deleted_auth_events": old_auth_events,
        "retention": {
            "exports_hours": settings.export_ttl_hours,
            "verification_tokens_days": 7,
            "auth_events_days": auth_retention_days,
        },
    }


def _job_evaluate_model(db: Session, job: Job) -> dict:
    from backend.learning.model_service import evaluate_model_version
    from backend.models import ModelVersion

    payload = job.payload or {}
    model = db.get(ModelVersion, payload.get("model_id"))
    if not model:
        raise ValueError("Model not found")
    dataset = db.query(Dataset).filter(Dataset.version == payload.get("dataset_version")).first() if payload.get("dataset_version") else None
    if not dataset:
        dataset = db.query(Dataset).filter(Dataset.version == model.dataset_version).first() or db.query(Dataset).filter(Dataset.status == "ready").order_by(Dataset.created_at.desc()).first()
    if not dataset:
        raise ValueError("Dataset not found")
    result = evaluate_model_version(db, model, dataset)
    db.commit()
    return {"evaluation_id": result.id, "model_id": model.id, "metrics": result.metrics}


def _job_generate_proposals(db: Session, job: Job) -> dict:
    from backend.learning.model_service import generate_improvement_proposals

    admin_id = (job.payload or {}).get("admin_id") or job.created_by
    proposals = generate_improvement_proposals(db, admin_id)
    return {"created": [{"id": p.id, "title": p.title} for p in proposals]}


HANDLERS = {
    "analyze_learning": _job_analyze_learning,
    "prepare_dataset": _job_prepare_dataset,
    "train_candidate": _job_train_candidate,
    "consolidate_memory": _job_consolidate_memory,
    "retention_cleanup": _job_retention_cleanup,
    "evaluate_model": _job_evaluate_model,
    "generate_improvement_proposals": _job_generate_proposals,
}


def _record_failure(db: Session, job: Job, error: str) -> None:
    attempts = job.attempts or 0
    if attempts < (job.max_attempts or 1):
        job.status = "queued"
        job.error = error[:4000]
        job.run_after = utcnow() + timedelta(seconds=30)
        job.started_at = None
    else:
        job.status = "failed"
        job.error = error[:4000]
        job.finished_at = utcnow()


def process_next_job(db: Session) -> Job | None:
    """Run one eligible job. Returns the job, or None when no job can run."""
    if get_control(db, "emergency_stop"):
        return None
    now = utcnow()
    candidates = (
        db.query(Job)
        .filter(Job.status == "queued")
        .filter((Job.run_after.is_(None)) | (Job.run_after <= now))
        .order_by(Job.created_at.asc())
        .all()
    )
    job = None
    for candidate in candidates:
        if candidate.type == "train_candidate" and get_control(db, "training_paused"):
            continue
        job = candidate
        break
    if job is None:
        return None
    if job.cancel_requested:
        job.status = "cancelled"
        job.finished_at = now
        db.commit()
        return job
    job.status = "running"
    job.attempts = (job.attempts or 0) + 1
    job.started_at = now
    job.error = None
    db.commit()
    handler = HANDLERS.get(job.type)
    try:
        if handler is None:
            raise ValueError(f"Unknown job type: {job.type}")
        result = handler(db, job)
        db.refresh(job)
        if job.status not in {"completed", "failed", "cancelled"}:
            job.result = result or {}
            job.progress = 1.0
            job.status = "completed"
            job.finished_at = utcnow()
            db.commit()
    except Exception as exc:
        db.rollback()
        job = db.get(Job, job.id)
        if job is None:
            return None
        if job.type == "train_candidate" and "cancel" in str(exc).lower():
            job.status = "cancelled"
            job.finished_at = utcnow()
            job.error = "Cancelled by administrator."
        else:
            _record_failure(db, job, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=4)}")
        db.commit()
    return job


def worker_loop(stop_event=None, poll_seconds: float | None = None, once: bool = False) -> dict:
    from backend.db import SessionLocal, init_db

    init_db()
    db = SessionLocal()
    poll = poll_seconds if poll_seconds is not None else get_settings().worker_poll_seconds
    processed = 0
    try:
        recovered = recover_stale_jobs(db)
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            job = process_next_job(db)
            if job is not None:
                processed += 1
                if once:
                    break
                continue
            if once:
                break
            time.sleep(poll)
    finally:
        db.close()
    return {"processed": processed}
