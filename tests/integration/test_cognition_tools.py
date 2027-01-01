"""Cognition, memory, experience learning, tool permissions, approvals, tasks, skills and unlimited usage."""
from __future__ import annotations

from backend.core.config import get_settings
from backend.db import SessionLocal
from backend.models import PermissionGrant, Skill, User
from tests.conftest import ApiUser


def _approval_for(user: ApiUser, approval_id: str) -> dict:
    rows = user.get("/api/approvals").json()["approvals"]
    return next(a for a in rows if a["id"] == approval_id)


def test_calculator_creates_structured_plan_and_completed_task():
    user = ApiUser.register("calc")
    conv = user.new_conversation()
    result = user.chat("calculate 12 + 7 * 3", conv)
    assistant = result["assistant_message"]
    assert "33" in assistant["content"]
    details = assistant["details"]
    assert details["intent"] == "calculate" and details["tool"] == "calculator"
    assert details["status"] == "completed" and details["style"] == "concise"
    assert details["confidence"] > 0.9
    kinds = [step["action"] for step in details["plan"]["steps"]]
    assert kinds[:2] == ["interpret", "retrieve_memory"]
    assert "execute_tool" in kinds
    task = user.get(f"/api/tasks/{result['task_id']}").json()["task"]
    assert task["status"] == "completed" and task["progress"] == 1.0
    assert any(e["event_type"] == "tool_completed" for e in task["events"])
    # Other deterministic built-ins are real, not mocked.
    assert user.post("/api/tools/execute", json={"tool": "data_analyze", "arguments": {"numbers": [1, 2, 3, 4]}}).json()["result"]["mean"] == 2.5
    report = user.post("/api/tools/execute", json={"tool": "report_generate", "arguments": {"title": "Demo", "sections": ["One", "Two"]}}).json()
    assert report["result"]["markdown"].startswith("# Demo")


def test_memory_learning_is_immediate_editable_versioned_and_deletable():
    user = ApiUser.register("memory")
    saved = user.chat("remember that my favorite editor is Vim")
    assert saved["assistant_message"]["details"]["status"] == "completed"
    recalled = user.chat("search my memory about favorite editor")
    assert "Vim" in recalled["assistant_message"]["content"]
    memories = user.get("/api/memories").json()["memories"]
    target = next(m for m in memories if "Vim" in m["content"])
    patched = user.patch(f"/api/memories/{target['id']}", json={"content": "My favorite editor is Neovim", "tags": ["editor"]})
    assert patched.status_code == 200 and patched.json()["version"] == 2
    versions = user.get(f"/api/memories/{target['id']}/versions").json()["versions"]
    assert len(versions) == 2 and any("Vim" in v["content"] for v in versions) and any("Neovim" in v["content"] for v in versions)
    assert "Neovim" in user.chat("what do you remember about my favorite editor")["assistant_message"]["content"]
    # Disabling memory blocks retrieval and assistant memory writes.
    assert user.patch("/api/users/me/preferences", json={"memory_enabled": False}).status_code == 200
    blocked = user.chat("remember that this must not be stored")
    assert blocked["assistant_message"]["details"]["status"] == "failed"
    assert "Personal memory is disabled" in blocked["assistant_message"]["content"]
    assert "Neovim" not in user.chat("search my memories about editor")["assistant_message"]["content"]
    assert user.patch("/api/users/me/preferences", json={"memory_enabled": True}).status_code == 200
    assert user.delete(f"/api/memories/{target['id']}").status_code == 200
    assert user.delete(f"/api/memories/{target['id']}").status_code == 404
    assert "Neovim" not in user.chat("search my memories about editor")["assistant_message"]["content"]
    # Explicit add via the Memory Center.
    added = user.post("/api/memories", json={"content": "The launch date is March 14", "memory_type": "project"})
    assert added.status_code == 201
    assert "March 14" in user.chat("search my memories about launch date")["assistant_message"]["content"]


