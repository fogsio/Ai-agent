"""User dashboard, preferences, privacy, exports and session controls."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from backend.activity.service import compute_analytics, log_activity, log_auth_event
from backend.api.routes_auth import auth_payload, user_out
from backend.api.schemas import ConsentRequest, ExportRequest, PreferencesUpdate, ProfileUpdate
from backend.core.config import get_settings
from backend.core.crypto import get_crypto
from backend.db import get_db
from backend.deps import AuthContext, get_auth, verify_csrf
from backend.learning.model_service import get_active_model
from backend.learning.service import consent_summary, learning_stats, list_learning_records_for_user, set_learning_consent, strategy_stats
from backend.memory.service import list_memories
from backend.models import (
    ApprovalRequest,
    AuditLog,
    AuthenticationEvent,
    Conversation,
    DataExport,
    LearningRecord,
    Memory,
    Session as AuthSession,
    Task,
    UserActivityEvent,
    utcnow,
)
from backend.privacy.service import (
    create_encrypted_export,
    export_out,
    get_export,
    list_exports,
    request_account_deletion,
)

router = APIRouter(prefix="/api", tags=["user"], dependencies=[Depends(verify_csrf)])


@router.get("/users/dashboard")
def dashboard(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    user = auth.user
    crypto = get_crypto()
    now = utcnow()
    active_model = get_active_model(db)
    convs = db.query(Conversation).filter(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).all()
    recent_conversations = [{
        "id": c.id, "title": crypto.decrypt(c.title_enc), "updated_at": c.updated_at.isoformat() + "Z",
        "feedback": c.feedback, "outcome": c.outcome,
    } for c in convs[:5]]
    pending_approvals = db.query(ApprovalRequest).filter(ApprovalRequest.user_id == user.id, ApprovalRequest.status == "pending").count()
    tasks = db.query(Task).filter(Task.user_id == user.id).order_by(Task.updated_at.desc()).all()
    task_counts: dict[str, int] = {}
    for t in tasks:
        task_counts[t.status] = task_counts.get(t.status, 0) + 1
    recent_results = [{
        "id": t.id, "goal": crypto.decrypt(t.goal_enc)[:200], "status": t.status,
        "updated_at": t.updated_at.isoformat() + "Z", "result": (crypto.decrypt(t.result_enc)[:600] if t.result_enc else None),
    } for t in [t for t in tasks if t.status == "completed"][:3]]
    memories = list_memories(db, user.id, limit=100)
    events = db.query(AuthenticationEvent).filter(AuthenticationEvent.user_id == user.id).order_by(AuthenticationEvent.timestamp.desc()).limit(8).all()
    return {
        "user": user_out(user),
        "active_model": {"version": active_model.version, "param_count": active_model.param_count, "dataset_version": active_model.dataset_version} if active_model else None,
        "stats": {
            "conversations": len(convs), "memories": len(memories), "pending_approvals": pending_approvals,
            "tasks": len(tasks), "tasks_by_status": task_counts,
            "active_sessions": db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > now).count(),
        },
        "recent_conversations": recent_conversations,
        "recent_results": recent_results,
        "memory_preview": memories[:3],
        "learning": consent_summary(db, user.id),
        "experience": {"chat_style": strategy_stats(db, user.id, "chat_style")},
        "recent_activity": [{
            "id": e.id, "event_type": e.event_type, "method": e.method, "success": e.success,
            "timestamp": e.timestamp.isoformat() + "Z", "duration_seconds": e.duration_seconds,
        } for e in events],
        "usage": {"note": "No token, message or hourly quota exists. Usage counts are informational only."},
    }


@router.patch("/users/me/preferences")
def update_preferences(body: PreferencesUpdate, request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    prefs = dict(auth.user.preferences or {})
    changed = {}
    if body.autonomy_level is not None:
        prefs["autonomy_level"] = body.autonomy_level
        changed["autonomy_level"] = body.autonomy_level
    if body.memory_enabled is not None:
        prefs["memory_enabled"] = body.memory_enabled
        changed["memory_enabled"] = body.memory_enabled
    if body.theme is not None:
        prefs["theme"] = body.theme
        changed["theme"] = body.theme
    auth.user.preferences = prefs
    db.add(AuditLog(actor_id=auth.user.id, action="user.preferences_updated", target_type="user", target_id=auth.user.id, details=changed))
    log_activity(db, auth.user.id, "preferences_updated", changed)
    db.commit()
    return {"user": user_out(auth.user)}


@router.patch("/users/me")
def update_profile(body: ProfileUpdate, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    auth.user.name = body.name.strip()
    log_activity(db, auth.user.id, "profile_updated")
    db.commit()
    return {"user": user_out(auth.user)}


@router.get("/privacy/overview")
def privacy_overview(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    now = utcnow()
    sessions = db.query(AuthSession).filter(AuthSession.user_id == auth.user.id).all()
    return {
        "consent": consent_summary(db, auth.user.id),
        "user": user_out(auth.user),
        "exports": [export_out(e) for e in list_exports(db, auth.user.id)],
        "sessions": [{
            "id": s.id, "auth_method": s.auth_method, "created_at": s.created_at.isoformat() + "Z",
            "last_seen_at": s.last_seen_at.isoformat() + "Z", "expires_at": s.expires_at.isoformat() + "Z",
            "revoked_at": s.revoked_at.isoformat() + "Z" if s.revoked_at else None,
            "current": s.id == auth.session.id, "device_category": "unknown", "ip_address": s.ip_address,
            "status": "active" if s.revoked_at is None and s.expires_at > now else ("revoked" if s.revoked_at else "expired"),
        } for s in sorted(sessions, key=lambda x: x.created_at, reverse=True)],
        "privacy_policy_version": "1.0",
        "deletion_requested_at": auth.user.deletion_requested_at.isoformat() + "Z" if auth.user.deletion_requested_at else None,
        "encryption": {"at_rest": "AES-256-GCM authenticated encryption for private content", "in_transit": "HTTPS in production (set TLS at reverse proxy)", "password_hashing": "Argon2id"},
    }


@router.post("/privacy/consent")
def update_consent(body: ConsentRequest, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    set_learning_consent(db, auth.user.id, body.granted)
    log_activity(db, auth.user.id, "learning_consent_updated", {"granted": body.granted})
    db.add(AuditLog(actor_id=auth.user.id, action="privacy.consent_updated", target_type="user", target_id=auth.user.id, details={"granted": body.granted}))
    db.commit()
    return {"consent": consent_summary(db, auth.user.id)}


@router.get("/privacy/contributions")
def my_contributions(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    return {"records": list_learning_records_for_user(db, auth.user.id), "consent": consent_summary(db, auth.user.id)}


@router.delete("/privacy/contributions/{record_id}")
def delete_contribution(record_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    from backend.learning.service import remove_learning_record

    if not remove_learning_record(db, record_id, user_id=auth.user.id):
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Learning contribution not found."})
    log_activity(db, auth.user.id, "learning_contribution_deleted", {"record_id": record_id})
    db.commit()
    return {"ok": True, "message": "Learning contribution deleted and excluded from future datasets."}


@router.post("/privacy/export")
def create_export(body: ExportRequest, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    try:
        row = create_encrypted_export(db, auth.user, body.passphrase)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "export_failed", "message": str(exc)})
    return {
        "export": export_out(row),
        "note": (
            "Encrypted with your passphrase using scrypt + AES-256-GCM. Use scripts/decrypt_export.py to decrypt it."
            if row.encryption_mode == "passphrase" else "Encrypted with the application key (AES-256-GCM). Operator decryption is required."
        ),
    }


@router.get("/privacy/exports")
def exports(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    return {"exports": [export_out(e) for e in list_exports(db, auth.user.id)]}


@router.get("/privacy/exports/{export_id}/download")
def download_export(export_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    row = get_export(db, auth.user.id, export_id)
    if not row:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Export not found or expired."})
    row.downloaded_at = utcnow()
    log_activity(db, auth.user.id, "data_export_downloaded", {"export_id": row.id})
    db.commit()
    return FileResponse(row.path, media_type="application/octet-stream", filename=row.filename)


@router.delete("/privacy/exports/{export_id}")
def delete_export(export_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    from pathlib import Path

    row = db.query(DataExport).filter(DataExport.id == export_id, DataExport.user_id == auth.user.id).first()
    if not row:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Export not found."})
    Path(row.path).unlink(missing_ok=True)
    db.delete(row)
    log_activity(db, auth.user.id, "data_export_deleted", {"export_id": export_id})
    db.commit()
    return {"ok": True}


@router.get("/privacy/sessions")
def sessions(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    now = utcnow()
    rows = db.query(AuthSession).filter(AuthSession.user_id == auth.user.id).order_by(AuthSession.created_at.desc()).all()
    return {"sessions": [{
        "id": s.id, "auth_method": s.auth_method, "created_at": s.created_at.isoformat() + "Z",
        "last_seen_at": s.last_seen_at.isoformat() + "Z", "expires_at": s.expires_at.isoformat() + "Z",
        "revoked_at": s.revoked_at.isoformat() + "Z" if s.revoked_at else None,
        "current": s.id == auth.session.id, "ip_address": s.ip_address,
        "status": "active" if s.revoked_at is None and s.expires_at > now else ("revoked" if s.revoked_at else "expired"),
    } for s in rows]}


@router.post("/privacy/sessions/{session_id}/revoke")
def revoke_session(session_id: str, response: Response, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    target = db.query(AuthSession).filter(AuthSession.id == session_id, AuthSession.user_id == auth.user.id).first()
    if not target:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Session not found."})
    if target.revoked_at is None:
        now = utcnow()
        target.revoked_at = now
        log_auth_event(db, "session_revoked", user_id=auth.user.id, session_ref=target.id, method=target.auth_method,
                       duration_seconds=max(0, int((now - target.created_at).total_seconds())), details={"reason": "user_revoked"})
        log_activity(db, auth.user.id, "session_revoked", {"session_id": target.id})
        db.commit()
    if target.id == auth.session.id:
        from backend.auth.service import clear_session_cookie

        clear_session_cookie(response)
    return {"ok": True}


@router.get("/privacy/activity")
def privacy_activity(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    events = db.query(AuthenticationEvent).filter(AuthenticationEvent.user_id == auth.user.id).order_by(AuthenticationEvent.timestamp.desc()).limit(200).all()
    activity = db.query(UserActivityEvent).filter(UserActivityEvent.user_id == auth.user.id).order_by(UserActivityEvent.timestamp.desc()).limit(200).all()
    return {
        "authentication_events": [{
            "id": e.id, "event_type": e.event_type, "method": e.method, "success": e.success, "timestamp": e.timestamp.isoformat() + "Z",
            "duration_seconds": e.duration_seconds, "device_category": e.device_category, "session_ref": e.session_ref,
        } for e in events],
        "activity_events": [{"id": a.id, "event_type": a.event_type, "timestamp": a.timestamp.isoformat() + "Z", "details": a.details or {}} for a in activity],
    }


@router.post("/privacy/delete-account")
def delete_account_request(response: Response, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    request_account_deletion(db, auth.user)
    from backend.auth.service import clear_session_cookie

    clear_session_cookie(response)
    return {"ok": True, "message": "Deletion requested. Your sessions were revoked. An administrator will process the irreversible purge."}
