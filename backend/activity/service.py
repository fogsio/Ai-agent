"""Authentication audit events, user activity events and aggregated analytics."""
from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.models import (
    AuthenticationEvent,
    Conversation,
    Feedback,
    Job,
    Message,
    Session as AuthSession,
    User,
    UserActivityEvent,
    utcnow,
)


def device_category(user_agent: str | None) -> str:
    ua = (user_agent or "").lower()
    if any(x in ua for x in ("mobile", "iphone", "android")):
        return "mobile"
    if any(x in ua for x in ("ipad", "tablet")):
        return "tablet"
    if ua:
        return "desktop"
    return "unknown"


def identifier_hash(identifier: str | None) -> str | None:
    if not identifier:
        return None
    return hashlib.sha256(identifier.strip().lower().encode("utf-8")).hexdigest()


def log_auth_event(
    db: Session,
    event_type: str,
    *,
    user_id: str | None = None,
    session_ref: str | None = None,
    method: str | None = None,
    success: bool = True,
    duration_seconds: int | None = None,
    user_agent: str | None = None,
    identifier: str | None = None,
    details: dict | None = None,
) -> AuthenticationEvent:
    event = AuthenticationEvent(
        user_id=user_id,
        session_ref=session_ref,
        event_type=event_type,
        method=method,
        success=success,
        duration_seconds=duration_seconds,
        app_version=get_settings().app_version,
        device_category=device_category(user_agent),
        identifier_hash=identifier_hash(identifier),
        details=details or {},
    )
    db.add(event)
    return event


def log_activity(db: Session, user_id: str, event_type: str, details: dict | None = None) -> UserActivityEvent:
    event = UserActivityEvent(user_id=user_id, event_type=event_type, details=details or {})
    db.add(event)
    return event


def _active_ids(events: list[AuthenticationEvent], since) -> set[str]:
    return {e.user_id for e in events if e.user_id and e.success and e.timestamp >= since and e.event_type in {"login_success", "session_created"}}


def compute_analytics(db: Session) -> dict:
    now = utcnow()
    day = now - timedelta(days=1)
    week = now - timedelta(days=7)
    month = now - timedelta(days=30)
    events = db.query(AuthenticationEvent).order_by(AuthenticationEvent.timestamp.asc()).all()
    users = db.query(User).all()
    sessions = db.query(AuthSession).all()
    conversations = db.query(Conversation).all()
    messages_count = db.query(func.count(Message.id)).scalar() or 0
    feedback_rows = db.query(Feedback).all()
    jobs = db.query(Job).all()

    login_events = [e for e in events if e.event_type in {"login_success", "password_login", "google_login"} and e.success]
    login_user_ids = {e.user_id for e in login_events if e.user_id}
    returning = len([uid for uid in login_user_ids if sum(1 for e in login_events if e.user_id == uid) > 1])
    durations = [s.duration_seconds for s in events if s.event_type in {"logout", "session_expired"} and s.duration_seconds is not None]
    finished_sessions = [s for s in sessions if s.revoked_at is not None]
    session_lengths = [(s.revoked_at - s.created_at).total_seconds() for s in finished_sessions]

    per_user_conversations = Counter(c.user_id for c in conversations)
    day_activity = [e for e in events if e.timestamp >= day]
    event_counts = Counter(e.event_type for e in events)
    feature_counts = Counter(e.event_type for e in db.query(UserActivityEvent).all())
    errors = Counter(j.type for j in jobs if j.status == "failed")
    messages_last_7 = [m for m in db.query(Message).all() if m.created_at >= week]
    assistant_messages = [m for m in messages_last_7 if m.role == "assistant"]
    feedback_rate = round(len(feedback_rows) / len(assistant_messages), 4) if assistant_messages else 0.0

    registrations_by_day: dict[str, int] = defaultdict(int)
    logins_by_day: dict[str, int] = defaultdict(int)
    for u in users:
        registrations_by_day[u.created_at.date().isoformat()] += 1
    for e in login_events:
        logins_by_day[e.timestamp.date().isoformat()] += 1

    return {
        "generated_at": now.isoformat() + "Z",
        "total_registered_users": len(users),
        "active_users": len({s.user_id for s in sessions if s.revoked_at is None and s.expires_at > now}),
        "dau": len(_active_ids(events, day)),
        "wau": len(_active_ids(events, week)),
        "mau": len(_active_ids(events, month)),
        "new_registrations_7d": len([u for u in users if u.created_at >= week]),
        "new_registrations_30d": len([u for u in users if u.created_at >= month]),
        "returning_users": returning,
        "login_frequency_per_user": round(len(login_events) / max(1, len(login_user_ids)), 3),
        "average_session_duration_seconds": round(sum(session_lengths) / len(session_lengths), 2) if session_lengths else 0,
        "conversation_frequency_7d": len([c for c in conversations if c.updated_at >= week]),
        "average_conversations_per_user": round(len(conversations) / max(1, len(users)), 3),
        "total_conversations": len(conversations),
        "total_messages": messages_count,
        "feedback_submission_rate": feedback_rate,
        "feedback_total": len(feedback_rows),
        "feature_usage": dict(feature_counts),
        "event_counts": dict(event_counts),
        "failed_logins": sum(1 for e in events if e.event_type == "login_failed"),
        "failed_logins_24h": sum(1 for e in day_activity if e.event_type == "login_failed"),
        "common_errors": dict(errors),
        "registrations_by_day": dict(sorted(registrations_by_day.items())[-14:]),
        "logins_by_day": dict(sorted(logins_by_day.items())[-14:]),
        "daily_auth_events": dict(sorted(Counter(e.timestamp.date().isoformat() for e in day_activity).items())),
        "avg_duration_from_events": round(sum(durations) / len(durations), 2) if durations else 0,
        "job_counts": dict(Counter(j.status for j in jobs)),
    }
