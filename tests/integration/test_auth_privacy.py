"""Authentication, login/logout events, CSRF, role enforcement, user isolation, exports, deletion and restart persistence."""
from __future__ import annotations

import json
import uuid

from fastapi.testclient import TestClient

from backend.core.crypto import decrypt_with_passphrase, get_crypto
from backend.db import SessionLocal
from backend.main import app
from backend.models import (
    ApprovalRequest,
    AuthenticationEvent,
    Conversation,
    LearningRecord,
    Memory,
    Message,
    User,
)
from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, DEFAULT_PASSWORD, ApiUser, unique_email


def _events(user_id: str) -> list[str]:
    db = SessionLocal()
    try:
        return [e.event_type for e in db.query(AuthenticationEvent).filter_by(user_id=user_id).order_by(AuthenticationEvent.timestamp.asc()).all()]
    finally:
        db.close()


def test_registration_email_verification_login_logout_events_and_csrf():
    email = unique_email("auth")
    client = TestClient(app)
    resp = client.post("/api/auth/register", json={"email": email, "password": DEFAULT_PASSWORD, "name": "Auth Tester"})
    assert resp.status_code == 201, resp.text
    data = resp.json()
    user_id = data["user"]["id"]
    assert data["user"]["role"] == "user"
    assert "httponly" in resp.headers.get("set-cookie", "").lower()
    csrf = data["csrf_token"]
    events = _events(user_id)
    for expected in ("account_created", "session_created", "login_success", "password_login"):
        assert expected in events

    me = client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["user"]["email"] == email
    # Verification token is provided only in non-production when SMTP is not configured.
    resent = client.post("/api/auth/resend-verification", headers={"X-CSRF-Token": csrf})
    assert resent.status_code == 200, resent.text
    token = resent.json().get("debug_token")
    assert token
    verified = client.post("/api/auth/verify-email", json={"token": token})
    assert verified.status_code == 200
    assert client.get("/api/auth/me").json()["user"]["email_verified"] is True
    assert "account_verified" in _events(user_id)

    # CSRF negative test: a cookie-authenticated state-changing request without the header is rejected.
    no_csrf = client.post("/api/conversations", json={})
    assert no_csrf.status_code == 403 and no_csrf.json()["detail"]["code"] == "csrf_failed"

    logout = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert logout.status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    events = _events(user_id)
    assert "logout" in events and "session_revoked" in events

    bad = client.post("/api/auth/login", json={"email": email, "password": "WrongPassword123!"})
    assert bad.status_code == 401 and bad.json()["detail"]["code"] == "invalid_credentials"
    assert "login_failed" in _events(user_id)
    good = client.post("/api/auth/login", json={"email": email, "password": DEFAULT_PASSWORD})
    assert good.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_google_sign_in_reports_missing_configuration_instead_of_faking():
    resp = TestClient(app).get("/api/auth/google/start", follow_redirects=False)
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "google_not_configured"
    assert TestClient(app).get("/api/auth/config").json()["google_enabled"] is False


def test_password_reset_revokes_sessions_and_password_change_requires_current_password():
    user = ApiUser.register("reset")
    old_client = user.client
    resp = old_client.post("/api/auth/forgot-password", json={"email": user.user["email"]})
    assert resp.status_code == 200
    token = resp.json()["debug_token"]
    new_password = "BrandNewPass456!"
    reset = old_client.post("/api/auth/reset-password", json={"token": token, "new_password": new_password})
    assert reset.status_code == 200, reset.text
    assert old_client.get("/api/auth/me").status_code == 401  # old session was revoked
    assert old_client.post("/api/auth/login", json={"email": user.user["email"], "password": user.password}).status_code == 401
    user = ApiUser.login(user.user["email"], new_password)
    events = _events(user.user["id"])
    assert "password_reset" in events and "session_revoked" in events
    bad_change = user.post("/api/auth/change-password", json={"current_password": "not-it", "new_password": "AnotherPass789!"})
    assert bad_change.status_code == 400
    good_change = user.post("/api/auth/change-password", json={"current_password": new_password, "new_password": "AnotherPass789!"})
    assert good_change.status_code == 200
    assert "password_changed" in _events(user.user["id"])


