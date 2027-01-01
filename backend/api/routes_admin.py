"""Protected administrator dashboard API. Every access to learning content is audited."""
from __future__ import annotations

import json
import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from backend.activity.service import compute_analytics, log_activity, log_auth_event
from backend.api.routes_auth import user_out
from backend.api.schemas import (
    ApprovalDecision,
    CloudAIConfigUpdate,
    DatasetPrepare,
    EvaluateRequest,
    GenerateRequest,
    ModelAction,
    ReviewDecision,
    RoleUpdate,
    SystemControlUpdate,
    ToolPreferenceUpdate,
    TrainRequest,
    UserStatusUpdate,
)
from backend.approvals.service import approval_out, decide_approval, expire_stale_approvals
from backend.cognition import cloud_ai as cloud_ai_service
from backend.core.config import get_settings
from backend.core.controls import all_controls, get_control, set_control
from backend.core.crypto import get_crypto
from backend.db import get_db
from backend.deps import AuthContext, require_admin, verify_csrf
from backend.learning.model_service import (
    evaluate_model_version,
    generate_improvement_proposals,
    get_active_model,
    model_out,
    promote_model,
    queue_candidate_training,
    rollback_model,
)
from backend.learning.service import (
    consent_summary,
    dataset_out,
    dataset_texts,
    learning_stats,
    prepare_dataset,
    record_out,
    remove_learning_record,
    review_learning_record,
)
from backend.models import (
    ApprovalRequest,
    AuditLog,
    AuthenticationEvent,
    Conversation,
    Dataset,
    DatasetExample,
    EvaluationResult,
    Experiment,
    Feedback,
    ImprovementProposal,
    Job,
    LearningRecord,
    Memory,
    Message,
    ModelCheckpoint,
    ModelVersion,
    Session as AuthSession,
    Task,
    ToolRegistry,
    TrainingRun,
    User,
    utcnow,
)
from backend.privacy.service import purge_user
from backend.workers.service import enqueue_job, job_out

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(verify_csrf), Depends(require_admin)])

CONTROL_VALIDATORS = {
    "training_paused": (bool, None), "task_execution_paused": (bool, None), "learning_enabled": (bool, None),
    "emergency_stop": (bool, None), "max_concurrent_inference": (int, (1, 16)), "queue_limit": (int, (1, 10000)),
    "worker_timeout_seconds": (int, (30, 86400)),
}
ALLOWED_JOB_TYPES = {"analyze_learning", "prepare_dataset", "consolidate_memory", "retention_cleanup", "generate_improvement_proposals"}


