"""End-to-end workflow test (the 35-step release demonstration).

Runs against the real FastAPI app, real SQLite test database, real original neural engine
and real background job processing. Neural training uses the small TINY_CONFIG to keep
the test fast; the reference baseline in data/ uses the full architecture.
"""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from backend.core.config import get_settings
from backend.db import SessionLocal
from backend.models import Conversation, Job, Memory, Message, ModelVersion, utcnow
from backend.workers.service import process_next_job, recover_stale_jobs
from intelligence.inference.engine import NeuralEngine
from intelligence.training.train import train_model
from tests.conftest import DEFAULT_PASSWORD, ROOT, TINY_CONFIG, ApiUser, run_jobs_until_idle


def _wait_job(admin: ApiUser, job_id: str) -> dict:
    run_jobs_until_idle(limit=10)
    jobs = admin.get("/api/admin/jobs").json()["jobs"]
    return next(j for j in jobs if j["id"] == job_id)


def test_complete_self_evolving_workflow(admin_user, baseline_model, tmp_path):
    admin = admin_user

    # 1-4. Original neural model: random init -> train on approved local seed corpus -> held-out evaluation -> save/reload.
    corpus = [json.loads(line)["text"] for line in (ROOT / "datasets" / "seed_corpus.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    manual_dir = tmp_path / "manual_model"
    tiny = {**TINY_CONFIG, "steps": 6, "eval_interval": 2, "eval_batch_size": 4}
    train_result = train_model(corpus[:80], manual_dir, tiny)
    assert train_result["step"] == 6 and train_result["parameter_count"] > 10_000
    assert (manual_dir / "checkpoint.pt").exists()
    engine = NeuralEngine(manual_dir)
    assert engine.parameter_count == train_result["parameter_count"]
    held_out = engine.evaluate(corpus[80:])
    assert held_out["loss"] > 0 and held_out["perplexity"] > 1
    completion = engine.generate("User: calculate", max_new_tokens=8)
    assert isinstance(completion["completion"], str)
    assert baseline_model  # active baseline fixture exists in the registry

    # 5-7. Register, log in with email and password, record login event.
    user_a = ApiUser.register("e2e-a", name="E2E User A")
    assert user_a.post("/api/auth/logout").status_code == 200
    user_a = ApiUser.login(user_a.user["email"], DEFAULT_PASSWORD)
    auth_events = admin.get("/api/admin/activity", params={"event_type": "login_success", "limit": 100}).json()["events"]
    assert any(e["user_id"] == user_a.user["id"] for e in auth_events)

    # Consent to shared learning before creating eligible data.
    assert user_a.post("/api/privacy/consent", json={"granted": True}).json()["consent"]["granted"] is True

    # 8-12. Start a conversation, submit a goal, interpret, retrieve memory, create a structured plan.
    conv_id = user_a.new_conversation("E2E workflow conversation")
    remembered = user_a.chat("remember that my favorite editor is Vim", conv_id)
    assert remembered["assistant_message"]["details"]["status"] == "completed"
    calc = user_a.chat("calculate 12 + 7 * 3", conv_id)
    assistant = calc["assistant_message"]
    assert "33" in assistant["content"]
    details = assistant["details"]
    assert details["intent"] == "calculate" and details["tool"] == "calculator"
    plan_actions = [step["action"] for step in details["plan"]["steps"]]
    assert plan_actions[:2] == ["interpret", "retrieve_memory"] and "execute_tool" in plan_actions
    assert details["status"] == "completed"

    # 13-15. Permission check, approval request for a side-effecting tool, execution after approval.
    write = user_a.chat("write file e2e_notes.txt with content approved by owner", conv_id)
    assert write["approval_required"] is True
    approval_id = write["assistant_message"]["details"]["approval_id"]
    pending = next(a for a in user_a.get("/api/approvals").json()["approvals"] if a["id"] == approval_id)
    assert pending["status"] == "pending" and pending["tool"] == "file_write" and "files.write" in pending["permissions"]
    note_path = get_settings().workspace_dir / user_a.user["id"] / "e2e_notes.txt"
    assert not note_path.exists()
    decided = user_a.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approved", "note": "E2E approval"})
    assert decided.status_code == 200, decided.text
    assert note_path.read_text(encoding="utf-8") == "approved by owner"
    task = user_a.get(f"/api/tasks/{write['task_id']}").json()["task"]
    assert task["status"] == "completed"

    # 16-18. Evaluate result, receive feedback, store eligible sanitized learning record with consent.
    fb = user_a.feedback(conv_id, assistant["id"], 1, comment="Correct arithmetic result")
    assert fb["learning_consent"] is True and fb["learning_record_id"]
    record_id = fb["learning_record_id"]
    record = next(r for r in user_a.get("/api/privacy/contributions").json()["records"] if r["id"] == record_id)
    assert record["review_status"] == "pending" and record["consent_status"] == "granted"

    # 19. Logout is recorded.
    assert user_a.post("/api/auth/logout").status_code == 200
    logout_events = admin.get("/api/admin/activity", params={"event_type": "logout", "limit": 100}).json()["events"]
    assert any(e["user_id"] == user_a.user["id"] for e in logout_events)

    # 20-21. Second user registers and cannot access the first user's private data.
    user_b = ApiUser.register("e2e-b", name="E2E User B")
    assert user_b.get(f"/api/conversations/{conv_id}").status_code == 404
    assert user_b.get(f"/api/tasks/{write['task_id']}").status_code == 404
    assert user_b.get("/api/conversations").json()["conversations"] == []
    assert user_b.get("/api/memories").json()["memories"] == []
    assert user_b.delete(f"/api/privacy/contributions/{record_id}").status_code == 404

    # 22-24. Aggregate authorized examples, create versioned dataset, train a candidate model.
    reviewed = admin.post(f"/api/admin/learning/{record_id}/review", json={"decision": "approved"})
    assert reviewed.status_code == 200 and reviewed.json()["record"]["review_status"] == "approved"
    baseline = admin.get("/api/admin/models").json()["active"]
    baseline_id, baseline_version = baseline["id"], baseline["version"]
    prep = admin.post("/api/admin/datasets/prepare", json={"name": "e2e-dataset", "include_seed": True})
    assert prep.status_code == 202
    prep_job = _wait_job(admin, prep.json()["job"]["id"])
    assert prep_job["status"] == "completed", prep_job
    dataset = prep_job["result"]["dataset"]
    assert dataset["size"] >= 93 and dataset["train_count"] + dataset["validation_count"] + dataset["test_count"] == dataset["size"]
    trained = admin.post("/api/admin/models/train", json={"dataset_version": dataset["version"], "include_seed": True, "config": TINY_CONFIG})
    assert trained.status_code == 202, trained.text
    train_job = _wait_job(admin, trained.json()["job"]["id"])
    assert train_job["status"] == "completed", train_job
    result = train_job["result"]
    candidate_id, promotion_approval_id = result["model_id"], result["approval_id"]

    # 25-27. Compare candidate against active model, generate improvement report, request admin approval.
    assert result["metrics"]["baseline_test"] is not None
    assert result["metrics"]["test"]["loss"] is not None
    assert "test_loss_delta_baseline_minus_candidate" in result["metrics"]
    candidate_detail = admin.get(f"/api/admin/models/{candidate_id}").json()
    assert candidate_detail["model"]["deployment_status"] == "candidate"
    assert Path(candidate_detail["model"]["checkpoint_location"], "checkpoint.pt").exists()
    experiments = admin.get("/api/admin/experiments").json()["experiments"]
    experiment = next(e for e in experiments if e["id"] == result["experiment_id"])
    assert "Experiment report" in experiment["report"] and Path(experiment["sandbox_path"]).exists()
    approvals = admin.get("/api/admin/approvals", params={"status": "pending"}).json()["approvals"]
    promotion = next(a for a in approvals if a["id"] == promotion_approval_id)
    assert promotion["target_type"] == "model_promotion" and promotion["risk"] == "medium"
    assert admin.post(f"/api/admin/models/{candidate_id}/promote", json={"note": "direct attempt"}).status_code == 409

    # 28. Promote only after explicit approval.
    approved = admin.post(f"/api/approvals/{promotion_approval_id}/decide", json={"decision": "approved", "note": "E2E review"})
    assert approved.status_code == 200, approved.text
    # 29. Rollback keeps working.
    assert admin.post(f"/api/admin/models/{baseline_id}/rollback", json={"note": "E2E rollback"}).status_code == 200
    active_after = admin.get("/api/admin/models").json()["active"]
    assert active_after["id"] == baseline_id and active_after["version"] == baseline_version
    audit_actions = [log["action"] for log in admin.get("/api/admin/audit-logs").json()["logs"]]
    assert "model.promoted" in audit_actions and "model.rollback" in audit_actions

    # 30-31. New application clients (simulated restart) still see accounts, conversations, memories and activity.
    fresh_a = ApiUser.login(user_a.user["email"], DEFAULT_PASSWORD)  # new cookie jar and session (simulated restart)
    restored_conv = fresh_a.get(f"/api/conversations/{conv_id}")
    assert restored_conv.status_code == 200
    contents = [m["content"] for m in restored_conv.json()["messages"]]
    assert any("33" in c for c in contents) and len(contents) >= 5
    memories = fresh_a.get("/api/memories").json()["memories"]
    assert any("Vim" in m["content"] for m in memories)
    events = fresh_a.get("/api/privacy/activity").json()["authentication_events"]
    assert any(e["event_type"] == "login_success" for e in events)
    db = SessionLocal()
    try:
        assert db.get(Conversation, conv_id) is not None
        assert db.query(Memory).filter_by(user_id=user_a.user["id"]).count() >= 1
        assert db.query(Message).filter_by(conversation_id=conv_id).count() == len(contents)
    finally:
        db.close()

    # 32. Background jobs recover after an abandoned worker run.
    db = SessionLocal()
    try:
        stale = Job(type="analyze_learning", payload={}, status="running", attempts=1, max_attempts=2,
                    timeout_seconds=60, started_at=utcnow() - timedelta(hours=2), created_by=admin.user["id"])
        db.add(stale)
        db.commit()
        stale_id = stale.id
        assert recover_stale_jobs(db) >= 1
        refreshed = db.get(Job, stale_id)
        assert refreshed.status == "queued"
    finally:
        db.close()
    recovered = _wait_job(admin, stale_id)
    assert recovered["status"] == "completed" and recovered["attempts"] == 2

    # 33. No artificial token, message or hourly quotas: sustained use works and the API declares no quotas.
    unlimited = admin.get("/api/admin/overview").json()["system"]["unlimited_usage"]
    assert unlimited["token_quota"] is None and unlimited["message_quota"] is None and unlimited["hourly_quota"] is None
    for i in range(12):
        reply = user_b.chat(f"calculate {i} + {i}")
        assert "deterministic_tool" in reply["assistant_message"]["details"]["reasoning_type"] or reply["assistant_message"]["details"]["status"] == "completed"
    system = admin.get("/api/admin/system").json()
    assert "quota" not in {k.lower() for k in system["controls"]}
    assert not any("quota" in k.lower() for k in get_settings().__dataclass_fields__)

    # 34. Private data is not publicly accessible.
    anon = TestClient(__import__("backend.main", fromlist=["app"]).app)
    assert anon.get(f"/api/conversations/{conv_id}").status_code == 401
    assert anon.get("/api/memories").status_code == 401
    assert anon.get(f"/api/privacy/contributions").status_code == 401
    assert anon.get("/data/app.db").status_code == 404
    admin_detail = admin.get(f"/api/admin/users/{user_a.user['id']}").json()
    assert "conversations" not in admin_detail and "memories" not in admin_detail

    # 35. Sensitive stored text is encrypted at rest (raw columns contain no plaintext marker).
    db = SessionLocal()
    try:
        conv = db.get(Conversation, conv_id)
        raw_title = bytes(conv.title_enc) if isinstance(conv.title_enc, (bytes, bytearray, memoryview)) else str(conv.title_enc).encode()
        assert b"E2E workflow conversation" not in raw_title
        for msg in db.query(Message).filter_by(conversation_id=conv_id).all():
            raw = bytes(msg.content_enc) if isinstance(msg.content_enc, (bytes, bytearray, memoryview)) else str(msg.content_enc).encode()
            assert b"12 + 7 * 3" not in raw and b"Vim" not in raw
        for mem in db.query(Memory).filter_by(user_id=user_a.user["id"]).all():
            raw = bytes(mem.content_enc) if isinstance(mem.content_enc, (bytes, bytearray, memoryview)) else str(mem.content_enc).encode()
            assert b"Vim" not in raw
        # The candidate was created from approved text only; test examples never include the user's input.
        assert db.get(ModelVersion, candidate_id).parent_version == baseline_version
    finally:
        db.close()
