"""Administrator-controlled system switches (no artificial usage quotas)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from backend.models import SystemControl, utcnow

DEFAULTS: dict[str, object] = {
    "training_paused": False,
    "task_execution_paused": False,
    "learning_enabled": True,
    "emergency_stop": False,
    "max_concurrent_inference": 2,
    "queue_limit": 100,
    "worker_timeout_seconds": 900,
}


def get_control(db: Session, key: str):
    row = db.get(SystemControl, key)
    if row is None:
        return DEFAULTS.get(key)
    value = row.value
    if isinstance(value, dict) and "value" in value:
        return value["value"]
    return value


def set_control(db: Session, key: str, value, updated_by: str | None = None) -> SystemControl:
    row = db.get(SystemControl, key)
    if row is None:
        row = SystemControl(key=key, value={"value": value}, updated_by=updated_by)
        db.add(row)
    else:
        row.value = {"value": value}
        row.updated_by = updated_by
        row.updated_at = utcnow()
    return row


SENSITIVE_CONTROL_KEYS = {"cloud_ai_api_key_enc"}


def all_controls(db: Session) -> dict:
    out = dict(DEFAULTS)
    for row in db.query(SystemControl).all():
        if row.key in SENSITIVE_CONTROL_KEYS:
            continue
        value = row.value
        out[row.key] = value.get("value") if isinstance(value, dict) and "value" in value else value
    return out