def _audit(db: Session, actor: AuthContext, action: str, target_type: str, target_id: str | None = None, details: dict | None = None, request: Request | None = None):
    ip = None
    if request is not None:
        forwarded = request.headers.get("x-forwarded-for", "")
        ip = (forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown"))[:64]
    db.add(AuditLog(actor_id=actor.user.id, action=action, target_type=target_type, target_id=target_id, details=details or {}, ip_address=ip))


def _resources() -> dict:
    try:
        import psutil

        proc = psutil.Process(os.getpid())
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage(str(get_settings().data_dir))
        resources = {
            "cpu_percent": psutil.cpu_percent(interval=None),
            "cpu_count": psutil.cpu_count(),
            "ram_percent": mem.percent, "ram_total_mb": round(mem.total / 1048576, 1), "ram_used_mb": round(mem.used / 1048576, 1),
            "process_ram_mb": round(proc.memory_info().rss / 1048576, 1),
            "disk_percent": disk.percent, "disk_total_gb": round(disk.total / 1073741824, 2), "disk_used_gb": round(disk.used / 1073741824, 2),
            "load_average": list(os.getloadavg()) if hasattr(os, "getloadavg") else [],
        }
    except Exception:
        resources = {"cpu_percent": None, "cpu_count": os.cpu_count(), "ram_percent": None, "disk_percent": None}
    try:
        import torch

        resources["gpu_available"] = torch.cuda.is_available()
        if torch.cuda.is_available():
            resources["gpu_name"] = torch.cuda.get_device_name(0)
            resources["gpu_memory_allocated_mb"] = round(torch.cuda.memory_allocated(0) / 1048576, 1)
    except Exception:
        resources["gpu_available"] = False
    return resources


@router.get("/overview")
def overview(auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    settings = get_settings()
    now = utcnow()
    models = db.query(ModelVersion).order_by(ModelVersion.created_at.desc()).all()
    active = get_active_model(db)
    jobs = db.query(Job).order_by(Job.created_at.desc()).limit(10).all()
    return {
        "system": {
            "app_version": settings.app_version, "environment": settings.env, "python": platform.python_version(),
            "platform": platform.platform(), "uptime_seconds": round(time.time() - PROCESS_START),
            "database": "postgresql" if settings.database_url.startswith("postgres") else "sqlite",
            "resources": _resources(), "controls": all_controls(db), "health": "ok",
            "unlimited_usage": {"token_quota": None, "message_quota": None, "hourly_quota": None, "note": "No artificial usage quotas are implemented."},
        },
        "analytics": compute_analytics(db),
        "counts": {
            "registered_users": db.query(User).count(), "active_sessions": db.query(AuthSession).filter(AuthSession.revoked_at.is_(None), AuthSession.expires_at > now).count(),
            "conversations": db.query(Conversation).count(), "messages": db.query(Message).count(),
            "memories": db.query(Memory).count(), "feedback": db.query(Feedback).count(),
            "learning_records": db.query(LearningRecord).count(),
            "learning_pending": db.query(LearningRecord).filter(LearningRecord.review_status == "pending").count(),
            "learning_approved": db.query(LearningRecord).filter(LearningRecord.review_status == "approved").count(),
            "datasets": db.query(Dataset).filter(Dataset.status == "ready").count(),
            "models": len(models), "candidate_models": len([m for m in models if m.deployment_status == "candidate"]),
            "pending_approvals": db.query(ApprovalRequest).filter(ApprovalRequest.status == "pending").count(),
            "pending_deletions": db.query(User).filter(User.status == "pending_deletion").count(),
        },
        "active_model": model_out(active) if active else None,
        "training": {
            "paused": bool(get_control(db, "training_paused")), "jobs_queued": db.query(Job).filter(Job.status == "queued").count(),
            "jobs_running": db.query(Job).filter(Job.status == "running").count(), "recent_jobs": [job_out(j) for j in jobs],
            "recent_runs": [_run_out(r) for r in db.query(TrainingRun).order_by(TrainingRun.created_at.desc()).limit(8).all()],
        },
    }


PROCESS_START = time.time()


def _run_out(run: TrainingRun) -> dict:
    return {
        "id": run.id, "model_version_id": run.model_version_id, "job_id": run.job_id, "status": run.status,
        "config": run.config or {}, "metrics": run.metrics or {}, "error": run.error,
        "started_at": run.started_at.isoformat() + "Z" if run.started_at else None,
        "finished_at": run.finished_at.isoformat() + "Z" if run.finished_at else None,
        "created_at": run.created_at.isoformat() + "Z",
    }


# ---------------- Users ----------------
def _admin_user_out(db: Session, user: User) -> dict:
    data = user_out(user)
    data["conversation_count"] = db.query(Conversation).filter(Conversation.user_id == user.id).count()
    data["consent"] = consent_summary(db, user.id)
    data["active_sessions"] = db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > utcnow()).count()
    data["last_activity_at"] = db.query(func.max(AuthenticationEvent.timestamp)).filter(AuthenticationEvent.user_id == user.id).scalar().isoformat() + "Z" if db.query(func.max(AuthenticationEvent.timestamp)).filter(AuthenticationEvent.user_id == user.id).scalar() else None
    return data


@router.get("/users")
def list_users(q: str | None = None, status: str | None = None, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    query = db.query(User)
    if q:
        pattern = f"%{q.strip().lower()}%"
        query = query.filter(or_(func.lower(User.email).like(pattern), func.lower(User.name).like(pattern)))
    if status:
        query = query.filter(User.status == status)
    users = query.order_by(User.created_at.desc()).limit(500).all()
    return {"users": [_admin_user_out(db, u) for u in users]}


@router.get("/users/{user_id}")
def user_detail(user_id: str, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "User not found."})
    events = db.query(AuthenticationEvent).filter(AuthenticationEvent.user_id == user.id).order_by(AuthenticationEvent.timestamp.desc()).limit(30).all()
    sessions = db.query(AuthSession).filter(AuthSession.user_id == user.id).order_by(AuthSession.created_at.desc()).limit(30).all()
    return {
        "user": _admin_user_out(db, user),
        "authentication_events": [{"id": e.id, "event_type": e.event_type, "method": e.method, "success": e.success, "timestamp": e.timestamp.isoformat() + "Z", "duration_seconds": e.duration_seconds} for e in events],
        "sessions": [{"id": s.id, "auth_method": s.auth_method, "created_at": s.created_at.isoformat() + "Z", "expires_at": s.expires_at.isoformat() + "Z", "revoked_at": s.revoked_at.isoformat() + "Z" if s.revoked_at else None} for s in sessions],
        "notice": "Private conversation and memory contents are not exposed here. Access to private content is restricted and audited.",
    }


@router.patch("/users/{user_id}/role")
def set_role(user_id: str, body: RoleUpdate, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "User not found."})
    if user.id == auth.user.id:
        raise HTTPException(status_code=400, detail={"code": "self_role_change", "message": "You cannot change your own administrator role."})
    if user.role == "admin" and body.role != "admin" and db.query(User).filter(User.role == "admin", User.status == "active").count() <= 1:
        raise HTTPException(status_code=400, detail={"code": "last_admin", "message": "At least one active administrator is required."})
    old = user.role
    user.role = body.role
    _audit(db, auth, "admin.user_role_changed", "user", user.id, {"from": old, "to": body.role}, request)
    log_activity(db, user.id, "role_changed", {"by": "admin"})
    db.commit()
    return {"user": _admin_user_out(db, user)}


