"""Private memory center endpoints."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.activity.service import log_activity
from backend.api.schemas import MemoryCreate, MemoryUpdate
from backend.core.crypto import get_crypto
from backend.db import get_db
from backend.deps import AuthContext, get_auth, verify_csrf
from backend.memory.service import create_memory, delete_memory, list_memories, update_memory
from backend.models import Memory, MemoryVersion, utcnow
from backend.workers.service import enqueue_job, job_out

router = APIRouter(prefix="/api/memories", tags=["memory"], dependencies=[Depends(verify_csrf)])


def _naive(dt):
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(__import__("datetime").timezone.utc).replace(tzinfo=None)
    return dt


@router.get("")
def get_memories(q: str | None = None, memory_type: str | None = None, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    prefs = auth.user.preferences or {}
    return {
        "memories": list_memories(db, auth.user.id, query=q, memory_type=memory_type, limit=200),
        "memory_enabled": prefs.get("memory_enabled", True),
        "retrieval": "BM25 keyword ranking over decrypted memory owned by the current user only. No pretrained embeddings.",
    }


@router.post("", status_code=201)
def add_memory(body: MemoryCreate, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    try:
        mem, created = create_memory(db, auth.user.id, body.content, memory_type=body.memory_type, tags=body.tags, expires_at=_naive(body.expires_at))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_memory", "message": str(exc)})
    log_activity(db, auth.user.id, "memory_created", {"memory_id": mem.id, "memory_type": mem.memory_type})
    db.commit()
    return {"memory": {"id": mem.id, "content": get_crypto().decrypt(mem.content_enc), "memory_type": mem.memory_type, "version": mem.version, "tags": mem.tags, "created_at": mem.created_at.isoformat() + "Z"}, "created": created}


@router.patch("/{memory_id}")
def edit_memory(memory_id: str, body: MemoryUpdate, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    expires = _naive(body.expires_at)
    if body.retention_policy == "30_days":
        expires = utcnow() + timedelta(days=30)
    elif body.retention_policy == "90_days":
        expires = utcnow() + timedelta(days=90)
    elif body.retention_policy == "session":
        expires = utcnow() + timedelta(days=1)
    mem = update_memory(db, auth.user.id, memory_id, content=body.content, tags=body.tags, retention_policy=body.retention_policy, expires_at=expires)
    if not mem:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Memory not found."})
    log_activity(db, auth.user.id, "memory_updated", {"memory_id": mem.id})
    db.commit()
    return {"ok": True, "version": mem.version}


@router.delete("/{memory_id}")
def remove_memory(memory_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    if not delete_memory(db, auth.user.id, memory_id):
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Memory not found."})
    log_activity(db, auth.user.id, "memory_deleted", {"memory_id": memory_id})
    db.commit()
    return {"ok": True}


@router.get("/{memory_id}/versions")
def memory_versions(memory_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    mem = db.query(Memory).filter(Memory.id == memory_id, Memory.user_id == auth.user.id).first()
    if not mem:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Memory not found."})
    rows = db.query(MemoryVersion).filter(MemoryVersion.memory_id == mem.id).order_by(MemoryVersion.version.desc()).all()
    return {"versions": [{
        "version": v.version, "content": get_crypto().decrypt(v.content_enc),
        "changed_at": v.changed_at.isoformat() + "Z", "change_reason": v.change_reason,
    } for v in rows]}


@router.post("/consolidate", status_code=202)
def consolidate(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    job = enqueue_job(db, "consolidate_memory", {"user_id": auth.user.id}, created_by=auth.user.id, max_attempts=2)
    log_activity(db, auth.user.id, "memory_consolidation_requested", {"job_id": job.id})
    db.commit()
    return {"job": job_out(job)}
