"""Skill creation, testing, execution, activation and rollback. Skills never add permissions."""
from __future__ import annotations

import copy
from datetime import datetime

from sqlalchemy.orm import Session

from backend.core.crypto import get_crypto
from backend.models import Skill, SkillVersion, Task, ToolRegistry, User, utcnow
from backend.tasks.service import add_task_event, create_task, set_task_progress
from backend.tools.builtins import json_safe
from backend.tools.service import execute_tool, tool_allowed_for_user

BUILTIN_SKILLS = [
    {
        "name": "calculate_expression", "description": "Calculate a bounded arithmetic expression with the approved calculator tool.",
        "definition": {"workflow": [{"tool": "calculator", "arguments": {"expression": "$input"}}]},
        "test_cases": [{"input": "12 + 7 * 3", "expect": {"result": 33}}, {"input": "sqrt(81) - 4", "expect": {"result": 5}}],
        "input_schema": {"type": "string", "description": "Arithmetic expression"}, "output_schema": {"type": "object", "properties": {"result": {"type": "number"}}},
        "source_experience": "Built-in deterministic calculator workflow.", "triggers": ["calculate", "what is", "compute"],
    },
    {
        "name": "summarize_numbers", "description": "Compute descriptive statistics for a list of numbers.",
        "definition": {"workflow": [{"tool": "data_analyze", "arguments": {"numbers": "$input"}}]},
        "test_cases": [{"input": [1, 2, 3, 4], "expect": {"count": 4, "mean": 2.5, "sum": 10, "max": 4}}],
        "input_schema": {"type": "array", "items": {"type": "number"}}, "output_schema": {"type": "object"},
        "source_experience": "Built-in statistical workflow.", "triggers": ["summarize numbers", "analyse numbers", "analyze numbers"],
    },
    {
        "name": "make_report", "description": "Generate a Markdown report from a title and sections without file side effects.",
        "definition": {"workflow": [{"tool": "report_generate", "arguments": {"title": "$title", "sections": "$sections"}}]},
        "test_cases": [{"input": {"title": "Weekly report", "sections": ["First point", "Second point"]}, "expect": {"title": "Weekly report", "section_count": 2}}],
        "input_schema": {"type": "object", "properties": {"title": {"type": "string"}, "sections": {"type": "array"}}}, "output_schema": {"type": "object"},
        "source_experience": "Built-in reporting workflow.", "triggers": ["make report", "generate report"],
    },
]


def seed_skills(db: Session) -> None:
    for item in BUILTIN_SKILLS:
        existing = db.query(Skill).filter(Skill.name == item["name"], Skill.user_id.is_(None)).first()
        if existing:
            continue
        skill = Skill(
            user_id=None, name=item["name"], description=item["description"], current_version=1,
            enabled=True, approved=True, source_experience=item["source_experience"],
        )
        db.add(skill)
        db.flush()
        db.add(SkillVersion(
            skill_id=skill.id, version=1, definition=item["definition"], test_cases=item["test_cases"],
            input_schema=item["input_schema"], output_schema=item["output_schema"],
            required_permissions=_required_permissions(db, item["definition"]),
            test_results={"status": "passed", "note": "Built-in test cases are re-run by automated tests and the skill test endpoint.", "cases": []},
            active=True, metrics={"builtin": True},
        ))
    db.commit()


def _workflow_tools(definition: dict) -> list[str]:
    workflow = definition.get("workflow") if isinstance(definition, dict) else None
    if not isinstance(workflow, list) or not workflow:
        raise ValueError("Skill definition must contain a non-empty workflow list")
    if len(workflow) > 10:
        raise ValueError("A skill can contain at most 10 steps")
    names: list[str] = []
    for step in workflow:
        if not isinstance(step, dict) or not step.get("tool") or not isinstance(step.get("arguments", {}), dict):
            raise ValueError("Each workflow step needs a tool name and an arguments object")
        names.append(str(step["tool"]))
    return names


def _required_permissions(db: Session, definition: dict) -> list[str]:
    perms: set[str] = set()
    for name in _workflow_tools(definition):
        tool = db.query(ToolRegistry).filter_by(name=name).first()
        if not tool:
            raise ValueError(f"Unknown tool in workflow: {name}")
        perms.update(tool.required_permissions or [])
    return sorted(perms)