def test_feedback_changes_future_behavior_and_consent_controls_learning_records():
    user = ApiUser.register("feedback")
    first = user.chat("calculate 2 + 2")
    assert first["assistant_message"]["details"]["style"] == "concise"
    cid, mid = first["conversation_id"], first["assistant_message"]["id"]
    fb = user.feedback(cid, mid, -1, correction="Prefer a detailed explanation with the total.")
    assert fb["style"] == "concise" and fb["learning_record_id"] is None  # no consent yet
    stats = {s["strategy"]: s for s in fb["style_stats"]}
    assert stats["concise"]["mean_success"] < 0.5 and stats["concise"]["trials"] == 1
    second = user.chat("calculate 3 + 3")
    # Bayesian experience learning selects the higher posterior mean strategy after the negative feedback.
    assert second["assistant_message"]["details"]["style"] == "detailed"
    assert "How this was produced" in second["assistant_message"]["content"]
    # A correction also becomes private procedural memory immediately (memory is enabled).
    corrected = user.chat("search my memories about correction")
    assert "Prefer a detailed explanation" in corrected["assistant_message"]["content"]

    assert user.post("/api/privacy/consent", json={"granted": True}).json()["consent"]["granted"] is True
    third = user.chat("calculate 8 + 8")
    assert third["assistant_message"]["details"]["style"] == "detailed"
    fb2 = user.feedback(third["conversation_id"], third["assistant_message"]["id"], 1)
    assert fb2["learning_consent"] is True and fb2["learning_record_id"]
    stats2 = {s["strategy"]: s for s in fb2["style_stats"]}
    assert stats2["detailed"]["mean_success"] > 0.5 and stats2["detailed"]["trials"] == 1
    # Positive feedback reinforces detailed; no further switch.
    fourth = user.chat("calculate 9 + 9")
    assert fourth["assistant_message"]["details"]["style"] == "detailed"
    contributions = user.get("/api/privacy/contributions").json()["records"]
    record = next(r for r in contributions if r["id"] == fb2["learning_record_id"])
    assert record["review_status"] == "pending" and record["feedback_score"] == 1
    assert record["input"] == "calculate 8 + 8"
    # Consent withdrawal stops new records and marks existing pending records withdrawn.
    assert user.post("/api/privacy/consent", json={"granted": False}).status_code == 200
    fifth = user.chat("calculate 10 + 10")
    fb3 = user.feedback(fifth["conversation_id"], fifth["assistant_message"]["id"], 1)
    assert fb3["learning_consent"] is False and fb3["learning_record_id"] is None
    contributions = user.get("/api/privacy/contributions").json()["records"]
    record = next(r for r in contributions if r["id"] == fb2["learning_record_id"])
    assert record["review_status"] == "withdrawn" and record["consent_status"] == "withdrawn"


def test_tool_permissions_approval_autonomy_path_safety_and_emergency_stop(admin_user):
    user = ApiUser.register("tools")
    workspace = get_settings().workspace_dir / user.user["id"]
    # Level 2 (default): file write is prepared but not executed before approval.
    pending = user.chat("write file notes.txt with content hello approved world")
    assert pending["approval_required"] is True
    details = pending["assistant_message"]["details"]
    approval_id = details["approval_id"]
    assert approval_id and not (workspace / "notes.txt").exists()
    approval = _approval_for(user, approval_id)
    assert approval["status"] == "pending" and approval["tool"] == "file_write" and approval["tool_arguments"]
    assert approval["risk"] == "medium" and "files.write" in approval["permissions"] and approval["expected_side_effects"]
    decided = user.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approved", "note": "ok"})
    assert decided.status_code == 200, decided.text
    assert decided.json()["result"]["execution"]["status"] == "completed"
    assert (workspace / "notes.txt").read_text(encoding="utf-8") == "hello approved world"
    task = user.get(f"/api/tasks/{pending['task_id']}").json()["task"]
    assert task["status"] == "completed" and task["result"] and "notes.txt" in task["result"]

    # Level 3: bounded autonomous mode executes a medium-risk local tool without per-action approval.
    assert user.patch("/api/users/me/preferences", json={"autonomy_level": 3}).status_code == 200
    auto = user.chat("write file auto.txt with content bounded mode")
    assert auto["approval_required"] is False
    assert auto["assistant_message"]["details"]["status"] == "completed"
    assert (workspace / "auto.txt").read_text(encoding="utf-8") == "bounded mode"
    # Path traversal and disallowed extensions are rejected in the execution layer.
    escape = user.post("/api/tools/execute", json={"tool": "file_write", "arguments": {"path": "../../../escape.txt", "content": "x"}})
    assert escape.status_code == 200 and escape.json()["status"] == "failed"
    assert "workspace" in escape.json()["result"]["error"].lower()
    assert not (get_settings().data_dir / "escape.txt").exists()
    bad_ext = user.post("/api/tools/execute", json={"tool": "file_write", "arguments": {"path": "script.sh", "content": "rm -rf /"}})
    assert bad_ext.json()["status"] == "failed"
    # Read back only from the private workspace.
    read = user.chat("read notes.txt")
    assert "hello approved world" in read["assistant_message"]["content"]
    inspected = user.chat("inspect document notes.txt")
    assert "3 words" in inspected["assistant_message"]["content"]

    # Level 1 suggestion mode: even a low-risk tool needs explicit approval first.
    assert user.patch("/api/users/me/preferences", json={"autonomy_level": 1}).status_code == 200
    suggested = user.chat("calculate 2 + 2")
    assert suggested["approval_required"] is True
    reject = user.post(f"/api/approvals/{suggested['assistant_message']['details']['approval_id']}/decide", json={"decision": "rejected", "note": "not now"})
    assert reject.status_code == 200 and reject.json()["result"]["execution"] is None
    assert reject.json()["approval"]["status"] == "rejected"
    assert user.get(f"/api/tasks/{suggested['task_id']}").json()["task"]["status"] == "failed"

    # Per-user tool preference blocks execution.
    assert user.post("/api/tools/calculator/preference", json={"enabled": False}).status_code == 200
    blocked = user.post("/api/tools/execute", json={"tool": "calculator", "arguments": {"expression": "1 + 1"}})
    assert blocked.status_code == 403
    assert user.post("/api/tools/calculator/preference", json={"enabled": True}).status_code == 200

    # Administrator emergency stop is enforced in the execution layer, not only in prompts.
    assert user.patch("/api/users/me/preferences", json={"autonomy_level": 3}).status_code == 200
    assert admin_user.patch("/api/admin/system/controls", json={"key": "emergency_stop", "value": True}).status_code == 200
    stopped = user.post("/api/tools/execute", json={"tool": "calculator", "arguments": {"expression": "1 + 1"}})
    assert stopped.status_code == 403 and "Emergency stop" in stopped.json()["detail"]["message"]
    assert admin_user.patch("/api/admin/system/controls", json={"key": "emergency_stop", "value": False}).status_code == 200
    assert user.post("/api/tools/execute", json={"tool": "calculator", "arguments": {"expression": "1 + 1"}}).json()["result"]["result"] == 2