@router.post("/users/{user_id}/status")
def set_user_status(user_id: str, body: UserStatusUpdate, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "User not found."})
    if user.id == auth.user.id:
        raise HTTPException(status_code=400, detail={"code": "self_suspend", "message": "You cannot suspend or restore your own account."})
    now = utcnow()
    if body.action == "suspend":
        if user.status == "pending_deletion":
            raise HTTPException(status_code=409, detail={"code": "pending_deletion", "message": "Process or cancel the deletion request first."})
        user.status = "suspended"
        for s in db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None)).all():
            s.revoked_at = now
            log_auth_event(db, "session_revoked", user_id=user.id, session_ref=s.id, method=s.auth_method, details={"reason": "account_suspended"})
    else:
        if user.status != "suspended":
            raise HTTPException(status_code=409, detail={"code": "not_suspended", "message": "Account is not suspended."})
        user.status = "active"
    _audit(db, auth, f"admin.user_{body.action}", "user", user.id, {"reason": body.reason}, request)
    db.commit()
    return {"user": _admin_user_out(db, user)}


@router.post("/users/{user_id}/purge")
def purge_user_endpoint(user_id: str, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "User not found."})
    if user.id == auth.user.id:
        raise HTTPException(status_code=400, detail={"code": "self_purge", "message": "Use another administrator and a non-self account."})
    if user.status != "pending_deletion":
        raise HTTPException(status_code=409, detail={"code": "not_requested", "message": "This user has not requested account deletion."})
    result = purge_user(db, user_id, actor_id=auth.user.id)
    return result