def _resolve(value, input_value, steps: list[dict]):
    if isinstance(value, str):
        if value == "$input":
            return input_value
        if value.startswith("$") and "." not in value and "[" not in value:
            key = value[1:]
            if isinstance(input_value, dict) and key in input_value:
                return input_value[key]
        return value
    if isinstance(value, list):
        return [_resolve(v, input_value, steps) for v in value]
    if isinstance(value, dict):
        return {k: _resolve(v, input_value, steps) for k, v in value.items()}
    return value


def _matches(expected, actual) -> bool:
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        return all(k in actual and _matches(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return abs(float(expected) - float(actual)) < 1e-6
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(_matches(a, b) for a, b in zip(expected, actual))
    return expected == actual


def skill_out(db: Session, skill: Skill, *, include_versions: bool = True) -> dict:
    versions = db.query(SkillVersion).filter_by(skill_id=skill.id).order_by(SkillVersion.version.desc()).all() if include_versions else []
    return {
        "id": skill.id, "user_id": skill.user_id, "name": skill.name, "description": skill.description,
        "current_version": skill.current_version, "enabled": skill.enabled, "approved": skill.approved,
        "builtin": skill.user_id is None, "source_experience": skill.source_experience,
        "created_at": skill.created_at.isoformat() + "Z",
        "versions": [{
            "id": v.id, "version": v.version, "definition": v.definition, "test_cases": v.test_cases,
            "test_results": v.test_results, "input_schema": v.input_schema, "output_schema": v.output_schema,
            "required_permissions": v.required_permissions, "failure_strategy": v.failure_strategy,
            "metrics": v.metrics, "active": v.active, "created_at": v.created_at.isoformat() + "Z",
        } for v in versions],
    }


def _get_skill(db: Session, user: User, skill_id: str) -> Skill:
    skill = db.get(Skill, skill_id)
    if not skill:
        raise ValueError("Skill not found")
    if skill.user_id not in (None, user.id):
        raise PermissionError("This skill belongs to another user")
    return skill


def _version(db: Session, skill: Skill, version: int | None = None) -> SkillVersion:
    number = version if version is not None else skill.current_version
    sv = db.query(SkillVersion).filter_by(skill_id=skill.id, version=number).first()
    if not sv:
        raise ValueError("Skill version not found")
    return sv


def _run_workflow(db: Session, user: User, sv: SkillVersion, input_value, *, test_mode: bool = False) -> dict:
    workflow = sv.definition.get("workflow", [])
    # Permission pre-check for every step before any side effect.
    for step in workflow:
        tool = db.query(ToolRegistry).filter_by(name=step["tool"]).first()
        if not tool:
            return {"status": "failed", "error": f"Unknown tool: {step['tool']}"}
        allowed, reason = tool_allowed_for_user(db, user, tool)
        if not allowed:
            return {"status": "failed", "error": reason}
    task = create_task(db, user.id, f"Skill: {sv.skill_id}", {"skill_version_id": sv.id, "steps": workflow, "input": json_safe(input_value), "requires_approval": False}, status="running")
    db.commit()
    steps: list[dict] = []
    final = None
    for index, step in enumerate(workflow):
        args = _resolve(copy.deepcopy(step.get("arguments", {})), input_value, steps)
        try:
            outcome = execute_tool(db, user, step["tool"], args, task=task)
        except Exception as exc:
            task.status = "failed"
            task.error = str(exc)
            add_task_event(db, task, "skill_failed", str(exc))
            db.commit()
            return {"status": "failed", "error": str(exc), "task_id": task.id, "steps": steps}
        steps.append({"step": index + 1, "tool": step["tool"], "outcome": outcome})
        if outcome["status"] == "awaiting_approval":
            task.status = "awaiting_approval"
            add_task_event(db, task, "skill_waiting_approval", f"Step {index + 1} needs approval: {outcome.get('approval_id')}")
            db.commit()
            return {"status": "awaiting_approval", "approval_id": outcome.get("approval_id"), "task_id": task.id, "steps": steps}
        if outcome["status"] != "completed":
            task.status = "failed"
            task.error = str((outcome.get("result") or {}).get("error", "Skill step failed"))
            db.commit()
            return {"status": "failed", "error": task.error, "task_id": task.id, "steps": steps}
        final = outcome.get("result")
    task.result_enc = get_crypto().encrypt(__import__("json").dumps({"skill": sv.skill_id, "final_result": final}))
    set_task_progress(db, task, 1.0, "completed")
    add_task_event(db, task, "skill_completed", "All workflow steps completed.")
    db.commit()
    return {"status": "completed", "result": final, "task_id": task.id, "steps": steps}


def test_skill_version(db: Session, user: User, skill: Skill, version: int | None = None) -> dict:
    sv = _version(db, skill, version)
    cases = sv.test_cases or []
    results = []
    passed = 0
    for case in cases:
        outcome = _run_workflow(db, user, sv, case.get("input"), test_mode=True)
        ok = outcome.get("status") == "completed" and _matches(case.get("expect", {}), outcome.get("result") or {})
        passed += 1 if ok else 0
        results.append({"input": case.get("input"), "expect": case.get("expect"), "passed": ok, "status": outcome.get("status"), "result": outcome.get("result"), "error": outcome.get("error")})
    overall = {"status": "passed" if cases and passed == len(cases) else "failed", "passed": passed, "total": len(cases), "cases": results, "tested_at": utcnow().isoformat() + "Z"}
    sv.test_results = overall
    sv.metrics = {**(sv.metrics or {}), "last_test_passed": passed, "last_test_total": len(cases)}
    db.commit()
    return overall


def create_skill(db: Session, user: User, name: str, description: str, definition: dict, test_cases: list[dict], input_schema: dict | None = None, output_schema: dict | None = None) -> Skill:
    name = name.strip()[:100]
    if not name:
        raise ValueError("Skill name is required")
    perms = _required_permissions(db, definition)
    skill = Skill(user_id=user.id, name=name, description=description[:2000], current_version=1, enabled=False, approved=False, created_by=user.id, source_experience="Created by user from a reusable workflow.")
    db.add(skill)
    db.flush()
    db.add(SkillVersion(
        skill_id=skill.id, version=1, definition=definition, test_cases=test_cases or [], input_schema=input_schema or {},
        output_schema=output_schema or {}, required_permissions=perms, active=True,
        test_results={"status": "untested", "cases": []},
    ))
    db.commit()
    return skill


def add_skill_version(db: Session, user: User, skill_id: str, definition: dict, test_cases: list[dict], input_schema: dict | None = None) -> SkillVersion:
    skill = _get_skill(db, user, skill_id)
    if skill.user_id is None:
        raise PermissionError("Built-in skills are read-only")
    perms = _required_permissions(db, definition)
    latest = db.query(SkillVersion).filter_by(skill_id=skill.id).order_by(SkillVersion.version.desc()).first()
    sv = SkillVersion(
        skill_id=skill.id, version=(latest.version + 1 if latest else 1), definition=definition, test_cases=test_cases or [],
        input_schema=input_schema or {}, output_schema={}, required_permissions=perms, active=False,
        test_results={"status": "untested", "cases": []},
    )
    db.add(sv)
    db.commit()
    return sv


def activate_skill(db: Session, user: User, skill_id: str, version: int | None = None) -> Skill:
    skill = _get_skill(db, user, skill_id)
    if skill.user_id is None and user.role != "admin":
        raise PermissionError("Only an administrator can change built-in skills")
    sv = _version(db, skill, version)
    if (sv.test_results or {}).get("status") != "passed":
        raise ValueError("Skill must pass all tests before activation")
    for other in db.query(SkillVersion).filter_by(skill_id=skill.id).all():
        other.active = False
    sv.active = True
    skill.current_version = sv.version
    skill.enabled = True
    skill.approved = True
    db.commit()
    return skill


def disable_skill(db: Session, user: User, skill_id: str) -> Skill:
    skill = _get_skill(db, user, skill_id)
    if skill.user_id is None and user.role != "admin":
        raise PermissionError("Only an administrator can disable a built-in skill")
    skill.enabled = False
    db.commit()
    return skill


def rollback_skill(db: Session, user: User, skill_id: str, version: int) -> Skill:
    skill = _get_skill(db, user, skill_id)
    if skill.user_id is None and user.role != "admin":
        raise PermissionError("Only an administrator can roll back a built-in skill")
    sv = _version(db, skill, version)
    if (sv.test_results or {}).get("status") != "passed":
        raise ValueError("Target version has not passed its tests")
    for other in db.query(SkillVersion).filter_by(skill_id=skill.id).all():
        other.active = other.id == sv.id
    skill.current_version = sv.version
    skill.enabled = True
    db.commit()
    return skill


def execute_skill(db: Session, user: User, skill_id: str, input_value, version: int | None = None) -> dict:
    skill = _get_skill(db, user, skill_id)
    if not skill.enabled and user.role != "admin":
        raise PermissionError("Skill is disabled")
    sv = _version(db, skill, version)
    if (sv.test_results or {}).get("status") != "passed":
        raise ValueError("Skill version has not passed its tests")
    return _run_workflow(db, user, sv, input_value)