def test_role_escalation_is_blocked_and_admin_routes_require_admin():
    user = ApiUser.register("role")
    resp = user.patch("/api/users/me/preferences", json={"role": "admin", "autonomy_level": 2})
    assert resp.status_code == 200
    assert resp.json()["user"]["role"] == "user"  # extra role field is ignored
    assert user.get("/api/admin/overview").status_code == 403
    assert user.get("/api/admin/users").status_code == 403
    assert user.patch(f"/api/admin/users/{user.user['id']}/role", json={"role": "admin"}).status_code == 403
    me = user.get("/api/auth/me").json()["user"]
    assert me["role"] == "user"
    # A non-admin cannot make itself an administrator through preferences.
    assert user.client.post("/api/admin/jobs", headers={"X-CSRF-Token": user.csrf}, json={"type": "analyze_learning"}).status_code == 403


def test_private_data_isolation_between_two_users():
    alice = ApiUser.register("alice")
    bob = ApiUser.register("bob")
    conv_id = alice.new_conversation()
    secret = "FalconNine is my private project code"
    saved = alice.chat(f"remember that {secret}", conv_id)
    assert saved["assistant_message"]["details"]["status"] == "completed"
    memories = alice.get("/api/memories").json()["memories"]
    assert any(secret in m["content"] for m in memories)
    private_memory = next(m for m in memories if secret in m["content"])

    assert bob.get(f"/api/conversations/{conv_id}").status_code == 404
    assert bob.post(f"/api/conversations/{conv_id}/messages", json={"content": "hello"}).status_code == 404
    assert bob.post(f"/api/conversations/{conv_id}/feedback", json={"message_id": saved["assistant_message"]["id"], "score": 1}).status_code == 404
    assert bob.get("/api/conversations").json()["conversations"] == []
    assert all(secret not in m["content"] for m in bob.get("/api/memories").json()["memories"])
    assert bob.patch(f"/api/memories/{private_memory['id']}", json={"content": "changed"}).status_code == 404
    assert bob.delete(f"/api/memories/{private_memory['id']}").status_code == 404
    assert bob.get(f"/api/memories/{private_memory['id']}/versions").status_code == 404
    # Bob's memory retrieval cannot see Alice's memory.
    bob_reply = bob.chat(f"search my memories about {secret}")
    assert secret not in bob_reply["assistant_message"]["content"]
    # Bob cannot decide Alice's approval request either.
    approval_chat = alice.chat("write file bobtest.txt with content private text")
    assert approval_chat["approval_required"] is True
    approval_id = approval_chat["assistant_message"]["details"]["approval_id"]
    assert approval_id
    assert bob.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approved"}).status_code == 403
    assert [a for a in bob.get("/api/approvals").json()["approvals"] if a["id"] == approval_id] == []
    # Alice still has access and can approve her own request.
    alice_memories = alice.get("/api/memories").json()["memories"]
    assert any(secret in m["content"] for m in alice_memories)
    decided = alice.post(f"/api/approvals/{approval_id}/decide", json={"decision": "approved"})
    assert decided.status_code == 200, decided.text
    assert decided.json()["result"]["execution"]["status"] == "completed"


