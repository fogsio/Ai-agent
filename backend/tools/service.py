"""Central tool registry and execution-layer permission enforcement."""
from __future__ import annotations

import json
import time
from datetime import timedelta

from sqlalchemy.orm import Session

from backend.core.controls import get_control
from backend.core.crypto import get_crypto
from backend.learning.service import record_experience
from backend.models import (
    ApprovalRequest,
    Task,
    ToolCall,
    ToolRegistry,
    User,
    UserToolPreference,
    utcnow,
)
from backend.tasks.service import add_task_event, set_task_progress, task_out, create_task
from backend.tools.builtins import BUILTIN_HANDLERS, json_safe

TOOL_DEFINITIONS = [
    {
        "name": "calculator", "version": "1.0.0", "risk": "low", "requires_approval": False,
        "description": "Evaluate a bounded arithmetic expression with numbers, + - * / % **, sqrt, abs and round.",
        "input_schema": {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"]},
        "output_schema": {"type": "object", "properties": {"result": {"type": "number"}}},
        "required_permissions": ["tools.calculator"], "timeout_seconds": 2, "side_effects": "none",
        "resource_limits": {"max_expression_length": 200}, "implementation": "tool_calculator",
    },
    {
        "name": "data_analyze", "version": "1.0.0", "risk": "low", "requires_approval": False,
        "description": "Compute count, sum, mean, median, min, max and sample standard deviation for numbers.",
        "input_schema": {"type": "object", "properties": {"numbers": {"type": "array", "items": {"type": "number"}}}, "required": ["numbers"]},
        "output_schema": {"type": "object"}, "required_permissions": ["tools.data_analyze"], "timeout_seconds": 5, "side_effects": "none",
        "resource_limits": {"max_values": 10000}, "implementation": "tool_data_analyze",
    },
    {
        "name": "memory_write", "version": "1.0.0", "risk": "low", "requires_approval": False,
        "description": "Save an explicit fact or preference to the current user's private encrypted memory.",
        "input_schema": {"type": "object", "properties": {"content": {"type": "string"}, "memory_type": {"type": "string"}}, "required": ["content"]},
        "output_schema": {"type": "object"}, "required_permissions": ["memory.write"], "timeout_seconds": 5,
        "side_effects": "Adds one private memory record for the current user only.", "resource_limits": {"max_chars": 4000}, "implementation": "tool_memory_write",
    },
    {
        "name": "memory_search", "version": "1.0.0", "risk": "low", "requires_approval": False,
        "description": "Search only the current user's memories using BM25 keyword ranking.",
        "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        "output_schema": {"type": "object"}, "required_permissions": ["memory.read"], "timeout_seconds": 5, "side_effects": "none",
        "resource_limits": {"max_results": 5}, "implementation": "tool_memory_search",
    },
    {
        "name": "knowledge_search", "version": "1.0.0", "risk": "low", "requires_approval": False,
        "description": "Search approved shared knowledge and the current user's knowledge records.",
        "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        "output_schema": {"type": "object"}, "required_permissions": ["knowledge.read"], "timeout_seconds": 5, "side_effects": "none",
        "resource_limits": {"max_results": 5}, "implementation": "tool_knowledge_search",
    },
    {
        "name": "file_read", "version": "1.0.0", "risk": "low", "requires_approval": False,
        "description": "Read a text file inside the current user's private workspace (100 KB limit, safe extensions only).",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        "output_schema": {"type": "object"}, "required_permissions": ["files.read"], "timeout_seconds": 5, "side_effects": "none",
        "resource_limits": {"max_bytes": 100000}, "implementation": "tool_file_read",
    },
    {
        "name": "document_inspect", "version": "1.0.0", "risk": "low", "requires_approval": False,
        "description": "Inspect a text file in the private workspace: size, line count, word count and a short preview.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        "output_schema": {"type": "object"}, "required_permissions": ["files.read"], "timeout_seconds": 5, "side_effects": "none",
        "resource_limits": {"max_bytes": 100000}, "implementation": "tool_document_inspect",
    },
    {
        "name": "file_write", "version": "1.0.0", "risk": "medium", "requires_approval": True,
        "description": "Write a text file (max 100 KB) inside the current user's private workspace. Requires approval unless bounded autonomy is enabled.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]},
        "output_schema": {"type": "object"}, "required_permissions": ["files.write"], "timeout_seconds": 10,
        "side_effects": "Creates or replaces a file in the current user's private workspace only.",
        "resource_limits": {"max_bytes": 100000, "allowed_suffixes": [".txt", ".md", ".json", ".csv", ".log"]}, "implementation": "tool_file_write",
    },
    {
        "name": "report_generate", "version": "1.0.0", "risk": "low", "requires_approval": False,
        "description": "Build a Markdown report from a title and a list of sections without writing to disk.",
        "input_schema": {"type": "object", "properties": {"title": {"type": "string"}, "sections": {"type": "array", "items": {"type": "string"}}}, "required": ["title", "sections"]},
        "output_schema": {"type": "object"}, "required_permissions": ["reports.generate"], "timeout_seconds": 5, "side_effects": "none",
        "resource_limits": {"max_sections": 30}, "implementation": "tool_report_generate",
    },
    {
        "name": "schedule_task", "version": "1.0.0", "risk": "low", "requires_approval": False,
        "description": "Create a pending task in the current user's task list for later review.",
        "input_schema": {"type": "object", "properties": {"goal": {"type": "string"}, "note": {"type": "string"}}, "required": ["goal"]},
        "output_schema": {"type": "object"}, "required_permissions": ["tasks.schedule"], "timeout_seconds": 5,
        "side_effects": "Adds one pending task owned by the current user.", "resource_limits": {"max_goal_chars": 2000}, "implementation": "tool_schedule_task",
    },
]

DEFAULT_USER_PERMISSIONS = {
    "tools.calculator", "tools.data_analyze", "memory.read", "memory.write", "knowledge.read",
    "files.read", "files.write", "reports.generate", "tasks.schedule",
}


def seed_tools(db: Session) -> None:
    for definition in TOOL_DEFINITIONS:
        existing = db.query(ToolRegistry).filter_by(name=definition["name"]).first()
        if existing:
            # Keep administrator enable/disable state, refresh metadata.
            for key in ("description", "version", "risk", "requires_approval", "side_effects", "implementation"):
                setattr(existing, key, definition[key])
            existing.input_schema = definition["input_schema"]
            existing.output_schema = definition["output_schema"]
            existing.required_permissions = definition["required_permissions"]
            existing.timeout_seconds = definition["timeout_seconds"]
            existing.resource_limits = definition["resource_limits"]
            existing.builtin = True
        else:
            db.add(ToolRegistry(**definition, enabled=True, builtin=True, retry_policy={"max_retries": 0}))
    db.commit()


def tool_out(tool: ToolRegistry) -> dict:
    return {
        "name": tool.name, "description": tool.description, "version": tool.version,
        "input_schema": tool.input_schema, "output_schema": tool.output_schema,
        "required_permissions": tool.required_permissions, "risk": tool.risk,
        "timeout_seconds": tool.timeout_seconds, "retry_policy": tool.retry_policy,
        "resource_limits": tool.resource_limits, "side_effects": tool.side_effects,
        "requires_approval": tool.requires_approval, "enabled": tool.enabled, "builtin": tool.builtin,
        "implementation": tool.implementation,
    }


def has_permission(db: Session, user: User, permission: str) -> bool:
    if user.role == "admin":
        return True
    from backend.models import PermissionGrant

    grant = db.query(PermissionGrant).filter_by(user_id=user.id, permission=permission).first()
    if grant is not None:
        return bool(grant.granted)
    return permission in DEFAULT_USER_PERMISSIONS


def tool_allowed_for_user(db: Session, user: User, tool: ToolRegistry) -> tuple[bool, str]:
    if not tool.enabled:
        return False, "This tool is disabled by the administrator."
    pref = db.query(UserToolPreference).filter_by(user_id=user.id, tool_name=tool.name).first()
    if pref is not None and not pref.enabled:
        return False, "You disabled this tool."
    for permission in tool.required_permissions or []:
        if not has_permission(db, user, permission):
            return False, f"Missing permission: {permission}"
    return True, ""


def _needs_approval(user: User, tool: ToolRegistry) -> bool:
    level = int(user.preferences.get("autonomy_level", 2))
    if level <= 1:
        return True  # Suggestion mode: nothing executes without explicit approval.
    if not tool.requires_approval and tool.risk == "low":
        return False
    if level == 2:
        return True
    return tool.risk == "high"  # Level 3 bounded autonomy: medium tools run, high-risk tools still need approval.


def _user_controls(db: Session, task: Task | None) -> tuple[bool, str]:
    if get_control(db, "emergency_stop"):
        return False, "Emergency stop is active. Tool execution is blocked."
    if get_control(db, "task_execution_paused"):
        return False, "Task execution is paused by the administrator."
    return True, ""


def execute_tool(
    db: Session,
    user: User,
    tool_name: str,
    args: dict,
    *,
    task: Task | None = None,
    conversation_id: str | None = None,
) -> dict:
    """The single execution path for all tools. Enforces global state, permissions and approvals."""
    tool = db.query(ToolRegistry).filter_by(name=tool_name).first()
    if not tool:
        raise PermissionError(f"Unknown tool: {tool_name}")
    allowed, reason = tool_allowed_for_user(db, user, tool)
    if not allowed:
        raise PermissionError(reason)
    task_ok, control_reason = _user_controls(db, task)
    if not task_ok:
        raise PermissionError(control_reason)
    # Validate required arguments before creating an approval or executing.
    for required in (tool.input_schema or {}).get("required", []):
        if required not in args or args[required] in (None, ""):
            raise ValueError(f"Missing required argument: {required}")

    if task is None:
        task = create_task(
            db, user.id, f"Run tool: {tool_name}",
            {"goal": f"Run {tool_name}", "steps": [{"step": 1, "action": tool_name, "tool": tool_name, "arguments": args}], "requires_approval": _needs_approval(user, tool)},
            conversation_id=conversation_id, status="running",
        )
    crypto = get_crypto()
    call = ToolCall(
        user_id=user.id, task_id=task.id, tool_name=tool_name,
        arguments_enc=crypto.encrypt(json.dumps(json_safe(args))), status="pending",
        requires_approval=_needs_approval(user, tool),
    )
    db.add(call)
    db.flush()

    if call.requires_approval:
        level = int(user.preferences.get("autonomy_level", 2))
        approval = ApprovalRequest(
            user_id=user.id, task_id=task.id, tool_call_id=call.id, target_type="tool",
            target_id=tool.name, action=f"Run tool '{tool.name}'",
            reason=("Suggestion mode requires approval for every action." if level <= 1 else f"Tool '{tool.name}' has side effects or risk '{tool.risk}'."),
            permissions=tool.required_permissions or [], expected_side_effects=tool.side_effects, risk=tool.risk,
            expires_at=utcnow() + timedelta(hours=1),
        )
        db.add(approval)
        db.flush()
        call.approval_id = approval.id
        call.status = "awaiting_approval"
        task.status = "awaiting_approval"
        set_task_progress(db, task, 0.5, "awaiting_approval")
        add_task_event(db, task, "approval_requested", f"Approval needed for {tool.name}: {approval.id}")
        db.commit()
        return {
            "status": "awaiting_approval", "tool": tool.name, "approval_id": approval.id,
            "tool_call_id": call.id, "task": task_out(db, task, detailed=True),
        }

    result = _run_call(db, user, tool, call, task, json_safe(args))
    return {"status": call.status, "tool": tool.name, "tool_call_id": call.id, "result": result, "task": task_out(db, task, detailed=True)}


def _run_call(db: Session, user: User, tool: ToolRegistry, call: ToolCall, task: Task | None, args: dict) -> dict:
    crypto = get_crypto()
    handler = BUILTIN_HANDLERS.get(tool.implementation)
    started = time.perf_counter()
    try:
        if handler is None:
            raise ValueError("Tool implementation is not available")
        result = json_safe(handler(db, user, args, {"task_id": task.id if task else None, "conversation_id": task.conversation_id if task else None}))
        if not isinstance(result, dict):
            result = {"value": result}
        elapsed = int((time.perf_counter() - started) * 1000)
        if elapsed > tool.timeout_seconds * 1000 + 250:
            raise TimeoutError("Tool exceeded its time limit")
        call.status = "completed"
        call.result_enc = crypto.encrypt(json.dumps(result))
        call.duration_ms = elapsed
        record_experience(db, user.id, f"tool:{tool.name}", "execute", 1.0)
        if task:
            task.result_enc = crypto.encrypt(json.dumps({"tool": tool.name, "result": result}))
            task.status = "completed"
            task.error = None
            set_task_progress(db, task, 1.0, "completed")
            add_task_event(db, task, "tool_completed", f"{tool.name} completed in {elapsed} ms")
        db.commit()
        return result
    except Exception as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        call.status = "failed"
        call.error = str(exc)[:2000]
        call.duration_ms = elapsed
        record_experience(db, user.id, f"tool:{tool.name}", "execute", 0.0)
        if task:
            task.status = "failed"
            task.error = str(exc)[:2000]
            set_task_progress(db, task, 1.0, "failed")
            add_task_event(db, task, "tool_failed", f"{tool.name} failed: {str(exc)[:500]}")
        db.commit()
        return {"error": str(exc)}


def approve_tool_call(db: Session, approval: ApprovalRequest, approver: User) -> dict:
    call = db.get(ToolCall, approval.tool_call_id) if approval.tool_call_id else None
    if not call or call.status != "awaiting_approval":
        return {"status": "noop", "message": "Tool call is no longer awaiting approval."}
    tool = db.query(ToolRegistry).filter_by(name=call.tool_name).first()
    task = db.get(Task, call.task_id) if call.task_id else None
    if not tool:
        call.status = "failed"
        call.error = "Tool no longer exists"
        db.commit()
        return {"status": "failed", "error": call.error}
    # Re-check permission at execution time so a later revocation is respected.
    call_owner = db.get(User, call.user_id)
    allowed, reason = tool_allowed_for_user(db, call_owner, tool)
    if not allowed:
        call.status = "failed"
        call.error = reason
        if task:
            task.status = "failed"
            task.error = reason
            add_task_event(db, task, "permission_revoked", reason)
        db.commit()
        return {"status": "failed", "error": reason}
    args = json.loads(get_crypto().decrypt(call.arguments_enc)) if call.arguments_enc else {}
    if task:
        task.status = "running"
        add_task_event(db, task, "approval_granted", f"Approved by {approver.email}")
    db.commit()
    result = _run_call(db, call_owner, tool, call, task, args)
    return {"status": call.status, "tool": call.tool_name, "tool_call_id": call.id, "result": result}
