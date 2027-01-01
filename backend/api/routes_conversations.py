"""Conversation, message and feedback endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.activity.service import log_activity
from backend.api.schemas import ChatRequest, ConversationCreate, ConversationRename, FeedbackRequest
from backend.cognition.service import apply_feedback, run_cognition
from backend.core.crypto import get_crypto
from backend.db import get_db
from backend.deps import AuthContext, get_auth, verify_csrf
from backend.learning.service import has_learning_consent
from backend.models import Conversation, DatasetExample, LearningRecord, Message, utcnow

router = APIRouter(prefix="/api/conversations", tags=["conversations"], dependencies=[Depends(verify_csrf)])
DEFAULT_TITLE = "New conversation"


def _get_conversation(db: Session, user_id: str, conversation_id: str) -> Conversation:
    conv = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.user_id == user_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Conversation not found."})
    return conv


def conversation_out(conv: Conversation, *, message_count: int | None = None, preview: str | None = None) -> dict:
    out = {
        "id": conv.id, "title": get_crypto().decrypt(conv.title_enc), "created_at": conv.created_at.isoformat() + "Z",
        "updated_at": conv.updated_at.isoformat() + "Z", "model_version": conv.model_version, "feedback": conv.feedback,
        "outcome": conv.outcome, "learning_consent": conv.learning_consent, "archived": conv.archived,
    }
    if message_count is not None:
        out["message_count"] = message_count
    if preview is not None:
        out["preview"] = preview
    return out


def message_out(msg: Message) -> dict:
    return {
        "id": msg.id, "role": msg.role, "content": get_crypto().decrypt(msg.content_enc),
        "created_at": msg.created_at.isoformat() + "Z", "model_version": msg.model_version, "details": msg.details or {},
    }


@router.get("")
def list_conversations(q: str | None = None, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    crypto = get_crypto()
    rows = db.query(Conversation).filter(Conversation.user_id == auth.user.id).order_by(Conversation.updated_at.desc()).all()
    results = []
    needle = (q or "").strip().lower()
    for conv in rows:
        messages = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.created_at.asc()).all()
        title = crypto.decrypt(conv.title_enc)
        preview = crypto.decrypt(messages[-1].content_enc)[:140] if messages else ""
        if needle and needle not in title.lower() and not any(needle in crypto.decrypt(m.content_enc).lower() for m in messages):
            continue
        results.append(conversation_out(conv, message_count=len(messages), preview=preview))
    return {"conversations": results[:200]}


@router.post("", status_code=201)
def create_conversation(body: ConversationCreate | None = None, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    title = (body.title if body and body.title else "").strip() or DEFAULT_TITLE
    conv = Conversation(
        user_id=auth.user.id, title_enc=get_crypto().encrypt(title[:160]),
        learning_consent=has_learning_consent(db, auth.user.id),
    )
    db.add(conv)
    db.flush()
    log_activity(db, auth.user.id, "conversation_created", {"conversation_id": conv.id})
    db.commit()
    return {"conversation": conversation_out(conv, message_count=0, preview="")}


@router.get("/{conversation_id}")
def get_conversation(conversation_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    conv = _get_conversation(db, auth.user.id, conversation_id)
    messages = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.created_at.asc()).all()
    return {"conversation": conversation_out(conv, message_count=len(messages), preview=""), "messages": [message_out(m) for m in messages]}


@router.patch("/{conversation_id}")
def rename_conversation(conversation_id: str, body: ConversationRename, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    conv = _get_conversation(db, auth.user.id, conversation_id)
    conv.title_enc = get_crypto().encrypt(body.title.strip()[:160])
    conv.updated_at = utcnow()
    log_activity(db, auth.user.id, "conversation_renamed", {"conversation_id": conv.id})
    db.commit()
    return {"conversation": conversation_out(conv, message_count=db.query(Message).filter(Message.conversation_id == conv.id).count())}


@router.delete("/{conversation_id}")
def delete_conversation(conversation_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    conv = _get_conversation(db, auth.user.id, conversation_id)
    records = db.query(LearningRecord).filter(LearningRecord.user_id == auth.user.id, LearningRecord.source_conversation_ref == conv.id).all()
    record_ids = [r.id for r in records]
    if record_ids:
        db.query(DatasetExample).filter(DatasetExample.learning_record_id.in_(record_ids)).update({DatasetExample.active: False}, synchronize_session=False)
        for record in records:
            db.delete(record)
    db.delete(conv)
    log_activity(db, auth.user.id, "conversation_deleted", {"conversation_id": conversation_id, "learning_records_deleted": len(record_ids)})
    db.commit()
    return {"ok": True}


@router.post("/{conversation_id}/messages")
def send_message(conversation_id: str, body: ChatRequest, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    conv = _get_conversation(db, auth.user.id, conversation_id)
    crypto = get_crypto()
    content = body.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail={"code": "empty_message", "message": "Message is empty."})
    user_msg = Message(conversation_id=conv.id, role="user", content_enc=crypto.encrypt(content))
    db.add(user_msg)
    db.flush()
    if crypto.decrypt(conv.title_enc) == DEFAULT_TITLE:
        conv.title_enc = crypto.encrypt(content[:60] + ("..." if len(content) > 60 else ""))
    conv.updated_at = utcnow()
    conv.learning_consent = has_learning_consent(db, auth.user.id)
    db.commit()

    result = run_cognition(db, auth.user, content, conversation_id=conv.id)
    assistant_msg = Message(
        conversation_id=conv.id, role="assistant", content_enc=crypto.encrypt(result["content"]),
        model_version=result["model_version"], details=result["details"],
    )
    db.add(assistant_msg)
    conv.updated_at = utcnow()
    conv.model_version = result["model_version"]
    db.flush()
    log_activity(db, auth.user.id, "chat_message_sent", {
        "conversation_id": conv.id, "intent": result["details"].get("intent"), "tool": result["details"].get("tool"),
        "status": result["details"].get("status"), "model_version": result["model_version"],
    })
    db.commit()
    return {
        "user_message": message_out(user_msg),
        "assistant_message": message_out(assistant_msg),
        "task_id": result["task_id"],
        "approval_required": result["details"].get("status") == "awaiting_approval",
    }


@router.post("/{conversation_id}/feedback")
def submit_feedback(conversation_id: str, body: FeedbackRequest, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    conv = _get_conversation(db, auth.user.id, conversation_id)
    msg = db.query(Message).filter(Message.id == body.message_id, Message.conversation_id == conv.id).first()
    if not msg:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Message not found in this conversation."})
    if msg.role != "assistant":
        raise HTTPException(status_code=400, detail={"code": "invalid_message", "message": "Feedback is accepted only for assistant messages."})
    try:
        result = apply_feedback(db, auth.user, conv, msg, body.score, body.correction, body.comment)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_feedback", "message": str(exc)})
    log_activity(db, auth.user.id, "feedback_submitted", {"conversation_id": conv.id, "message_id": msg.id, "score": body.score, "has_correction": bool(body.correction), "consent": result["learning_consent"]})
    db.commit()
    return result