def test_encrypted_export_download_authorization_and_plaintext_storage_check():
    user = ApiUser.register("export")
    conv_id = user.new_conversation()
    user.chat("remember that my export marker is AmberRiver77", conv_id)
    chat = user.chat("calculate 6 * 7", conv_id)
    assert "42" in chat["assistant_message"]["content"]
    # Raw database rows must not store the private content in plaintext.
    db = SessionLocal()
    try:
        message = db.query(Message).filter_by(conversation_id=conv_id, role="user").order_by(Message.created_at.desc()).first()
        assert message is not None
        assert b"AmberRiver77" not in message.content_enc
        memory = db.query(Memory).filter_by(user_id=user.user["id"]).first()
        assert b"AmberRiver77" not in memory.content_enc
    finally:
        db.close()

    passphrase = "correct-horse-battery-staple"
    resp = user.post("/api/privacy/export", json={"passphrase": passphrase})
    assert resp.status_code == 200, resp.text
    export = resp.json()["export"]
    assert export["encryption_mode"] == "passphrase"
    download = user.client.get(export["download_url"])
    assert download.status_code == 200
    package = json.loads(download.content)
    assert package["kdf"] == "scrypt" and package["cipher"] == "AES-256-GCM"
    with __import__("pytest").raises(Exception):
        decrypt_with_passphrase(package, "wrong-passphrase-here")
    plaintext = decrypt_with_passphrase(package, passphrase).decode("utf-8")
    assert "AmberRiver77" in plaintext
    data = json.loads(plaintext)
    assert data["account"]["email"] == user.user["email"]
    assert any(c["id"] == conv_id for c in data["conversations"])
    assert "password_hash" not in plaintext and "token_hash" not in plaintext
    assert data["learning_consent"]["granted"] is False

    other = ApiUser.register("export-other")
    assert other.client.get(export["download_url"]).status_code == 404
    assert user.delete(f"/api/privacy/exports/{export['id']}").status_code == 200
    assert user.client.get(export["download_url"]).status_code == 404


def test_learning_consent_withdrawal_and_account_deletion_purge(admin_user):
    user = ApiUser.register("delete")
    me = user.user
    conv_id = user.new_conversation()
    user.chat("remember that my deletion marker is QuietForest88", conv_id)
    # Consent off: feedback must not create a learning record.
    chat = user.chat("calculate 2 + 3", conv_id)
    no_consent = user.feedback(conv_id, chat["assistant_message"]["id"], -1, correction="The answer should be 5.")
    assert no_consent["learning_consent"] is False and no_consent["learning_record_id"] is None
    assert user.post("/api/privacy/consent", json={"granted": True}).json()["consent"]["granted"] is True
    chat2 = user.chat("calculate 4 + 4", conv_id)
    consented = user.feedback(conv_id, chat2["assistant_message"]["id"], 1, correction="The answer should be 8.")
    assert consented["learning_consent"] is True and consented["learning_record_id"]
    record_id = consented["learning_record_id"]
    contributions = user.get("/api/privacy/contributions").json()["records"]
    assert any(r["id"] == record_id for r in contributions)
    # Withdrawal excludes pending records from review and future datasets.
    withdrawn = user.post("/api/privacy/consent", json={"granted": False}).json()["consent"]
    assert withdrawn["granted"] is False
    db = SessionLocal()
    try:
        record = db.get(LearningRecord, record_id)
        assert record.review_status == "withdrawn" and record.consent_status == "withdrawn"
    finally:
        db.close()
    # The user can delete an individual contribution outright.
    assert user.delete(f"/api/privacy/contributions/{record_id}").status_code == 200
    assert user.delete(f"/api/privacy/contributions/{record_id}").status_code == 404

    # Account deletion request + administrator purge removes private rows.
    user.post("/api/privacy/consent", json={"granted": True})
    chat3 = user.chat("calculate 5 + 5", conv_id)
    record3 = user.feedback(conv_id, chat3["assistant_message"]["id"], 1)["learning_record_id"]
    assert user.post("/api/privacy/delete-account").status_code == 200
    assert user.get("/api/auth/me").status_code == 401
    assert TestClient(app).post("/api/auth/login", json={"email": me["email"], "password": user.password}).status_code == 403
    purge = admin_user.post(f"/api/admin/users/{me['id']}/purge")
    assert purge.status_code == 200, purge.text
    assert purge.json()["deleted"] is True
    db = SessionLocal()
    try:
        assert db.get(User, me["id"]) is None
        assert db.query(Conversation).filter_by(user_id=me["id"]).count() == 0
        assert db.query(Memory).filter_by(user_id=me["id"]).count() == 0
        assert db.query(LearningRecord).filter_by(id=record3).count() == 0
        assert db.query(AuthenticationEvent).filter_by(user_id=me["id"]).count() == 0
    finally:
        db.close()
    assert admin_user.post(f"/api/admin/users/{me['id']}/purge").status_code == 404


