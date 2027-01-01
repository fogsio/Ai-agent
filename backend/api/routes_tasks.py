"""Task manager and approval center endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.activity.service import log_activity
from backend.api.schemas import ApprovalDecision, TaskCreate
from backend.approvals.service import approval_out, decide_approval, expire_stale_approvals
from backend.db import get_db
from backend.deps import AuthContext, get_auth, verify_csrf
from backend.models import ApprovalRequest, Task, TaskEvent, ToolCall, utcnow
from backend.tasks.service import add_task_event, create_task, task_out

router = APIRouter(prefix="/api", tags=["tasks and approvals"], dependencies=[Depends(verify_csrf)])


def _own_task(db: Session, user_id: str, task_id: str) -> Task:
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == user_id).first()
    if not task:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Task not found."})
    return task


@router.get("/tasks")
def list_tasks(status: str | None = None, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    q = db.query(Task).filter(Task.user_id == auth.user.id)
    if status:
        q = q.filter(Task.status == status)
    rows = q.order_by(Task.updated_at.desc()).limit(200).all()
    return {"tasks": [task_out(db, t) for t in rows]}


@router.post("/tasks", status_code=201)
def new_task(body: TaskCreate, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    steps = []
    for i, text in enumerate(body.steps or [f"Review the goal: {body.goal}"], start=1):
        steps.append({"step": i, "action": "manual", "note": text, "status": "pending"})
    plan = {"goal": body.goal, "steps": steps, "requires_approval": False, "created_manually": True}
    task = create_task(db, auth.user.id, body.goal, plan, status="pending")
    log_activity(db, auth.user.id, "task_created", {"task_id": task.id})
    db.commit()
    return {"task": task_out(db, task, detailed=True)}


@router.get("/tasks/{task_id}")
def task_detail(task_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    task = _own_task(db, auth.user.id, task_id)
    return {"task": task_out(db, task, detailed=True)}


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    task = _own_task(db, auth.user.id, task_id)
    if task.status in {"completed", "failed", "cancelled"}:
        raise HTTPException(status_code=409, detail={"code": "task_finished", "message": f"Task is already {task.status}."})
    now = utcnow()
    task.status = "cancelled"
    task.error = "Cancelled by the user."
    task.progress = 1.0
    for approval in db.query(ApprovalRequest).filter(ApprovalRequest.task_id == task.id, ApprovalRequest.status == "pending").all():
        approval.status = "expired"
        approval.decided_at = now
        approval.decision_note = "The user cancelled the related task."
    for call in db.query(ToolCall).filter(ToolCall.task_id == task.id, ToolCall.status == "awaiting_approval").all():
        call.status = "cancelled"
    add_task_event(db, task, "cancelled", "Cancelled by the user.")
    log_activity(db, auth.user.id, "task_cancelled", {"task_id": task.id})
    db.commit()
    return {"task": task_out(db, task, detailed=True)}


@router.get("/approvals")
def list_approvals(status: str | None = None, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    expire_stale_approvals(db)
    db.commit()
    q = db.query(ApprovalRequest).filter(ApprovalRequest.user_id == auth.user.id)
    if status:
        q = q.filter(ApprovalRequest.status == status)
    rows = q.order_by(ApprovalRequest.created_at.desc()).limit(200).all()
    return {"approvals": [approval_out(db, a) for a in rows]}


@router.post("/approvals/{approval_id}/decide")
def decide(approval_id: str, body: ApprovalDecision, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    approval = db.get(ApprovalRequest, approval_id)
    if not approval:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Approval request not found."})
    try:
        result = decide_approval(db, approval, auth.user, body.decision, body.note)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "approval_failed", "message": str(exc)})
    log_activity(db, auth.user.id, "approval_decided", {"approval_id": approval.id, "decision": body.decision, "target_type": approval.target_type})
    db.commit()
    return {"result": result, "approval": approval_out(db, approval)}
