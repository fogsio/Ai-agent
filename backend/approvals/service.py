"""Approval decisions with permission checks, audit logs and controlled execution."""
from __future__ import annotations

from sqlalchemy.orm import Session

from backend.core.crypto import get_crypto
from backend.models import (
    ApprovalRequest,
    AuditLog,
    Experiment,
    ImprovementProposal,
    Task,
    ToolCall,
    User,
    utcnow,
)
from backend.tasks.service import add_task_event, task_out


def approval_out(db: Session, approval: ApprovalRequest) -> dict:
    task = db.get(Task, approval.task_id) if approval.task_id else None
    call = db.get(ToolCall, approval.tool_call_id) if approval.tool_call_id else None
    return {
        "id": approval.id, "user_id": approval.user_id, "task_id": approval.task_id,
        "target_type": approval.target_type, "target_id": approval.target_id, "action": approval.action,
        "reason": approval.reason, "permissions": approval.permissions or [],
        "expected_side_effects": approval.expected_side_effects, "risk": approval.risk,
        "status": approval.status, "created_at": approval.created_at.isoformat() + "Z",
        "expires_at": approval.expires_at.isoformat() + "Z" if approval.expires_at else None,
        "decided_at": approval.decided_at.isoformat() + "Z" if approval.decided_at else None,
        "decision_note": approval.decision_note,
        "tool": call.tool_name if call else None,
        "tool_arguments": get_crypto().decrypt(call.arguments_enc) if call and call.arguments_enc else None,
        "task": task_out(db, task) if task else None,
    }


def expire_stale_approvals(db: Session) -> int:
    now = utcnow()
    rows = db.query(ApprovalRequest).filter(ApprovalRequest.status == "pending", ApprovalRequest.expires_at.is_not(None), ApprovalRequest.expires_at < now).all()
    for approval in rows:
        approval.status = "expired"
        approval.decided_at = now
        approval.decision_note = "Expired before a decision."
        if approval.tool_call_id:
            call = db.get(ToolCall, approval.tool_call_id)
            if call and call.status == "awaiting_approval":
                call.status = "expired"
        if approval.task_id:
            task = db.get(Task, approval.task_id)
            if task and task.status == "awaiting_approval":
                task.status = "expired"
                task.error = "Approval expired."
                add_task_event(db, task, "approval_expired", "Approval request expired.")
    return len(rows)


def decide_approval(db: Session, approval: ApprovalRequest, approver: User, decision: str, note: str = "") -> dict:
    if decision not in {"approved", "rejected"}:
        raise ValueError("Decision must be approved or rejected")
    if approval.status != "pending":
        raise ValueError(f"Approval is already {approval.status}")
    now = utcnow()
    if approval.expires_at and approval.expires_at < now:
        approval.status = "expired"
        approval.decided_at = now
        db.commit()
        raise ValueError("Approval request expired")
    is_admin = approver.role == "admin"
    if approval.target_type == "tool":
        if approver.id != approval.user_id and not is_admin:
            raise PermissionError("Only the requesting user or an administrator can decide this approval.")
    elif approval.target_type in {"model_promotion", "improvement", "experiment_promotion"}:
        if not is_admin:
            raise PermissionError("Only an administrator can decide model or improvement approvals.")
    elif approver.id != approval.user_id and not is_admin:
        raise PermissionError("Not allowed to decide this approval")

    approval.status = decision
    approval.decided_at = now
    approval.decided_by = approver.id
    approval.decision_note = note[:2000]
    db.flush()

    result: dict = {"approval_id": approval.id, "status": decision}
    if decision == "rejected":
        if approval.tool_call_id:
            call = db.get(ToolCall, approval.tool_call_id)
            if call and call.status == "awaiting_approval":
                call.status = "rejected"
            task = db.get(Task, approval.task_id) if approval.task_id else None
            if task and task.status == "awaiting_approval":
                task.status = "failed"
                task.error = "The user rejected the approval request."
                add_task_event(db, task, "approval_rejected", note[:500])
        if approval.target_type == "model_promotion" and approval.target_id:
            from backend.models import ModelVersion

            model = db.get(ModelVersion, approval.target_id)
            if model and model.approval_status == "pending":
                model.approval_status = "rejected"
        if approval.target_type == "improvement" and approval.target_id:
            proposal = db.get(ImprovementProposal, approval.target_id)
            if proposal:
                proposal.status = "rejected"
        result["execution"] = None
    else:
        if approval.target_type == "tool":
            from backend.tools.service import approve_tool_call

            result["execution"] = approve_tool_call(db, approval, approver)
            task = db.get(Task, approval.task_id) if approval.task_id else None
            if task:
                result["task"] = task_out(db, task, detailed=True)
        elif approval.target_type == "model_promotion" and approval.target_id:
            from backend.learning.model_service import promote_model

            try:
                model = promote_model(db, approval.target_id, approver.id, note=note)
                result["execution"] = {"promoted_model": model.version, "model_id": model.id}
                experiment_id = (model.evaluation_results or {}).get("experiment_id")
                proposal = db.query(ImprovementProposal).filter(ImprovementProposal.experiment_id == experiment_id).first() if experiment_id else None
                if proposal:
                    proposal.status = "deployed"
            except Exception as exc:
                approval.status = "pending"
                approval.decided_at = None
                approval.decided_by = None
                approval.decision_note = None
                db.commit()
                raise ValueError(f"Promotion failed: {exc}") from exc
        elif approval.target_type in {"improvement", "experiment_promotion"} and approval.target_id:
            proposal = db.get(ImprovementProposal, approval.target_id)
            if proposal:
                proposal.status = "approved"
            result["execution"] = {"status": "approved_for_sandbox_work_only", "note": "No production code, permission or weight is changed by this approval."}
    db.add(AuditLog(actor_id=approver.id, action=f"approval.{decision}", target_type=approval.target_type, target_id=approval.target_id or approval.id, details={"approval_id": approval.id, "note": note[:300]}))
    db.commit()
    return result