def test_admin_user_management_and_audit_log(admin_user):
    user = ApiUser.register("manage")
    uid = user.user["id"]
    suspend = admin_user.post(f"/api/admin/users/{uid}/status", json={"action": "suspend", "reason": "test"})
    assert suspend.status_code == 200 and suspend.json()["user"]["status"] == "suspended"
    assert user.get("/api/auth/me").status_code == 401  # sessions revoked on suspension
    assert TestClient(app).post("/api/auth/login", json={"email": user.user["email"], "password": DEFAULT_PASSWORD}).status_code == 403
    restore = admin_user.post(f"/api/admin/users/{uid}/status", json={"action": "restore", "reason": "test done"})
    assert restore.status_code == 200 and restore.json()["user"]["status"] == "active"
    promoted = admin_user.patch(f"/api/admin/users/{uid}/role", json={"role": "operator"})
    assert promoted.status_code == 200 and promoted.json()["user"]["role"] == "operator"
    # Operator still cannot access admin-only routes.
    operator = ApiUser.login(user.user["email"], DEFAULT_PASSWORD)
    assert operator.get("/api/admin/overview").status_code == 403
    logs = admin_user.get("/api/admin/audit-logs").json()["logs"]
    actions = {log["action"] for log in logs}
    assert "admin.user_role_changed" in actions and "admin.user_suspend" in actions
    # An administrator cannot change their own role or suspend themselves.
    me = admin_user.user
    assert admin_user.patch(f"/api/admin/users/{me['id']}/role", json={"role": "user"}).status_code == 400
    assert admin_user.post(f"/api/admin/users/{me['id']}/status", json={"action": "suspend", "reason": "no"}).status_code == 400


def test_data_persists_across_application_restart():
    email = unique_email("persist")
    marker = "PersistenceMarker" + uuid.uuid4().hex[:6]
    with TestClient(app) as first:
        reg = first.post("/api/auth/register", json={"email": email, "password": DEFAULT_PASSWORD, "name": "Persist"})
        assert reg.status_code == 201
        csrf = reg.json()["csrf_token"]
        headers = {"X-CSRF-Token": csrf}
        conv = first.post("/api/conversations", headers=headers, json={"title": "Restart conversation"}).json()["conversation"]
        msg = first.post(f"/api/conversations/{conv['id']}/messages", headers=headers, json={"content": f"remember that {marker} survives"})
        assert msg.status_code == 200
        logout = first.post("/api/auth/logout", headers=headers)
        assert logout.status_code == 200
    # New application lifespan with the same database and storage.
    with TestClient(app) as second:
        login = second.post("/api/auth/login", json={"email": email, "password": DEFAULT_PASSWORD})
        assert login.status_code == 200, login.text
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}
        convs = second.get("/api/conversations").json()["conversations"]
        assert any(c["title"] == "Restart conversation" for c in convs)
        detail = second.get(f"/api/conversations/{conv['id']}").json()
        assert any(marker in m["content"] for m in detail["messages"])
        memories = second.get("/api/memories").json()["memories"]
        assert any(marker in m["content"] for m in memories)
        activity = second.get("/api/privacy/activity").json()
        assert len(activity["authentication_events"]) >= 4
        # Silence unused-variable warning for headers in later operations.
        assert second.get("/api/users/dashboard", headers=headers).status_code == 200
