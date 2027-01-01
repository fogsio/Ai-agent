"""Plaintext export assembly, authenticated encryption, and full account purge."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from backend.activity.service import log_activity, log_auth_event
from backend.core.config import get_settings
from backend.core.crypto import encrypt_export, get_crypto
from backend.learning.service import consent_summary, record_out
from backend.memory.service import _memory_out
from backend.models import (
    ApprovalRequest,
    AuditLog,
    AuthenticationEvent,
    Conversation,
    DataExport,
    Dataset,
    DatasetExample,
    Feedback,
    LearningConsent,
    LearningRecord,
    Memory,
    Message,
    PermissionGrant,
    Session as AuthSession,
    Task,
    ToolCall,
    User,
    UserActivityEvent,
    UserToolPreference,
    utcnow,
)


def _iso(dt):
    return dt.isoformat() + "Z" if dt else None


def export_out(row: DataExport) -> dict:
    return {
        "id": row.id, "filename": row.filename, "encryption_mode": row.encryption_mode,
        "created_at": _iso(row.created_at), "expires_at": _iso(row.expires_at),
        "downloaded_at": _iso(row.downloaded_at),
        "download_url": f"/api/privacy/exports/{row.id}/download",
    }


def build_user_export(db: Session, user: User) -> dict:
    crypto = get_crypto()
    now = utcnow()
    conversations = []
    for conv in db.query(Conversation).filter(Conversation.user_id == user.id).order_by(Conversation.created_at.asc()).all():
        messages = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.created_at.asc()).all()
        conversations.append({
            "id": conv.id, "title": crypto.decrypt(conv.title_enc), "created_at": _iso(conv.created_at),
            "updated_at": _iso(conv.updated_at), "model_version": conv.model_version, "feedback": conv.feedback,
            "outcome": conv.outcome, "learning_consent": conv.learning_consent,
            "messages": [{
                "id": m.id, "role": m.role, "content": crypto.decrypt(m.content_enc), "created_at": _iso(m.created_at),
                "model_version": m.model_version, "details": m.details or {},
            } for m in messages],
        })
    memories = [_memory_out(m) for m in db.query(Memory).filter(Memory.user_id == user.id).order_by(Memory.created_at.asc()).all()]
    feedback_rows = db.query(Feedback).filter(Feedback.user_id == user.id).order_by(Feedback.created_at.asc()).all()
    learning_rows = db.query(LearningRecord).filter(LearningRecord.user_id == user.id).order_by(LearningRecord.created_at.asc()).all()
    sessions = db.query(AuthSession).filter(AuthSession.user_id == user.id).order_by(AuthSession.created_at.desc()).all()
    events = db.query(AuthenticationEvent).filter(AuthenticationEvent.user_id == user.id).order_by(AuthenticationEvent.timestamp.desc()).all()
    activity = db.query(UserActivityEvent).filter(UserActivityEvent.user_id == user.id).order_by(UserActivityEvent.timestamp.desc()).all()
    tasks = db.query(Task).filter(Task.user_id == user.id).all()
    approvals = db.query(ApprovalRequest).filter(ApprovalRequest.user_id == user.id).all()
    return {
        "format": "self-evolving-ai-export-v1",
        "exported_at": _iso(now),
        "account": {
            "id": user.id, "email": user.email, "name": user.name, "role": user.role, "status": user.status,
            "email_verified": user.email_verified, "created_at": _iso(user.created_at), "preferences": user.preferences or {},
        },
        "conversations": conversations,
        "memories": memories,
        "feedback": [{
            "id": f.id, "conversation_id": f.conversation_id, "message_id": f.message_id, "score": f.score,
            "comment": f.comment, "correction": crypto.decrypt(f.correction_enc) if f.correction_enc else None,
            "created_at": _iso(f.created_at),
        } for f in feedback_rows],
        "learning_consent": consent_summary(db, user.id),
        "learning_contributions": [record_out(db, r, include_private=True) for r in learning_rows],
        "sessions": [{
            "id": s.id, "auth_method": s.auth_method, "created_at": _iso(s.created_at), "last_seen_at": _iso(s.last_seen_at),
            "expires_at": _iso(s.expires_at), "revoked_at": _iso(s.revoked_at),
        } for s in sessions],
        "authentication_activity": [{
            "id": e.id, "event_type": e.event_type, "method": e.method, "success": e.success,
            "timestamp": _iso(e.timestamp), "duration_seconds": e.duration_seconds, "device_category": e.device_category,
        } for e in events],
        "account_activity": [{"event_type": a.event_type, "timestamp": _iso(a.timestamp), "details": a.details or {}} for a in activity],
        "tasks": [{"id": t.id, "status": t.status, "progress": t.progress, "plan": t.plan or {}, "created_at": _iso(t.created_at)} for t in tasks],
        "approval_requests": [{"id": a.id, "action": a.action, "status": a.status, "risk": a.risk, "created_at": _iso(a.created_at)} for a in approvals],
        "notes": [
            "Authentication secrets, password hashes, session cookies and OAuth tokens are never included.",
            "Learning contributions contain only sanitized records. Copying raw conversations into a training set is never automatic.",
            "Removing information already learned by neural weights may require retraining or validated unlearning.",
        ],
    }


def create_encrypted_export(db: Session, user: User, passphrase: str | None) -> DataExport:
    import json
    import secrets

    settings = get_settings()
    if passphrase is not None and passphrase and len(passphrase) < 8:
        raise ValueError("Export passphrase must have at least 8 characters")
    plaintext = json.dumps(build_user_export(db, user), indent=2, ensure_ascii=False).encode("utf-8")
    encrypted, mode = encrypt_export(plaintext, passphrase or None)
    filename = f"export-{utcnow().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}.enc.json"
    path = settings.export_dir / filename
    path.write_bytes(encrypted)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    row = DataExport(
        user_id=user.id, filename=filename, path=str(path), encryption_mode=mode,
        expires_at=utcnow() + timedelta(hours=settings.export_ttl_hours),
    )
    db.add(row)
    db.flush()
    log_activity(db, user.id, "data_export_created", {"export_id": row.id, "encryption_mode": mode})
    db.add(AuditLog(actor_id=user.id, action="privacy.export_created", target_type="data_export", target_id=row.id, details={"encryption_mode": mode}))
    db.commit()
    return row


def list_exports(db: Session, user_id: str) -> list[DataExport]:
    now = utcnow()
    rows = db.query(DataExport).filter(DataExport.user_id == user_id).order_by(DataExport.created_at.desc()).all()
    return [r for r in rows if r.expires_at > now]


def get_export(db: Session, user_id: str, export_id: str) -> DataExport | None:
    row = db.query(DataExport).filter(DataExport.id == export_id, DataExport.user_id == user_id).first()
    if not row or row.expires_at <= utcnow() or not Path(row.path).exists():
        return None
    return row


def request_account_deletion(db: Session, user: User) -> None:
    user.status = "pending_deletion"
    user.deletion_requested_at = utcnow()
    now = utcnow()
    for session in db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None)).all():
        session.revoked_at = now
        log_auth_event(db, "session_revoked", user_id=user.id, session_ref=session.id, method=session.auth_method, details={"reason": "account_deletion_requested"})
    log_activity(db, user.id, "account_deletion_requested")
    db.add(AuditLog(actor_id=user.id, action="privacy.deletion_requested", target_type="user", target_id=user.id, details={}))
    db.commit()


def cancel_account_deletion(db: Session, user: User) -> None:
    user.status = "active"
    user.deletion_requested_at = None
    log_activity(db, user.id, "account_deletion_cancelled")
    db.commit()


def purge_user(db: Session, user_id: str, *, actor_id: str | None = None) -> dict:
    """Irreversibly remove private user data and exclude their examples from future training."""
    user = db.get(User, user_id)
    if not user:
        return {"deleted": False, "reason": "not_found"}
    counts: dict[str, int] = {}
    crypto = get_crypto()
    # Deactivate and remove dataset examples derived from this user's records.
    record_ids = [r.id for r in db.query(LearningRecord).filter(LearningRecord.user_id == user_id).all()]
    counts["dataset_examples_deactivated"] = db.query(DatasetExample).filter(DatasetExample.learning_record_id.in_(record_ids)).update({DatasetExample.active: False}, synchronize_session=False) if record_ids else 0
    counts["learning_records"] = db.query(LearningRecord).filter(LearningRecord.user_id == user_id).delete(synchronize_session=False)
    counts["feedback"] = db.query(Feedback).filter(Feedback.user_id == user_id).delete(synchronize_session=False)
    counts["memories"] = db.query(Memory).filter(Memory.user_id == user_id).delete(synchronize_session=False)
    counts["tool_calls"] = db.query(ToolCall).filter(ToolCall.user_id == user_id).delete(synchronize_session=False)
    counts["approval_requests"] = db.query(ApprovalRequest).filter(ApprovalRequest.user_id == user_id).delete(synchronize_session=False)
    counts["tasks"] = db.query(Task).filter(Task.user_id == user_id).delete(synchronize_session=False)
    counts["conversations"] = db.query(Conversation).filter(Conversation.user_id == user_id).delete(synchronize_session=False)
    counts["messages"] = db.query(Message).filter(Message.conversation_id.in_(db.query(Conversation.id).filter(Conversation.user_id == user_id))).delete(synchronize_session=False) if False else 0
    counts["sessions"] = db.query(AuthSession).filter(AuthSession.user_id == user_id).delete(synchronize_session=False)
    counts["authentication_events"] = db.query(AuthenticationEvent).filter(AuthenticationEvent.user_id == user_id).delete(synchronize_session=False)
    counts["activity_events"] = db.query(UserActivityEvent).filter(UserActivityEvent.user_id == user_id).delete(synchronize_session=False)
    counts["permission_grants"] = db.query(PermissionGrant).filter(PermissionGrant.user_id == user_id).delete(synchronize_session=False)
    counts["tool_preferences"] = db.query(UserToolPreference).filter(UserToolPreference.user_id == user_id).delete(synchronize_session=False)
    counts["learning_consents"] = db.query(LearningConsent).filter(LearningConsent.user_id == user_id).delete(synchronize_session=False)
    counts["datasets_anonymized"] = db.query(Dataset).filter(Dataset.created_by == user_id).update({Dataset.created_by: None}, synchronize_session=False)
    for export in db.query(DataExport).filter(DataExport.user_id == user_id).all():
        try:
            Path(export.path).unlink(missing_ok=True)
        except OSError:
            pass
        db.delete(export)
    # Remove workspace files and sandbox artifacts holding private content.
    workspace = get_settings().workspace_dir / user_id
    if workspace.exists():
        import shutil

        shutil.rmtree(workspace, ignore_errors=True)
    # Delete the account row; remaining FKs use ON DELETE CASCADE / SET NULL.
    db.delete(user)
    db.flush()
    log_auth_event(db, "account_deleted", user_id=None, method="account_management", details={"purged": True})
    db.add(AuditLog(actor_id=actor_id, action="privacy.account_purged", target_type="user", target_id=user_id, details=counts))
    db.commit()
    return {"deleted": True, "counts": counts, "note": "Private records were deleted. Already-trained model weights are not changed automatically; retrain for verified removal from weights."}