def test_task_cancellation_expires_the_pending_approval():
    user = ApiUser.register("cancel")
    pending = user.chat("write file cancel.txt with content never written")
    assert pending["approval_required"] is True
    approval_id = pending["assistant_message"]["details"]["approval_id"]
    task_id = pending["task_id"]
    cancelled = user.post(f"/api/tasks/{task_id}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["task"]["status"] == "cancelled"
    assert any(e["event_type"] == "cancelled" for e in cancelled.json()["task"]["events"])
    assert _approval_for(user, approval_id)["status"] == "expired"
    late = user.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approved"})
    assert late.status_code == 400
    assert not (get_settings().workspace_dir / user.user["id"] / "cancel.txt").exists()
    assert user.post(f"/api/tasks/{task_id}/cancel").status_code == 409
    # Manual task creation, detail and event history.
    manual = user.post("/api/tasks", json={"goal": "Prepare release notes", "steps": ["Collect changes", "Write summary"]})
    assert manual.status_code == 201
    detail = user.get(f"/api/tasks/{manual.json()['task']['id']}").json()["task"]
    assert len(detail["plan"]["steps"]) == 2 and detail["status"] == "pending"


def test_skill_library_testing_activation_versioning_rollback_and_permission_boundary():
    user = ApiUser.register("skills")
    skills = user.get("/api/skills").json()["skills"]
    calc_skill = next(s for s in skills if s["name"] == "calculate_expression")
    tested = user.post(f"/api/skills/{calc_skill['id']}/test")
    assert tested.status_code == 200, tested.text
    assert tested.json()["test_results"]["status"] == "passed"
    executed = user.post(f"/api/skills/{calc_skill['id']}/execute", json={"input": "6 * 7"})
    assert executed.status_code == 200 and executed.json()["status"] == "completed"
    assert executed.json()["result"]["result"] == 42
    stats_skill = next(s for s in skills if s["name"] == "summarize_numbers")
    assert user.post(f"/api/skills/{stats_skill['id']}/execute", json={"input": [1, 2, 3, 4]}).json()["result"]["mean"] == 2.5

    definition = {"workflow": [{"tool": "calculator", "arguments": {"expression": "$input"}}], "triggers": ["add ten"]}
    created = user.post("/api/skills", json={
        "name": "add_ten", "description": "Add ten to an expression result.", "definition": definition,
        "test_cases": [{"input": "10 + 5", "expect": {"result": 15}}],
    })
    assert created.status_code == 201, created.text
    skill = created.json()["skill"]
    sid = skill["id"]
    assert skill["enabled"] is False and skill["approved"] is False
    assert "tools.calculator" in skill["versions"][0]["required_permissions"]
    # Untested, disabled skill cannot be executed or activated.
    assert user.post(f"/api/skills/{sid}/execute", json={"input": "1 + 1"}).status_code == 403
    assert user.post(f"/api/skills/{sid}/activate", json={}).status_code == 400
    result = user.post(f"/api/skills/{sid}/test").json()["test_results"]
    assert result["status"] == "passed" and result["passed"] == 1 and result["total"] == 1
    # Tested but still not active until explicitly activated.
    assert user.post(f"/api/skills/{sid}/execute", json={"input": "1 + 1"}).status_code == 403
    activated = user.post(f"/api/skills/{sid}/activate", json={})
    assert activated.status_code == 200 and activated.json()["skill"]["enabled"] is True
    assert user.post(f"/api/skills/{sid}/execute", json={"input": "5 + 5"}).json()["result"]["result"] == 10
    # Version 2 must be tested and activated separately; rollback to version 1 restores the old workflow.
    v2 = user.post(f"/api/skills/{sid}/versions", json={
        "definition": {"workflow": [{"tool": "calculator", "arguments": {"expression": "$input"}}], "triggers": ["multiply"]},
        "test_cases": [{"input": "2 * 3", "expect": {"result": 6}}],
    })
    assert v2.status_code == 201 and v2.json()["skill"]["current_version"] == 1
    assert user.post(f"/api/skills/{sid}/execute", json={"input": "2 * 3", "version": 2}).status_code == 400
    assert user.post(f"/api/skills/{sid}/test", json={"version": 2}).json()["test_results"]["status"] == "passed"
    assert user.post(f"/api/skills/{sid}/activate", json={"version": 2}).json()["skill"]["current_version"] == 2
    assert user.post(f"/api/skills/{sid}/execute", json={"input": "2 * 3"}).json()["result"]["result"] == 6
    rolled = user.post(f"/api/skills/{sid}/rollback", json={"version": 1})
    assert rolled.status_code == 200 and rolled.json()["skill"]["current_version"] == 1
    assert user.post(f"/api/skills/{sid}/execute", json={"input": "4 + 4"}).json()["result"]["result"] == 8
    assert user.post(f"/api/skills/{sid}/rollback", json={"version": 9}).status_code == 400
    assert user.post(f"/api/skills/{sid}/disable").json()["skill"]["enabled"] is False
    # Unknown tools are rejected when a skill is defined.
    bad = user.post("/api/skills", json={"name": "shell", "definition": {"workflow": [{"tool": "shell", "arguments": {"cmd": "id"}}]}, "test_cases": []})
    assert bad.status_code == 400
    # A skill never grants permissions: after files.write is revoked, a file-writing skill cannot pass tests.
    db = SessionLocal()
    try:
        db.add(PermissionGrant(user_id=user.user["id"], permission="files.write", granted=False))
        db.commit()
    finally:
        db.close()
    restricted = user.post("/api/skills", json={
        "name": "write_note", "definition": {"workflow": [{"tool": "file_write", "arguments": {"path": "$path", "content": "$content"}}]},
        "test_cases": [{"input": {"path": "a.txt", "content": "hello"}, "expect": {"bytes_written": 5}}],
    })
    rid = restricted.json()["skill"]["id"]
    restricted_test = user.post(f"/api/skills/{rid}/test").json()["test_results"]
    assert restricted_test["status"] == "failed" and restricted_test["cases"][0]["passed"] is False
    assert "files.write" in restricted_test["cases"][0]["error"] or "permission" in restricted_test["cases"][0]["error"].lower()
    assert user.post(f"/api/skills/{rid}/activate", json={}).status_code == 400
    db = SessionLocal()
    try:
        assert db.query(PermissionGrant).filter_by(user_id=user.user["id"], permission="files.write").one().granted is False
    finally:
        db.close()
    # Another user's private skill is invisible and cannot be executed.
    other = ApiUser.register("skills-other")
    assert all(s["id"] != sid for s in other.get("/api/skills").json()["skills"])
    assert other.post(f"/api/skills/{sid}/execute", json={"input": "1 + 1"}).status_code == 403


def test_usage_has_no_artificial_message_or_hourly_quota():
    user = ApiUser.register("unlimited")
    conv = user.new_conversation()
    for i in range(15):
        result = user.chat(f"calculate {i} + {i}", conv)
        assert "The result" in result["assistant_message"]["content"]
    messages = user.get(f"/api/conversations/{conv}").json()["messages"]
    assert len(messages) == 30  # 15 user + 15 assistant messages, none blocked by a message quota
    policy = user.client.get("/api/meta/policy").json()
    assert policy["unlimited_usage"]["token_quotas"] is False
    assert policy["unlimited_usage"]["message_quotas"] is False
    assert policy["unlimited_usage"]["hourly_quotas"] is False
    assert policy["unlimited_usage"]["paid_credits_required"] is False
    dashboard = user.get("/api/users/dashboard").json()
    assert "No token, message or hourly quota" in dashboard["usage"]["note"]
    assert "token_quota" not in dashboard["stats"]
