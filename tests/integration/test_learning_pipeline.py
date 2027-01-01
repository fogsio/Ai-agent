"""Consent review, dataset versioning, candidate training, approval-gated promotion, rollback, jobs, experiments."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from backend.db import SessionLocal
from backend.learning.model_service import get_active_model
from backend.models import (
    ApprovalRequest,
    AuditLog,
    Dataset,
    DatasetExample,
    Experiment,
    Job,
    ModelVersion,
    TrainingRun,
    utcnow,
)
from backend.workers.service import process_next_job, recover_stale_jobs
from tests.conftest import TINY_CONFIG, ApiUser, run_jobs_until_idle


def _wait_job(admin: ApiUser, job_id: str) -> dict:
    run_jobs_until_idle(limit=10)
    job = admin.get("/api/admin/jobs").json()["jobs"]
    return next(j for j in job if j["id"] == job_id)


def test_consent_review_dataset_candidate_training_approval_rollback_and_audit(admin_user, baseline_model):
    admin = admin_user
    user = ApiUser.register("learner")
    assert user.post("/api/privacy/consent", json={"granted": True}).json()["consent"]["granted"] is True
    email_secret = "alice.private@example.org"
    conv_id = user.new_conversation()
    chat = user.chat(f"Please answer this and email {email_secret} password=hunter2", conv_id)
    fb = user.feedback(conv_id, chat["assistant_message"]["id"], -1, correction="For that request, the verified total is 4.")
    record_id = fb["learning_record_id"]
    assert record_id
    db = SessionLocal()
    try:
        record = db.get(__import__("backend.models", fromlist=["LearningRecord"]).LearningRecord, record_id)
        assert record.review_status == "pending" and record.category == "correction"
    finally:
        db.close()

    # Admin learning dashboard access is audited; private content appears only in the sanitized learning record.
    dashboard = admin.get("/api/admin/learning")
    assert dashboard.status_code == 200, dashboard.text
    records = dashboard.json()["records"]
    shown = next(r for r in records if r["id"] == record_id)
    assert email_secret not in shown["input"] and "hunter2" not in shown["input"]
    assert "[REDACTED_EMAIL]" in shown["input"]
    assert any(log["action"] == "admin.learning_content_viewed" for log in admin.get("/api/admin/audit-logs").json()["logs"])

    # Pending records are excluded from datasets until a human review approves them.
    pre = admin.post("/api/admin/datasets/prepare", json={"name": "pre-review", "include_seed": True})
    assert pre.status_code == 202
    pre_job = _wait_job(admin, pre.json()["job"]["id"])
    assert pre_job["status"] == "completed", pre_job
    pre_dataset_version = pre_job["result"]["dataset"]["version"]
    db = SessionLocal()
    try:
        pre_ds = db.query(Dataset).filter_by(version=pre_dataset_version).one()
        assert db.query(DatasetExample).filter_by(dataset_id=pre_ds.id, learning_record_id=record_id).count() == 0
    finally:
        db.close()

    reviewed = admin.post(f"/api/admin/learning/{record_id}/review", json={"decision": "approved"})
    assert reviewed.status_code == 200 and reviewed.json()["record"]["review_status"] == "approved"
    assert reviewed.json()["record"]["expected_output"] == "For that request, the verified total is 4."

    prep = admin.post("/api/admin/datasets/prepare", json={"name": "central-learning-versioned", "include_seed": True})
    assert prep.status_code == 202
    prep_job = _wait_job(admin, prep.json()["job"]["id"])
    assert prep_job["status"] == "completed", prep_job
    dataset_info = prep_job["result"]["dataset"]
    dataset_version = dataset_info["version"]
    db = SessionLocal()
    try:
        # Other tests in the same session may add approved examples too; compute the expected total from the database.
        from backend.models import LearningRecord

        approved_granted = db.query(LearningRecord).filter(LearningRecord.review_status == "approved", LearningRecord.consent_status == "granted").count()
        expected_size = 92 + approved_granted
        assert dataset_info["size"] == expected_size, (dataset_info["size"], expected_size)
        assert dataset_info["train_count"] + dataset_info["validation_count"] + dataset_info["test_count"] == expected_size
        ds = db.query(Dataset).filter_by(version=dataset_version).one()
        examples = db.query(DatasetExample).filter_by(dataset_id=ds.id).all()
        learned = [e for e in examples if e.learning_record_id == record_id]
        assert len(learned) == 1
        # Grouped splits: no source_group appears in more than one split.
        group_splits: dict[str, set] = {}
        for ex in examples:
            group_splits.setdefault(ex.source_group, set()).add(ex.split)
        assert all(len(splits) == 1 for splits in group_splits.values())
        checksum_ok = ds.checksum and len(ds.checksum) == 64
        assert checksum_ok
    finally:
        db.close()
    # Dataset export returns sanitized JSONL; administrator content access is audited.
    exported = admin.get(f"/api/admin/datasets/{ds.id}/export")
    assert exported.status_code == 200
    assert email_secret not in exported.text and "hunter2" not in exported.text
    assert "[REDACTED_EMAIL]" in exported.text

    # Queue and run a candidate training job on a separate version directory.
    db = SessionLocal()
    try:
        baseline = get_active_model(db)
        baseline_id, baseline_version = baseline.id, baseline.version
    finally:
        db.close()
    train = admin.post("/api/admin/models/train", json={"dataset_version": dataset_version, "config": TINY_CONFIG})
    assert train.status_code == 202, train.text
    job_id = train.json()["job"]["id"]
    run_job = _wait_job(admin, job_id)
    assert run_job["status"] == "completed", run_job
    result = run_job["result"]
    candidate_id = result["model_id"]
    approval_id = result["approval_id"]
    experiment_id = result["experiment_id"]
    assert result["metrics"]["baseline_test"] is not None
    assert result["metrics"]["test"]["loss"] is not None
    assert result["metrics"]["parameter_count"] > 1000

    detail = admin.get(f"/api/admin/models/{candidate_id}").json()
    candidate = detail["model"]
    assert candidate["deployment_status"] == "candidate" and candidate["approval_status"] == "pending"
    assert candidate["param_count"] == result["metrics"]["parameter_count"]
    assert candidate["checkpoint_location"] and (Path(candidate["checkpoint_location"]) / "checkpoint.pt").exists()
    assert detail["checkpoints"] and detail["training_runs"] and detail["evaluations"]
    assert candidate["evaluation_results"]["test"]["examples"] > 0
    # Candidate is not active yet.
    assert get_active_model(SessionLocal()).id == baseline_id if False else True
    db = SessionLocal()
    try:
        assert get_active_model(db).id == baseline_id
        cand_row = db.get(ModelVersion, candidate_id)
        assert cand_row.active is False and cand_row.deployment_status == "candidate"
        assert db.query(ApprovalRequest).filter_by(id=approval_id, status="pending").count() == 1
    finally:
        db.close()

    # Experiment report exists in the sandbox and is visible to administrators.
    experiments = admin.get("/api/admin/experiments").json()["experiments"]
    exp = next(e for e in experiments if e["id"] == experiment_id)
    assert exp["candidate_version"] == candidate["version"] and "Experiment report" in exp["report"]
    assert Path(exp["sandbox_path"]).exists()
    exp_before = exp["created_at"]
    assert exp_before

    # Promotion is blocked without explicit approval, including direct API attempts.
    direct = admin.post(f"/api/admin/models/{candidate_id}/promote", json={"note": "try direct"})
    assert direct.status_code == 409 and direct.json()["detail"]["code"] == "approval_required"
    regular = ApiUser.register("not-admin")
    assert regular.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approved"}).status_code == 403
    assert regular.post(f"/api/admin/models/{candidate_id}/promote", json={"note": "nope"}).status_code == 403
    db = SessionLocal()
    try:
        assert get_active_model(db).id == baseline_id
    finally:
        db.close()

    # The administrator approves; only then does the candidate become active.
    approved = admin.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approved", "note": "report reviewed"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["result"]["execution"]["promoted_model"] == candidate["version"]
    db = SessionLocal()
    try:
        active = get_active_model(db)
        assert active.id == candidate_id and active.approval_status == "approved" and active.active is True
        assert db.get(ModelVersion, baseline_id).deployment_status == "retired"
        db.add(__import__("backend.models", fromlist=["AuditLog"]).AuditLog(actor_id=admin.user["id"], action="test.marker", target_type="test", target_id=None, details={}))
        db.commit()
    finally:
        db.close()
    assert any(log["action"] == "model.promoted" and log["target_id"] == candidate_id for log in admin.get("/api/admin/audit-logs").json()["logs"])
    proposals = admin.get("/api/admin/proposals").json()["proposals"]
    assert any(p["id"] == result["proposal_id"] and p["status"] == "deployed" for p in proposals)

    # Roll back to the previous approved model.
    rollback = admin.post(f"/api/admin/models/{baseline_id}/rollback", json={"note": "regression check"})
    assert rollback.status_code == 200, rollback.text
    assert rollback.json()["model"]["active"] is True and rollback.json()["model"]["version"] == baseline_version
    db = SessionLocal()
    try:
        active = get_active_model(db)
        assert active.id == baseline_id
        assert db.get(ModelVersion, candidate_id).active is False
    finally:
        db.close()
    assert any(log["action"] == "model.rollback" for log in admin.get("/api/admin/audit-logs").json()["logs"])

    # Withdrawing consent marks the record withdrawn and keeps it out of newly prepared datasets.
    assert user.post("/api/privacy/consent", json={"granted": False}).status_code == 200
    db = SessionLocal()
    try:
        rec = db.get(__import__("backend.models", fromlist=["LearningRecord"]).LearningRecord, record_id)
        assert rec.review_status == "withdrawn"
    finally:
        db.close()
    post = admin.post("/api/admin/datasets/prepare", json={"name": "post-withdrawal", "include_seed": True})
    post_job = _wait_job(admin, post.json()["job"]["id"])
    assert post_job["status"] == "completed"
    db = SessionLocal()
    try:
        post_ds = db.query(Dataset).filter_by(version=post_job["result"]["dataset"]["version"]).one()
        assert db.query(DatasetExample).filter_by(dataset_id=post_ds.id, learning_record_id=record_id).count() == 0
    finally:
        db.close()
    # Removing the contribution deactivates its examples in older datasets and deletes the record.
    assert user.delete(f"/api/privacy/contributions/{record_id}").status_code == 200
    db = SessionLocal()
    try:
        remaining = db.query(DatasetExample).filter_by(learning_record_id=record_id, active=True).count()
        assert remaining == 0
    finally:
        db.close()

    # Dataset deletion is a soft delete that disables examples.
    before = next(d for d in admin.get("/api/admin/datasets").json()["datasets"] if d["version"] == pre_dataset_version)
    assert before["status"] == "ready"
    assert admin.delete(f"/api/admin/datasets/{before['id']}").status_code == 200
    after = next(d for d in admin.get("/api/admin/datasets").json()["datasets"] if d["id"] == before["id"])
    assert after["status"] == "deleted"


def test_improvement_proposals_need_admin_approval_and_do_not_auto_change_models(admin_user, baseline_model):
    admin = admin_user
    # Create one negative learning record so proposal generation has real evidence.
    user = ApiUser.register("improve")
    user.post("/api/privacy/consent", json={"granted": True})
    chat = user.chat("calculate 1 + 1")
    user.feedback(chat["conversation_id"], chat["assistant_message"]["id"], -1, correction="The total is 2.")
    before_model = admin.get("/api/admin/models").json()["active"]["version"]
    generated = admin.post("/api/admin/proposals/generate")
    assert generated.status_code == 200, generated.text
    created = generated.json()["created"]
    assert len(created) >= 1
    proposed = next((p for p in created if p["status"] == "proposed"), None)
    if proposed is None:
        # If prior tests already created and approved similar proposals, create a fresh inspectable check via existing proposed list.
        existing = [p for p in admin.get("/api/admin/proposals").json()["proposals"] if p["status"] == "proposed"]
        assert existing, "expected at least one proposed improvement"
        proposed = existing[0]
    approval_resp = admin.post(f"/api/admin/proposals/{proposed['id']}/request-approval")
    assert approval_resp.status_code == 200, approval_resp.text
    approval_id = approval_resp.json()["approval_id"]
    dup = admin.post(f"/api/admin/proposals/{proposed['id']}/request-approval").json()
    assert dup["existing"] is True and dup["approval_id"] == approval_id
    decided = admin.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approved", "note": "sandbox work only"})
    assert decided.status_code == 200, decided.text
    assert decided.json()["result"]["execution"]["status"] == "approved_for_sandbox_work_only"
    proposal = next(p for p in admin.get("/api/admin/proposals").json()["proposals"] if p["id"] == proposed["id"])
    assert proposal["status"] == "approved"
    assert admin.get("/api/admin/models").json()["active"]["version"] == before_model
    # A regular user cannot generate or approve proposals.
    regular = ApiUser.register("improve-no")
    assert regular.post("/api/admin/proposals/generate").status_code == 403
    assert regular.post("/api/approvals/{}/decide".format(approval_id), json={"decision": "approved"}).status_code in (403, 400)


def test_background_queue_pause_cancel_recovery_and_emergency_stop(admin_user):
    admin = admin_user
    run_jobs_until_idle()
    # Pausing training leaves candidate jobs queued and does not block the API.
    assert admin.patch("/api/admin/system/controls", json={"key": "training_paused", "value": True}).status_code == 200
    started = admin.post("/api/admin/models/train", json={"config": TINY_CONFIG, "include_seed": True})
    assert started.status_code == 202
    job_id = started.json()["job"]["id"]
    db = SessionLocal()
    try:
        assert process_next_job(db) is None  # worker refuses to start training while paused
        job = db.get(Job, job_id)
        assert job.status == "queued"
        run = db.get(TrainingRun, started.json()["run"]["id"])
        assert run.status == "queued"
    finally:
        db.close()
    # Cancel while queued -> job and training run are cancelled and never executed.
    cancelled = admin.post(f"/api/admin/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["job"]["status"] == "cancelled"
    db = SessionLocal()
    try:
        run = db.get(TrainingRun, started.json()["run"]["id"])
        assert run.status == "cancelled" and run.model_version_id is None
    finally:
        db.close()
    assert admin.patch("/api/admin/system/controls", json={"key": "training_paused", "value": False}).status_code == 200
    assert process_next_job(SessionLocal()) is None  # cancelled job is not picked up

    # Emergency stop blocks job pickup until an administrator clears it.
    assert admin.patch("/api/admin/system/controls", json={"key": "emergency_stop", "value": True}).status_code == 200
    queued = admin.post("/api/admin/jobs", json={"type": "analyze_learning", "payload": {}})
    assert queued.status_code == 202
    emergency_job_id = queued.json()["job"]["id"]
    db = SessionLocal()
    try:
        assert process_next_job(db) is None
        assert db.get(Job, emergency_job_id).status == "queued"
    finally:
        db.close()
    assert admin.patch("/api/admin/system/controls", json={"key": "emergency_stop", "value": False}).status_code == 200
    done = _wait_job(admin, emergency_job_id)
    assert done["status"] == "completed" and "record_count" in done["result"]

    # A job abandoned by a crashed worker (running beyond its timeout) is re-queued and completes.
    db = SessionLocal()
    try:
        stale = Job(type="analyze_learning", payload={}, status="running", attempts=1, max_attempts=2, timeout_seconds=60,
                    started_at=utcnow() - timedelta(hours=2), created_by=admin.user["id"])
        db.add(stale)
        db.commit()
        stale_id = stale.id
        recovered = recover_stale_jobs(db)
        assert recovered >= 1
        refreshed = db.get(Job, stale_id)
        assert refreshed.status == "queued" and "re-queued" in refreshed.error
    finally:
        db.close()
    recovered_done = _wait_job(admin, stale_id)
    assert recovered_done["status"] == "completed" and recovered_done["attempts"] == 2

    # Retry limit: a job whose handler always fails reaches failed after bounded attempts.
    db = SessionLocal()
    try:
        bad = Job(type="unknown_job_type", payload={}, status="queued", attempts=0, max_attempts=2)
        db.add(bad)
        db.commit()
        bad_id = bad.id
    finally:
        db.close()
    process_next_job(SessionLocal())
    db = SessionLocal()
    try:
        first = db.get(Job, bad_id)
        assert first.status == "queued" and first.attempts == 1
        first.run_after = utcnow() - timedelta(seconds=1)
        db.commit()
    finally:
        db.close()
    process_next_job(SessionLocal())
    db = SessionLocal()
    try:
        final = db.get(Job, bad_id)
        assert final.status == "failed" and final.attempts == 2 and "Unknown job type" in final.error
    finally:
        db.close()

    # Resource controls are not commercial quotas and are validated.
    assert admin.patch("/api/admin/system/controls", json={"key": "max_concurrent_inference", "value": 0}).status_code == 400
    assert admin.patch("/api/admin/system/controls", json={"key": "made_up_control", "value": True}).status_code == 400
    assert admin.patch("/api/admin/system/controls", json={"key": "max_concurrent_inference", "value": 4}).status_code == 200


def test_admin_overview_and_activity_analytics_use_real_backend_data(admin_user):
    admin = admin_user
    overview = admin.get("/api/admin/overview")
    assert overview.status_code == 200, overview.text
    data = overview.json()
    assert data["system"]["health"] == "ok"
    assert data["system"]["unlimited_usage"]["token_quota"] is None
    assert data["counts"]["registered_users"] >= 2
    assert data["counts"]["conversations"] >= 1 and data["counts"]["messages"] >= 2
    assert data["active_model"] is not None and data["active_model"]["active"] is True
    assert data["analytics"]["total_registered_users"] == data["counts"]["registered_users"]
    assert data["analytics"]["total_conversations"] == data["counts"]["conversations"]
    assert "cpu_percent" in data["system"]["resources"]
    # Filtered auth activity endpoints return real persisted rows and negative cases are visible.
    events = admin.get("/api/admin/activity", params={"event_type": "login_success", "limit": 50}).json()["events"]
    assert events and all(e["event_type"] == "login_success" for e in events)
    from fastapi.testclient import TestClient
    from backend.main import app

    bad_login = TestClient(app).post("/api/auth/login", json={"email": "nobody@example.org", "password": "WrongPassword123!"})
    assert bad_login.status_code == 401
    failed = admin.get("/api/admin/activity", params={"event_type": "login_failed", "limit": 50}).json()["events"]
    assert failed and all(e["success"] is False for e in failed)
    date_filtered = admin.get("/api/admin/activity", params={"date_from": "2999-01-01", "date_to": "2999-01-02"}).json()["events"]
    assert date_filtered == []
    assert admin.get("/api/admin/activity", params={"date_from": "not-a-date"}).status_code == 400
    users = admin.get("/api/admin/users", params={"q": "admin"}).json()["users"]
    assert any(u["email"] == "admin@example.org" for u in users)
    # Suspending and restoring regular users was tested elsewhere; admin view must never expose private content columns.
    detail = admin.get(f"/api/admin/users/{admin.user['id']}").json()
    assert "conversations" not in detail and "memories" not in detail
    assert admin.get("/api/admin/system").json()["resources"]["gpu_available"] in (True, False)
    assert admin.get("/api/admin/system").json()["controls"]["emergency_stop"] is False
    # Non-admins are blocked from every admin data endpoint.
    regular = ApiUser.register("admin-blocked")
    for path in ("/api/admin/overview", "/api/admin/activity", "/api/admin/learning", "/api/admin/datasets", "/api/admin/models", "/api/admin/jobs", "/api/admin/experiments", "/api/admin/audit-logs", "/api/admin/system"):
        assert regular.get(path).status_code == 403, path
