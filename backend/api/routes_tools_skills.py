"""Tool manager and skill library endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.activity.service import log_activity
from backend.api.schemas import SkillAction, SkillCreate, SkillExecute, SkillVersionCreate, ToolPreferenceUpdate
from backend.db import get_db
from backend.deps import AuthContext, get_auth, verify_csrf
from backend.models import Skill, ToolRegistry, UserToolPreference
from backend.skills.service import (
    activate_skill,
    add_skill_version,
    create_skill,
    disable_skill,
    execute_skill,
    rollback_skill,
    skill_out,
    test_skill_version,
)
from backend.tools.builtins import json_safe
from backend.tools.service import execute_tool, has_permission, tool_allowed_for_user, tool_out

router = APIRouter(prefix="/api", tags=["tools and skills"], dependencies=[Depends(verify_csrf)])


class ToolExecute(BaseModel):
    tool: str
    arguments: dict = {}


@router.get("/tools")
def list_tools(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    prefs = {p.tool_name: p.enabled for p in db.query(UserToolPreference).filter_by(user_id=auth.user.id).all()}
    tools = []
    for tool in db.query(ToolRegistry).order_by(ToolRegistry.name.asc()).all():
        allowed, reason = tool_allowed_for_user(db, auth.user, tool)
        item = tool_out(tool)
        item["user_enabled"] = prefs.get(tool.name, True)
        item["allowed"] = allowed
        item["blocked_reason"] = reason
        item["permission_checks"] = {p: has_permission(db, auth.user, p) for p in (tool.required_permissions or [])}
        tools.append(item)
    return {"tools": tools}


@router.post("/tools/{tool_name}/preference")
def set_tool_preference(tool_name: str, body: ToolPreferenceUpdate, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    tool = db.query(ToolRegistry).filter_by(name=tool_name).first()
    if not tool:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Tool not found."})
    pref = db.query(UserToolPreference).filter_by(user_id=auth.user.id, tool_name=tool_name).first()
    if not pref:
        pref = UserToolPreference(user_id=auth.user.id, tool_name=tool_name, enabled=body.enabled)
        db.add(pref)
    else:
        pref.enabled = body.enabled
    log_activity(db, auth.user.id, "tool_preference_updated", {"tool": tool_name, "enabled": body.enabled})
    db.commit()
    return {"ok": True, "tool": tool_name, "enabled": body.enabled}


@router.post("/tools/execute")
def run_tool(body: ToolExecute, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    try:
        result = execute_tool(db, auth.user, body.tool, json_safe(body.arguments))
    except PermissionError as exc:
        log_activity(db, auth.user.id, "tool_blocked", {"tool": body.tool, "reason": str(exc)[:300]})
        db.commit()
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_arguments", "message": str(exc)})
    log_activity(db, auth.user.id, "tool_executed", {"tool": body.tool, "status": result.get("status")})
    db.commit()
    return result


@router.get("/skills")
def list_skills(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    skills = db.query(Skill).filter((Skill.user_id == auth.user.id) | (Skill.user_id.is_(None))).order_by(Skill.name.asc()).all()
    return {"skills": [skill_out(db, s) for s in skills]}


@router.post("/skills", status_code=201)
def new_skill(body: SkillCreate, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    try:
        skill = create_skill(db, auth.user, body.name, body.description, body.definition, body.test_cases, body.input_schema, body.output_schema)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_skill", "message": str(exc)})
    log_activity(db, auth.user.id, "skill_created", {"skill_id": skill.id, "name": skill.name})
    db.commit()
    return {"skill": skill_out(db, skill)}


def _owned_skill(db: Session, user_id: str, skill_id: str) -> Skill:
    skill = db.get(Skill, skill_id)
    if not skill or skill.user_id not in (None, user_id):
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Skill not found."})
    return skill


@router.post("/skills/{skill_id}/test")
def test_skill(skill_id: str, body: SkillAction | None = None, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    skill = _owned_skill(db, auth.user.id, skill_id)
    try:
        result = test_skill_version(db, auth.user, skill, body.version if body else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "test_failed", "message": str(exc)})
    log_activity(db, auth.user.id, "skill_tested", {"skill_id": skill.id, "status": result.get("status"), "passed": result.get("passed"), "total": result.get("total")})
    db.commit()
    return {"test_results": result, "skill": skill_out(db, skill)}


@router.post("/skills/{skill_id}/activate")
def activate(skill_id: str, body: SkillAction | None = None, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    try:
        skill = activate_skill(db, auth.user, skill_id, body.version if body else None)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "activation_failed", "message": str(exc)})
    log_activity(db, auth.user.id, "skill_activated", {"skill_id": skill.id, "version": skill.current_version})
    db.commit()
    return {"skill": skill_out(db, skill)}


@router.post("/skills/{skill_id}/disable")
def disable(skill_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    try:
        skill = disable_skill(db, auth.user, skill_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": str(exc)})
    log_activity(db, auth.user.id, "skill_disabled", {"skill_id": skill.id})
    db.commit()
    return {"skill": skill_out(db, skill)}


@router.post("/skills/{skill_id}/rollback")
def rollback(skill_id: str, body: SkillAction, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    if body.version is None:
        raise HTTPException(status_code=400, detail={"code": "version_required", "message": "A target version is required."})
    try:
        skill = rollback_skill(db, auth.user, skill_id, body.version)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "rollback_failed", "message": str(exc)})
    log_activity(db, auth.user.id, "skill_rolled_back", {"skill_id": skill.id, "version": body.version})
    db.commit()
    return {"skill": skill_out(db, skill)}


@router.post("/skills/{skill_id}/versions", status_code=201)
def new_version(skill_id: str, body: SkillVersionCreate, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    try:
        sv = add_skill_version(db, auth.user, skill_id, body.definition, body.test_cases, body.input_schema)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_skill", "message": str(exc)})
    log_activity(db, auth.user.id, "skill_version_created", {"skill_id": skill_id, "version": sv.version})
    db.commit()
    return {"skill": skill_out(db, db.get(Skill, skill_id))}


@router.post("/skills/{skill_id}/execute")
def run_skill(skill_id: str, body: SkillExecute, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    try:
        result = execute_skill(db, auth.user, skill_id, body.input, body.version)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "skill_failed", "message": str(exc)})
    log_activity(db, auth.user.id, "skill_executed", {"skill_id": skill_id, "status": result.get("status")})
    db.commit()
    return result
