"""Persistent private memory with versioning, consolidation and BM25 retrieval."""
from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime

from sqlalchemy.orm import Session

from backend.core.crypto import get_crypto
from backend.models import KnowledgeRecord, Memory, MemoryVersion, User, utcnow

TOKEN_RE = re.compile(r"[a-z0-9_]+")
STOPWORDS = {"the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "is", "it", "that", "this", "be", "with", "as", "at", "by", "my", "me", "i"}


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if t not in STOPWORDS and len(t) > 1]


def normalize_content(text: str) -> str:
    return " ".join(text.lower().split())


def bm25_rank(query: str, docs: list[tuple[str, str]], limit: int = 5, k1: float = 1.5, b: float = 0.75) -> list[tuple[str, float]]:
    """Rank (id, text) documents with Okapi BM25. No pretrained embeddings are used."""
    q_terms = tokenize(query)
    if not q_terms or not docs:
        return []
    tokenized = [(doc_id, tokenize(text)) for doc_id, text in docs]
    n_docs = len(tokenized)
    avgdl = sum(len(tokens) for _, tokens in tokenized) / max(1, n_docs)
    df: Counter[str] = Counter()
    for _, tokens in tokenized:
        df.update(set(tokens))
    scores: list[tuple[str, float]] = []
    for doc_id, tokens in tokenized:
        tf = Counter(tokens)
        score = 0.0
        for term in q_terms:
            if tf[term] == 0:
                continue
            idf = math.log(1 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
            denom = tf[term] + k1 * (1 - b + b * len(tokens) / max(avgdl, 1e-9))
            score += idf * (tf[term] * (k1 + 1)) / denom
        if score > 0:
            scores.append((doc_id, round(score, 5)))
    scores.sort(key=lambda item: item[1], reverse=True)
    return scores[:limit]


def _memory_out(mem: Memory) -> dict:
    return {
        "id": mem.id,
        "scope": mem.scope,
        "memory_type": mem.memory_type,
        "content": get_crypto().decrypt(mem.content_enc),
        "source": mem.source,
        "confidence": mem.confidence,
        "verification_status": mem.verification_status,
        "consent_status": mem.consent_status,
        "created_at": mem.created_at.isoformat() + "Z",
        "updated_at": mem.updated_at.isoformat() + "Z",
        "expires_at": mem.expires_at.isoformat() + "Z" if mem.expires_at else None,
        "related_ids": mem.related_ids or [],
        "version": mem.version,
        "retention_policy": mem.retention_policy,
        "tags": mem.tags or [],
    }


def _active(mem: Memory, now: datetime) -> bool:
    return mem.expires_at is None or mem.expires_at > now


def create_memory(
    db: Session,
    user_id: str,
    content: str,
    *,
    memory_type: str = "semantic",
    tags: list[str] | None = None,
    source: str = "user",
    confidence: float = 0.9,
    verification_status: str = "user_provided",
    retention_policy: str = "until_deleted",
    expires_at: datetime | None = None,
) -> tuple[Memory, bool]:
    content = content.strip()
    if not content:
        raise ValueError("Memory content is empty")
    if len(content) > 4000:
        raise ValueError("Memory content is too long (4000 characters maximum)")
    crypto = get_crypto()
    existing = db.query(Memory).filter(Memory.user_id == user_id, Memory.scope == "user").all()
    for mem in existing:
        if normalize_content(crypto.decrypt(mem.content_enc)) == normalize_content(content) and _active(mem, utcnow()):
            return mem, False
    mem = Memory(
        user_id=user_id,
        scope="user",
        memory_type=memory_type,
        content_enc=crypto.encrypt(content),
        source=source,
        confidence=confidence,
        verification_status=verification_status,
        tags=tags or [],
        retention_policy=retention_policy,
        expires_at=expires_at,
    )
    db.add(mem)
    db.flush()
    db.add(MemoryVersion(memory_id=mem.id, version=1, content_enc=mem.content_enc, change_reason="created"))
    return mem, True


def update_memory(db: Session, user_id: str, memory_id: str, *, content: str | None = None, tags: list[str] | None = None,
                  retention_policy: str | None = None, expires_at: datetime | None = None) -> Memory | None:
    mem = db.query(Memory).filter(Memory.id == memory_id, Memory.user_id == user_id).first()
    if not mem:
        return None
    crypto = get_crypto()
    changed = False
    if content is not None and content.strip() and content.strip() != crypto.decrypt(mem.content_enc):
        mem.content_enc = crypto.encrypt(content.strip())
        mem.version += 1
        changed = True
    if tags is not None:
        mem.tags = tags
    if retention_policy is not None:
        mem.retention_policy = retention_policy
    if expires_at is not None:
        mem.expires_at = expires_at
    if changed:
        mem.updated_at = utcnow()
        db.add(MemoryVersion(memory_id=mem.id, version=mem.version, content_enc=mem.content_enc, change_reason="edit"))
    return mem


def delete_memory(db: Session, user_id: str, memory_id: str) -> bool:
    mem = db.query(Memory).filter(Memory.id == memory_id, Memory.user_id == user_id).first()
    if not mem:
        return False
    db.delete(mem)
    return True


def list_memories(db: Session, user_id: str, *, query: str | None = None, memory_type: str | None = None, limit: int = 100) -> list[dict]:
    q = db.query(Memory).filter(Memory.user_id == user_id)
    if memory_type:
        q = q.filter(Memory.memory_type == memory_type)
    now = utcnow()
    rows = [m for m in q.order_by(Memory.updated_at.desc()).all() if _active(m, now)]
    out = [_memory_out(m) for m in rows]
    if query and query.strip():
        ranking = dict(bm25_rank(query, [(m["id"], m["content"]) for m in out], limit=limit))
        out = [m for m in sorted(out, key=lambda x: ranking.get(x["id"], -1), reverse=True) if m["id"] in ranking]
    return out[:limit]


def search_memories(db: Session, user_id: str, query: str, limit: int = 4) -> list[dict]:
    user = db.get(User, user_id)
    if not user or not user.preferences.get("memory_enabled", True):
        return []
    now = utcnow()
    rows = db.query(Memory).filter(Memory.user_id == user_id, Memory.scope == "user").all()
    docs = [(m.id, get_crypto().decrypt(m.content_enc)) for m in rows if _active(m, now)]
    ranked = bm25_rank(query, docs, limit=limit)
    by_id = {m.id: m for m in rows}
    results = []
    for mem_id, score in ranked:
        mem = by_id[mem_id]
        mem.last_accessed_at = now
        item = _memory_out(mem)
        item["score"] = score
        results.append(item)
    return results


def search_knowledge(db: Session, user_id: str, query: str, limit: int = 4) -> list[dict]:
    rows = db.query(KnowledgeRecord).filter((KnowledgeRecord.scope == "global") | (KnowledgeRecord.user_id == user_id)).all()
    docs = [(r.id, get_crypto().decrypt(r.content_enc)) for r in rows]
    ranked = bm25_rank(query, docs, limit=limit)
    by_id = {r.id: r for r in rows}
    out = []
    for rec_id, score in ranked:
        rec = by_id[rec_id]
        out.append({
            "id": rec.id, "scope": rec.scope, "content": get_crypto().decrypt(rec.content_enc),
            "category": rec.category, "verification_status": rec.verification_status,
            "confidence": rec.confidence, "source": rec.source, "score": score,
        })
    return out


def consolidate_user_memories(db: Session, user_id: str) -> dict:
    """Merge exact-normalized duplicates and retire expired records."""
    crypto = get_crypto()
    now = utcnow()
    rows = db.query(Memory).filter(Memory.user_id == user_id, Memory.scope == "user").order_by(Memory.created_at.asc()).all()
    seen: dict[str, Memory] = {}
    merged = 0
    retired = 0
    for mem in rows:
        if not _active(mem, now):
            db.delete(mem)
            retired += 1
            continue
        key = normalize_content(crypto.decrypt(mem.content_enc))
        if key in seen:
            keep = seen[key]
            keep.tags = sorted(set((keep.tags or []) + (mem.tags or [])))
            keep.related_ids = sorted(set((keep.related_ids or []) + [mem.id]))
            keep.confidence = max(keep.confidence, mem.confidence)
            keep.version += 1
            db.add(MemoryVersion(memory_id=keep.id, version=keep.version, content_enc=keep.content_enc, change_reason="consolidated_duplicate"))
            db.delete(mem)
            merged += 1
        else:
            seen[key] = mem
    return {"merged_duplicates": merged, "retired_expired": retired, "remaining": len(seen)}
