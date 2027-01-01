"""Task creation, events and progress helpers."""
from __future__ import annotations

from sqlalchemy.orm import Session

from backend.core.crypto import get_crypto
from backend.models import Task, TaskEvent, utcnow


def create_task(db: Session, user_id: str, goal: str, plan: dict, *, conversation_id: str | None = None, status: str = "running") -> Task:
    task = Task(user_id=user_id, conversation_id=conversation_id, goal_enc=get_crypto().encrypt(goal), plan=plan, status=status, progress=0.0)
    db.add(task)
    db.flush()
    db.add(TaskEvent(task_id=task.id, event_type="created", detail="Task plan created."))
    return task


def add_task_event(db: Session, task: Task, event_type: str, detail: str = "") -> TaskEvent:
    event = TaskEvent(task_id=task.id, event_type=event_type, detail=detail[:2000])
    db.add(event)
    return event


def set_task_progress(db: Session, task: Task, progress: float, status: str | None = None) -> None:
    task.progress = round(max(0.0, min(1.0, progress)), 4)
    if status:
        task.status = status
    task.updated_at = utcnow()


def task_out(db: Session, task: Task, *, detailed: bool = False) -> dict:
    crypto = get_crypto()
    out = {
        "id": task.id, "conversation_id": task.conversation_id, "goal": crypto.decrypt(task.goal_enc),
        "plan": task.plan or {}, "status": task.status, "progress": task.progress,
        "error": task.error, "created_at": task.created_at.isoformat() + "Z", "updated_at": task.updated_at.isoformat() + "Z",
    }
    if detailed:
        out["result"] = crypto.decrypt(task.result_enc) if task.result_enc else None
        out["events"] = [
            {"id": e.id, "event_type": e.event_type, "detail": e.detail, "created_at": e.created_at.isoformat() + "Z"}
            for e in db.query(TaskEvent).filter(TaskEvent.task_id == task.id).order_by(TaskEvent.created_at.asc()).all()
        ]
    return out