# ---------------- Activity ----------------
def _parse_dt(value: str | None, end: bool = False) -> datetime | None:
    if not value:
        return None
    try:
        if len(value) == 10:
            dt = datetime.fromisoformat(value)
            if end:
                dt = dt.replace(hour=23, minute=59, second=59)
        else:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo:
                dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        raise HTTPException(status_code=400, detail={"code": "bad_date", "message": f"Invalid date filter: {value}"})


@router.get("/activity")
def activity(date_from: str | None = None, date_to: str | None = None, event_type: str | None = None, user_id: str | None = None,
             method: str | None = None, success: bool | None = None, limit: int = 200,
             auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    q = db.query(AuthenticationEvent)
    start, end = _parse_dt(date_from), _parse_dt(date_to, end=True)
    if start:
        q = q.filter(AuthenticationEvent.timestamp >= start)
    if end:
        q = q.filter(AuthenticationEvent.timestamp <= end)
    if event_type:
        q = q.filter(AuthenticationEvent.event_type == event_type)
    if user_id:
        q = q.filter(AuthenticationEvent.user_id == user_id)
    if method:
        q = q.filter(AuthenticationEvent.method == method)
    if success is not None:
        q = q.filter(AuthenticationEvent.success == success)
    rows = q.order_by(AuthenticationEvent.timestamp.desc()).limit(min(limit, 1000)).all()
    user_ids = {e.user_id for e in rows if e.user_id}
    users = {u.id: u.email for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    return {
        "events": [{
            "id": e.id, "user_id": e.user_id, "user_email": users.get(e.user_id), "session_ref": e.session_ref,
            "event_type": e.event_type, "timestamp": e.timestamp.isoformat() + "Z", "method": e.method,
            "success": e.success, "duration_seconds": e.duration_seconds, "device_category": e.device_category,
            "app_version": e.app_version, "details": e.details or {},
        } for e in rows],
        "total_returned": len(rows), "analytics": compute_analytics(db),
    }


# ---------------- Learning ----------------
@router.get("/learning")
def learning_dashboard(review_status: str | None = None, limit: int = 200, request: Request = None,
                       auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    stats = learning_stats(db)
    q = db.query(LearningRecord)
    if review_status:
        q = q.filter(LearningRecord.review_status == review_status)
    records = q.order_by(LearningRecord.created_at.desc()).limit(min(limit, 500)).all()
    if records:
        _audit(db, auth, "admin.learning_content_viewed", "learning_records", None, {"count": len(records), "review_status": review_status}, request)
        db.commit()
    jobs = db.query(Job).order_by(Job.created_at.desc()).limit(30).all()
    return {
        "stats": stats,
        "records": [record_out(db, r, include_private=True) for r in records],
        "jobs": [job_out(j) for j in jobs],
        "candidates": [model_out(m) for m in db.query(ModelVersion).filter(ModelVersion.deployment_status == "candidate").order_by(ModelVersion.created_at.desc()).all()],
        "access_notice": "Learning content access by administrators is logged in the audit trail.",
    }


@router.post("/learning/{record_id}/review")
def review_record(record_id: str, body: ReviewDecision, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        record = review_learning_record(db, record_id, body.decision, auth.user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "review_failed", "message": str(exc)})
    if not record:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Learning record not found."})
    _audit(db, auth, "admin.learning_record_reviewed", "learning_record", record.id, {"decision": body.decision}, request)
    db.commit()
    return {"record": record_out(db, record, include_private=True)}


@router.delete("/learning/{record_id}")
def delete_record(record_id: str, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    if not remove_learning_record(db, record_id):
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Learning record not found."})
    _audit(db, auth, "admin.learning_record_deleted", "learning_record", record_id, {}, request)
    db.commit()
    return {"ok": True}


@router.get("/datasets")
def list_datasets(auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"datasets": [dataset_out(d) for d in db.query(Dataset).order_by(Dataset.created_at.desc()).all()]}


@router.post("/datasets/prepare", status_code=202)
def queue_dataset(body: DatasetPrepare, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    job = enqueue_job(db, "prepare_dataset", body.model_dump(), created_by=auth.user.id, max_attempts=2)
    _audit(db, auth, "admin.dataset_prepare_queued", "job", job.id, body.model_dump(), request)
    db.commit()
    return {"job": job_out(job)}


@router.get("/datasets/{dataset_id}/examples")
def dataset_examples(dataset_id: str, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    dataset = db.get(Dataset, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Dataset not found."})
    rows = db.query(DatasetExample).filter(DatasetExample.dataset_id == dataset.id).limit(100).all()
    crypto = get_crypto()
    _audit(db, auth, "admin.dataset_content_viewed", "dataset", dataset.id, {"count": len(rows)}, request)
    db.commit()
    return {
        "dataset": dataset_out(dataset),
        "examples": [{
            "id": e.id, "split": e.split, "provenance": e.provenance, "source_group": e.source_group,
            "learning_record_id": e.learning_record_id, "active": e.active,
            "input": crypto.decrypt(e.input_enc), "output": crypto.decrypt(e.output_enc),
        } for e in rows],
    }


@router.get("/datasets/{dataset_id}/export")
def export_dataset(dataset_id: str, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    dataset = db.get(Dataset, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Dataset not found."})
    rows = db.query(DatasetExample).filter(DatasetExample.dataset_id == dataset.id, DatasetExample.active.is_(True)).all()
    crypto = get_crypto()
    lines = [json.dumps({
        "input": crypto.decrypt(e.input_enc), "output": crypto.decrypt(e.output_enc), "split": e.split,
        "provenance": e.provenance, "source_group": e.source_group,
    }, ensure_ascii=False) for e in rows]
    _audit(db, auth, "admin.dataset_exported", "dataset", dataset.id, {"examples": len(rows)}, request)
    db.commit()
    return Response("\n".join(lines) + "\n", media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{dataset.version}.jsonl"'})


@router.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: str, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    dataset = db.get(Dataset, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Dataset not found."})
    if dataset.status == "deleted":
        return {"ok": True}
    dataset.status = "deleted"
    db.query(DatasetExample).filter(DatasetExample.dataset_id == dataset.id).update({DatasetExample.active: False}, synchronize_session=False)
    _audit(db, auth, "admin.dataset_deleted", "dataset", dataset.id, {"version": dataset.version}, request)
    db.commit()
    return {"ok": True}


# ---------------- Jobs ----------------
@router.get("/jobs")
def list_jobs(status: str | None = None, job_type: str | None = None, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    q = db.query(Job)
    if status:
        q = q.filter(Job.status == status)
    if job_type:
        q = q.filter(Job.type == job_type)
    rows = q.order_by(Job.created_at.desc()).limit(200).all()
    return {"jobs": [job_out(j) for j in rows]}


@router.post("/jobs", status_code=202)
def create_job(body: dict, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    job_type = body.get("type")
    if job_type not in ALLOWED_JOB_TYPES:
        raise HTTPException(status_code=400, detail={"code": "invalid_job_type", "message": f"Allowed job types: {sorted(ALLOWED_JOB_TYPES)}"})
    payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}
    job = enqueue_job(db, job_type, payload, created_by=auth.user.id, max_attempts=2)
    _audit(db, auth, "admin.job_queued", "job", job.id, {"type": job_type}, request)
    db.commit()
    return {"job": job_out(job)}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Job not found."})
    if job.status in {"completed", "failed", "cancelled"}:
        raise HTTPException(status_code=409, detail={"code": "job_finished", "message": f"Job is already {job.status}."})
    job.cancel_requested = True
    if job.status == "queued":
        job.status = "cancelled"
        job.finished_at = utcnow()
        job.error = "Cancelled before start."
        if job.type == "train_candidate":
            run = db.get(TrainingRun, (job.payload or {}).get("training_run_id"))
            if run and run.status == "queued":
                run.status = "cancelled"
                run.finished_at = utcnow()
                run.error = "Cancelled before start."
    _audit(db, auth, "admin.job_cancel_requested", "job", job.id, {}, request)
    db.commit()
    return {"job": job_out(job)}


# ---------------- Models & experiments ----------------
@router.get("/models")
def list_models(auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    models = db.query(ModelVersion).order_by(ModelVersion.created_at.desc()).all()
    return {"models": [model_out(m) for m in models], "active": model_out(get_active_model(db)) if get_active_model(db) else None}


@router.post("/models/train", status_code=202)
def train(body: TrainRequest, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    if len(str(body.config)) > 5000:
        raise HTTPException(status_code=400, detail={"code": "config_too_large", "message": "Training config is too large."})
    try:
        job, run = queue_candidate_training(db, created_by=auth.user.id, config=body.config, dataset_version=body.dataset_version, include_seed=body.include_seed)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "train_failed", "message": str(exc)})
    _audit(db, auth, "admin.training_queued", "job", job.id, {"version": job.payload.get("version"), "config": body.config, "dataset_version": body.dataset_version}, request)
    db.commit()
    return {"job": job_out(job), "run": _run_out(run)}


@router.get("/models/{model_id}")
def model_detail(model_id: str, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    model = db.get(ModelVersion, model_id)
    if not model:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Model not found."})
    return {
        "model": model_out(model),
        "checkpoints": [{"id": c.id, "path": c.path, "step": c.step, "val_loss": c.val_loss, "created_at": c.created_at.isoformat() + "Z"} for c in db.query(ModelCheckpoint).filter_by(model_version_id=model.id).order_by(ModelCheckpoint.step.desc()).all()],
        "training_runs": [_run_out(r) for r in db.query(TrainingRun).filter_by(model_version_id=model.id).order_by(TrainingRun.created_at.desc()).all()],
        "evaluations": [{"id": e.id, "dataset_version": e.dataset_version, "metrics": e.metrics, "created_at": e.created_at.isoformat() + "Z"} for e in db.query(EvaluationResult).filter_by(model_version_id=model.id).order_by(EvaluationResult.created_at.desc()).all()],
    }


@router.post("/models/{model_id}/evaluate", status_code=202)
def queue_evaluate(model_id: str, body: EvaluateRequest, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    model = db.get(ModelVersion, model_id)
    if not model:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Model not found."})
    job = enqueue_job(db, "evaluate_model", {"model_id": model.id, "dataset_version": body.dataset_version or model.dataset_version}, created_by=auth.user.id, max_attempts=2)
    _audit(db, auth, "admin.model_evaluation_queued", "model_version", model.id, {"job_id": job.id}, request)
    db.commit()
    return {"job": job_out(job)}


@router.post("/models/{model_id}/generate")
def generate(model_id: str, body: GenerateRequest, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    model = db.get(ModelVersion, model_id)
    if not model:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Model not found."})
    from intelligence.inference.engine import active_engine

    engine = active_engine(model.checkpoint_location)
    if engine is None:
        raise HTTPException(status_code=409, detail={"code": "no_checkpoint", "message": "Model checkpoint is unavailable."})
    result = engine.generate(body.prompt, max_new_tokens=body.max_new_tokens, temperature=body.temperature, top_k=body.top_k)
    _audit(db, auth, "admin.model_generate", "model_version", model.id, {"prompt_chars": len(body.prompt), "max_new_tokens": body.max_new_tokens}, request)
    db.commit()
    return {"version": model.version, "parameter_count": engine.parameter_count, **result}


@router.post("/models/{model_id}/promote")
def promote(model_id: str, body: ModelAction, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    model = db.get(ModelVersion, model_id)
    if not model:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Model not found."})
    approved = db.query(ApprovalRequest).filter(ApprovalRequest.target_type == "model_promotion", ApprovalRequest.target_id == model.id, ApprovalRequest.status == "approved").first()
    if not approved:
        raise HTTPException(status_code=409, detail={"code": "approval_required", "message": "Explicit approval is required before promotion. Approve the model promotion request in the Approval Center."})
    if model.active:
        return {"model": model_out(model), "note": "Already active."}
    try:
        promoted = promote_model(db, model.id, auth.user.id, note=body.note)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": "promotion_failed", "message": str(exc)})
    return {"model": model_out(promoted)}


@router.post("/models/{model_id}/rollback")
def rollback(model_id: str, body: ModelAction, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(ModelVersion, model_id)
    if not target:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Model not found."})
    try:
        restored = rollback_model(db, target, auth.user.id, note=body.note)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": "rollback_failed", "message": str(exc)})
    return {"model": model_out(restored)}


@router.get("/approvals")
def admin_approvals(status: str | None = None, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    expire_stale_approvals(db)
    db.commit()
    q = db.query(ApprovalRequest)
    if status:
        q = q.filter(ApprovalRequest.status == status)
    rows = q.order_by(ApprovalRequest.created_at.desc()).limit(300).all()
    return {"approvals": [approval_out(db, a) for a in rows]}


@router.get("/proposals")
def proposals(auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(ImprovementProposal).order_by(ImprovementProposal.created_at.desc()).all()
    return {"proposals": [_proposal_out(p) for p in rows]}


def _proposal_out(p: ImprovementProposal) -> dict:
    return {
        "id": p.id, "title": p.title, "weakness": p.weakness, "evidence": p.evidence or {},
        "proposed_change": p.proposed_change, "evaluation_criteria": p.evaluation_criteria or {},
        "status": p.status, "experiment_id": p.experiment_id, "created_at": p.created_at.isoformat() + "Z",
    }


@router.post("/proposals/generate")
def generate_proposals(request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    created = generate_improvement_proposals(db, auth.user.id)
    _audit(db, auth, "admin.proposals_generated", "improvement_proposal", None, {"created": [p.id for p in created]}, request)
    db.commit()
    return {"created": [_proposal_out(p) for p in created]}


@router.post("/proposals/{proposal_id}/request-approval")
def request_proposal_approval(proposal_id: str, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    proposal = db.get(ImprovementProposal, proposal_id)
    if not proposal:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Proposal not found."})
    existing = db.query(ApprovalRequest).filter_by(target_type="improvement", target_id=proposal.id, status="pending").first()
    if existing:
        return {"approval_id": existing.id, "existing": True}
    if proposal.status not in {"proposed", "testing"}:
        raise HTTPException(status_code=409, detail={"code": "invalid_state", "message": f"Proposal is {proposal.status}."})
    from datetime import timedelta

    approval = ApprovalRequest(
        user_id=auth.user.id, target_type="improvement", target_id=proposal.id, action=f"Approve improvement proposal: {proposal.title}",
        reason=proposal.proposed_change, permissions=["improvement.approve"],
        expected_side_effects="Marks the proposal approved for isolated sandbox work only. Production code, permissions and model weights are not changed automatically.",
        risk="medium", expires_at=utcnow() + timedelta(days=7),
    )
    db.add(approval)
    db.flush()
    proposal.status = "awaiting_approval"
    _audit(db, auth, "admin.proposal_approval_requested", "improvement_proposal", proposal.id, {"approval_id": approval.id}, request)
    db.commit()
    return {"approval_id": approval.id, "existing": False}


@router.get("/experiments")
def experiments(auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(Experiment).order_by(Experiment.created_at.desc()).all()
    return {"experiments": [{
        "id": e.id, "name": e.name, "proposal_id": e.proposal_id, "baseline_model_id": e.baseline_model_id,
        "candidate_model_id": e.candidate_model_id, "candidate_version": e.candidate_version,
        "metrics": e.metrics or {}, "report": e.report, "status": e.status, "sandbox_path": e.sandbox_path,
        "created_at": e.created_at.isoformat() + "Z",
    } for e in rows]}


# ---------------- System controls & audit ----------------
@router.get("/system")
def system(auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"controls": all_controls(db), "resources": _resources(), "limits_note": "These are infrastructure resource controls, not commercial usage quotas."}


@router.get("/cloud-ai")
def get_cloud_ai(auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"config": cloud_ai_service.public_config(db)}


@router.put("/cloud-ai")
def update_cloud_ai(body: CloudAIConfigUpdate, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    before = cloud_ai_service.public_config(db)
    try:
        cloud_ai_service.update_config(
            db, enabled=body.enabled, provider=body.provider, model=body.model, base_url=body.base_url,
            web_search=body.web_search, api_key=body.api_key, clear_api_key=body.clear_api_key,
            updated_by=auth.user.id,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail={"code": "invalid_cloud_ai_config", "message": str(exc)})
    after = cloud_ai_service.public_config(db)
    _audit(db, auth, "admin.cloud_ai_updated", "system_control", "cloud_ai", {
        "provider": after["provider"], "model": after["model"], "enabled": after["enabled"],
        "web_search": after["web_search"], "api_key_changed": bool(body.api_key) or body.clear_api_key,
        "before": {k: before[k] for k in ("provider", "model", "enabled", "web_search", "api_key_configured")},
    }, request)
    db.commit()
    return {"config": after}


@router.post("/cloud-ai/test")
def test_cloud_ai(request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    result = cloud_ai_service.test_connection(db)
    _audit(db, auth, "admin.cloud_ai_tested", "system_control", "cloud_ai", {
        "ok": result.get("ok"), "provider": result.get("provider"), "model": result.get("model"),
        "error": (result.get("error") or "")[:200],
    }, request)
    db.commit()
    return result


@router.patch("/system/controls")
def update_controls(body: SystemControlUpdate, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    if body.key not in CONTROL_VALIDATORS:
        raise HTTPException(status_code=400, detail={"code": "unknown_control", "message": "Unknown system control."})
    expected, limits = CONTROL_VALIDATORS[body.key]
    value = body.value
    if expected is bool:
        if not isinstance(value, bool):
            raise HTTPException(status_code=400, detail={"code": "invalid_value", "message": f"{body.key} must be true or false."})
    else:
        if isinstance(value, bool) or not isinstance(value, int):
            raise HTTPException(status_code=400, detail={"code": "invalid_value", "message": f"{body.key} must be an integer."})
        if limits and not (limits[0] <= value <= limits[1]):
            raise HTTPException(status_code=400, detail={"code": "invalid_value", "message": f"{body.key} must be between {limits[0]} and {limits[1]}."})
    old = get_control(db, body.key)
    set_control(db, body.key, value, auth.user.id)
    _audit(db, auth, "admin.system_control_updated", "system_control", body.key, {"from": old, "to": value}, request)
    db.commit()
    return {"controls": all_controls(db)}


@router.patch("/tools/{tool_name}")
def admin_toggle_tool(tool_name: str, body: ToolPreferenceUpdate, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    tool = db.query(ToolRegistry).filter_by(name=tool_name).first()
    if not tool:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Tool not found."})
    tool.enabled = body.enabled
    _audit(db, auth, "admin.tool_toggled", "tool", tool.name, {"enabled": body.enabled}, request)
    db.commit()
    return {"ok": True, "tool": tool_name, "enabled": body.enabled}


@router.get("/audit-logs")
def audit_logs(limit: int = 200, action: str | None = None, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    q = db.query(AuditLog)
    if action:
        q = q.filter(AuditLog.action == action)
    rows = q.order_by(AuditLog.created_at.desc()).limit(min(limit, 1000)).all()
    return {"logs": [{
        "id": a.id, "actor_id": a.actor_id, "action": a.action, "target_type": a.target_type, "target_id": a.target_id,
        "details": a.details or {}, "ip_address": a.ip_address, "created_at": a.created_at.isoformat() + "Z",
    } for a in rows]}
