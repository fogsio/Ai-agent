"""Consent-based conversation learning, sanitization, dataset preparation and experience learning."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections import Counter
from datetime import timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.crypto import get_crypto
from backend.core.security import pseudo_id
from backend.models import (
    Conversation,
    Dataset,
    DatasetExample,
    DatasetVersion,
    ExperienceRecord,
    LearningConsent,
    LearningRecord,
    Message,
    User,
    utcnow,
)

SENSITIVE_PATTERNS = [
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|token)\s*[:=]\s*\S+"), r"\1=[REDACTED]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+"), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"\b(?:\d[ \-]?){13,19}\b"), "[REDACTED_NUMBER]"),
    (re.compile(r"(?i)\b(?:https?://)[^/\s]+:[^@\s]+@"), "https://[REDACTED]@"),
]


def sanitize_text(text: str) -> tuple[str, bool]:
    """Remove credentials and likely identifying data before any learning storage."""
    original = text or ""
    cleaned = original
    for pattern, replacement in SENSITIVE_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    changes = cleaned != original
    cleaned = " ".join(cleaned.replace("\r", " ").split())
    return cleaned[:8000], changes


def latest_consent(db: Session, user_id: str) -> LearningConsent | None:
    return db.query(LearningConsent).filter(LearningConsent.user_id == user_id).order_by(LearningConsent.created_at.desc()).first()


def has_learning_consent(db: Session, user_id: str) -> bool:
    from backend.core.controls import get_control

    if not get_control(db, "learning_enabled"):
        return False
    consent = latest_consent(db, user_id)
    return bool(consent and consent.granted)


def set_learning_consent(db: Session, user_id: str, granted: bool) -> LearningConsent:
    consent = LearningConsent(user_id=user_id, granted=granted, policy_version="1.0")
    db.add(consent)
    db.flush()
    if not granted:
        records = db.query(LearningRecord).filter(LearningRecord.user_id == user_id).all()
        for record in records:
            record.consent_status = "withdrawn"
            if record.review_status in {"pending", "approved"}:
                record.review_status = "withdrawn"
        examples = db.query(DatasetExample).filter(DatasetExample.learning_record_id.in_([r.id for r in records])).all() if records else []
        for example in examples:
            example.active = False
    return consent


def consent_summary(db: Session, user_id: str) -> dict:
    consent = latest_consent(db, user_id)
    records = db.query(LearningRecord).filter(LearningRecord.user_id == user_id).all()
    return {
        "granted": bool(consent and consent.granted),
        "policy_version": consent.policy_version if consent else "1.0",
        "updated_at": (consent.updated_at.isoformat() + "Z") if consent else None,
        "contribution_count": len(records),
        "pending_count": len([r for r in records if r.review_status == "pending"]),
        "approved_count": len([r for r in records if r.review_status == "approved"]),
    }


def classify_feedback(correction: str | None, score: int, input_text: str) -> tuple[str, float, float, str]:
    low = input_text.lower()
    if correction and correction.strip():
        category, quality, confidence = "correction", 0.92, 0.8
    elif score < 0:
        category, quality, confidence = "negative_feedback", 0.35, 0.4
    elif re.search(r"\d[\d\s+\-*/().^%]*\d", input_text):
        category, quality, confidence = "calculation", 0.8, 0.75
    elif any(w in low for w in ("remember", "preference", "my name is", "i like", "i prefer")):
        category, quality, confidence = "memory_preference", 0.75, 0.7
    elif any(w in low for w in ("plan", "steps", "schedule", "organize")):
        category, quality, confidence = "planning", 0.75, 0.7
    else:
        category, quality, confidence = "positive_feedback", 0.8, 0.65
    return category, quality, confidence


def upsert_learning_record(
    db: Session,
    *,
    user: User,
    conversation: Conversation,
    user_message: Message,
    assistant_message: Message,
    score: int,
    correction: str | None,
    consent: bool,
) -> LearningRecord | None:
    """Only consenting users contribute. Data is sanitized before storage."""
    if not consent:
        return None
    crypto = get_crypto()
    raw_input = crypto.decrypt(user_message.content_enc)
    raw_response = crypto.decrypt(assistant_message.content_enc)
    clean_input, _ = sanitize_text(raw_input)
    clean_response, _ = sanitize_text(raw_response)
    clean_correction, _ = sanitize_text(correction) if correction else (None, False)
    expected = clean_correction if clean_correction else (clean_response if score > 0 else None)
    category, quality, confidence = classify_feedback(clean_correction, score, clean_input)
    dedupe_hash = hashlib.sha256(f"{clean_input}|{expected or clean_response}".encode("utf-8")).hexdigest()
    existing = db.query(LearningRecord).filter(LearningRecord.dedupe_hash == dedupe_hash, LearningRecord.user_id == user.id).first()
    if existing:
        existing.feedback_score = score
        existing.consent_status = "granted"
        existing.review_status = "pending"
        existing.quality_score = max(existing.quality_score, quality)
        if clean_correction:
            existing.correction_enc = crypto.encrypt(clean_correction)
            existing.expected_output_enc = crypto.encrypt(clean_correction)
        return existing
    record = LearningRecord(
        user_id=user.id,
        pseudonym=pseudo_id(user.id),
        source_conversation_ref=conversation.id,
        source_message_ref=assistant_message.id,
        input_enc=crypto.encrypt(clean_input),
        original_response_enc=crypto.encrypt(clean_response),
        correction_enc=crypto.encrypt(clean_correction) if clean_correction else None,
        expected_output_enc=crypto.encrypt(expected) if expected else None,
        feedback_score=score,
        category=category,
        confidence=confidence,
        verification_status="unverified",
        consent_status="granted",
        review_status="pending",
        quality_score=quality,
        sensitive_removed=True,
        dedupe_hash=dedupe_hash,
        model_version=assistant_message.model_version,
    )
    db.add(record)
    db.flush()
    return record


def record_out(db: Session, record: LearningRecord, *, include_private: bool = False) -> dict:
    crypto = get_crypto()
    out = {
        "id": record.id,
        "pseudonym": record.pseudonym,
        "category": record.category,
        "feedback_score": record.feedback_score,
        "confidence": record.confidence,
        "quality_score": record.quality_score,
        "verification_status": record.verification_status,
        "consent_status": record.consent_status,
        "review_status": record.review_status,
        "dataset_version": record.dataset_version,
        "model_version": record.model_version,
        "sensitive_removed": record.sensitive_removed,
        "created_at": record.created_at.isoformat() + "Z",
        "input": crypto.decrypt(record.input_enc),
        "original_response": crypto.decrypt(record.original_response_enc),
        "correction": crypto.decrypt(record.correction_enc) if record.correction_enc else None,
        "expected_output": crypto.decrypt(record.expected_output_enc) if record.expected_output_enc else None,
    }
    if include_private:
        out["user_id"] = record.user_id
        out["source_conversation_ref"] = record.source_conversation_ref
    return out


def list_learning_records_for_user(db: Session, user_id: str) -> list[dict]:
    rows = db.query(LearningRecord).filter(LearningRecord.user_id == user_id).order_by(LearningRecord.created_at.desc()).all()
    return [record_out(db, r, include_private=True) for r in rows]


def review_learning_record(db: Session, record_id: str, decision: str, admin_id: str) -> LearningRecord | None:
    record = db.get(LearningRecord, record_id)
    if not record:
        return None
    if decision not in {"approved", "rejected"}:
        raise ValueError("decision must be approved or rejected")
    if record.consent_status != "granted":
        raise ValueError("record has no active consent")
    record.review_status = decision
    if decision == "approved":
        record.verification_status = "verified"
        record.confidence = max(record.confidence, 0.8)
        if record.expected_output_enc is None and (record.feedback_score or 0) > 0:
            record.expected_output_enc = record.original_response_enc
    else:
        record.verification_status = "rejected"
    return record


def remove_learning_record(db: Session, record_id: str, user_id: str | None = None) -> bool:
    query = db.query(LearningRecord).filter(LearningRecord.id == record_id)
    if user_id:
        query = query.filter(LearningRecord.user_id == user_id)
    record = query.first()
    if not record:
        return False
    for example in db.query(DatasetExample).filter(DatasetExample.learning_record_id == record.id).all():
        example.active = False
    db.delete(record)
    return True


def _load_seed_items() -> list[dict]:
    path = get_settings().seed_corpus_path
    if not path.exists():
        return []
    items = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        if not line.strip():
            continue
        obj = json.loads(line)
        if obj.get("text"):
            items.append({
                "group": f"seed:{obj.get('source_group') or obj.get('id') or i}",
                "input": "",
                "output": obj["text"],
                "provenance": f"seed_corpus:{obj.get('source', 'project-authored')}",
                "learning_record_id": None,
                "source_type": "seed",
            })
    return items


def _split_groups(items: list[dict]) -> dict[str, str]:
    groups = sorted({item["group"] for item in items})
    ranked = sorted(groups, key=lambda g: hashlib.sha256(g.encode()).hexdigest())
    n = len(ranked)
    assignment: dict[str, str] = {}
    for i, group in enumerate(ranked):
        if n >= 3:
            if i < max(1, int(n * 0.7)):
                split = "train"
            elif i < max(2, int(n * 0.85)):
                split = "validation"
            else:
                split = "test"
        elif n == 2:
            split = "train" if i == 0 else "test"
        else:
            split = "train"
        assignment[group] = split
    return assignment


def prepare_dataset(db: Session, *, name: str = "central-learning", created_by: str | None = None, include_seed: bool = True) -> Dataset:
    """Build a versioned dataset from approved, consented records and the approved seed corpus."""
    crypto = get_crypto()
    items: list[dict] = []
    if include_seed:
        items.extend(_load_seed_items())

    approved = db.query(LearningRecord).filter(LearningRecord.review_status == "approved", LearningRecord.consent_status == "granted").all()
    consent_cache: dict[str, bool] = {}
    for record in approved:
        if not record.user_id:
            continue
        if record.user_id not in consent_cache:
            consent_cache[record.user_id] = has_learning_consent(db, record.user_id)
        if not consent_cache[record.user_id]:
            continue
        clean_input, _ = sanitize_text(crypto.decrypt(record.input_enc))
        expected = crypto.decrypt(record.expected_output_enc) if record.expected_output_enc else crypto.decrypt(record.original_response_enc)
        clean_output, _ = sanitize_text(expected)
        if not clean_input or not clean_output:
            continue
        items.append({
            "group": f"conversation:{record.source_conversation_ref or record.id}",
            "input": clean_input,
            "output": clean_output,
            "provenance": f"learning_record:{record.id}",
            "learning_record_id": record.id,
            "source_type": "shared_learning",
            "user_id": record.user_id,
        })

    if not items:
        raise ValueError("No eligible examples available for a dataset")
    assignment = _split_groups(items)
    version = f"ds-{utcnow().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3)}"
    dataset = Dataset(
        name=name,
        version=version,
        description="Versioned training data: approved seed corpus and consented, reviewed learning records.",
        source="Project-authored seed corpus (CC0) + approved user contributions",
        license="CC0-1.0 for seed data; consent-based for user contributions",
        created_by=created_by,
        status="ready",
        details={"include_seed": include_seed, "split_method": "grouped hash split (no conversation leakage)"},
    )
    db.add(dataset)
    db.flush()
    checksum = hashlib.sha256()
    counts = Counter()
    for item in items:
        split = assignment[item["group"]]
        counts[split] += 1
        enc_in = crypto.encrypt(item["input"])
        enc_out = crypto.encrypt(item["output"])
        checksum.update(item["input"].encode("utf-8") + b"\x00" + item["output"].encode("utf-8"))
        db.add(DatasetExample(
            dataset_id=dataset.id,
            learning_record_id=item.get("learning_record_id"),
            split=split,
            input_enc=enc_in,
            output_enc=enc_out,
            source_group=item["group"],
            provenance=item["provenance"],
        ))
        if item.get("learning_record_id"):
            record = db.get(LearningRecord, item["learning_record_id"])
            if record:
                record.dataset_version = version
    dataset.size = len(items)
    dataset.train_count = counts["train"]
    dataset.validation_count = counts["validation"]
    dataset.test_count = counts["test"]
    dataset.checksum = checksum.hexdigest()
    db.add(DatasetVersion(
        dataset_id=dataset.id, version=version, train_count=counts["train"],
        validation_count=counts["validation"], test_count=counts["test"], checksum=dataset.checksum,
        notes="Grouped split prevents one conversation or seed group from crossing train/validation/test.",
    ))
    return dataset


def dataset_texts(db: Session, dataset: Dataset, splits: tuple[str, ...] = ("train", "validation")) -> list[str]:
    crypto = get_crypto()
    examples = db.query(DatasetExample).filter(DatasetExample.dataset_id == dataset.id, DatasetExample.split.in_(splits), DatasetExample.active.is_(True)).all()
    texts = []
    for ex in examples:
        inp = crypto.decrypt(ex.input_enc)
        out = crypto.decrypt(ex.output_enc)
        if ex.provenance.startswith("seed_corpus:"):
            texts.append(out)
        elif inp:
            texts.append(f"User: {inp}\nAssistant: {out}")
        else:
            texts.append(out)
    return texts


def dataset_out(dataset: Dataset) -> dict:
    return {
        "id": dataset.id, "name": dataset.name, "version": dataset.version, "description": dataset.description,
        "source": dataset.source, "license": dataset.license, "size": dataset.size,
        "train_count": dataset.train_count, "validation_count": dataset.validation_count, "test_count": dataset.test_count,
        "status": dataset.status, "checksum": dataset.checksum, "created_at": dataset.created_at.isoformat() + "Z",
        "details": dataset.details or {},
    }


def learning_stats(db: Session) -> dict:
    records = db.query(LearningRecord).all()
    categories = Counter(r.category for r in records)
    corrections = [record_out(db, r) for r in records if r.category == "correction"]
    datasets = db.query(Dataset).order_by(Dataset.created_at.desc()).all()
    consenting = db.query(LearningConsent).filter(LearningConsent.granted.is_(True)).all()
    latest_by_user: dict[str, bool] = {}
    for c in sorted(db.query(LearningConsent).all(), key=lambda x: x.created_at):
        latest_by_user[c.user_id] = c.granted
    users = db.query(User).count()
    return {
        "total_records": len(records),
        "pending": len([r for r in records if r.review_status == "pending"]),
        "approved": len([r for r in records if r.review_status == "approved"]),
        "rejected": len([r for r in records if r.review_status == "rejected"]),
        "withdrawn": len([r for r in records if r.review_status == "withdrawn"]),
        "categories": dict(categories),
        "recurring_mistakes": len([r for r in records if r.category in {"negative_feedback", "correction"}]),
        "recent_corrections": corrections[-10:],
        "dataset_versions": [dataset_out(d) for d in datasets],
        "consenting_users": sum(1 for v in latest_by_user.values() if v),
        "total_users": users,
        "consent_coverage": round(sum(1 for v in latest_by_user.values() if v) / max(1, users), 4),
        "average_quality": round(sum(r.quality_score for r in records) / max(1, len(records)), 4),
    }


def record_experience(db: Session, user_id: str, context: str, strategy: str, reward: float) -> ExperienceRecord:
    """Bayesian (Beta-Bernoulli) update for experience-based learning."""
    reward = max(0.0, min(1.0, float(reward)))
    rec = db.query(ExperienceRecord).filter_by(user_id=user_id, context=context, strategy=strategy).first()
    if not rec:
        rec = ExperienceRecord(user_id=user_id, context=context, strategy=strategy)
        db.add(rec)
    base_trials = rec.trials or 0
    rec.alpha = (rec.alpha or 1.0) + reward
    rec.beta = (rec.beta or 1.0) + (1.0 - reward)
    rec.trials = base_trials + 1
    rec.updated_at = utcnow()
    db.flush()
    return rec


def choose_strategy(db: Session, user_id: str, context: str, strategies: list[str]) -> str:
    """Choose the strategy with the highest posterior mean. Ties use the given order."""
    best = strategies[0]
    best_mean = -1.0
    for strategy in strategies:
        rec = db.query(ExperienceRecord).filter_by(user_id=user_id, context=context, strategy=strategy).first()
        mean = (rec.alpha / (rec.alpha + rec.beta)) if rec else 0.5
        if mean > best_mean + 1e-12:
            best_mean = mean
            best = strategy
    return best


def strategy_stats(db: Session, user_id: str, context: str) -> list[dict]:
    rows = db.query(ExperienceRecord).filter_by(user_id=user_id, context=context).all()
    return [{
        "strategy": r.strategy, "alpha": round(r.alpha, 4), "beta": round(r.beta, 4), "trials": r.trials,
        "mean_success": round(r.alpha / (r.alpha + r.beta), 4),
    } for r in rows]
