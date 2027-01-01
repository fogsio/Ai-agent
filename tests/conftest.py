"""Shared test configuration. A fresh temporary database and storage are created before app import."""
from __future__ import annotations

import base64
import os
import secrets
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEST_ROOT = Path(tempfile.mkdtemp(prefix="seai-tests-"))
os.environ["APP_ENV"] = "test"
os.environ["DATA_DIR"] = str(TEST_ROOT / "data")
os.environ["MODEL_DIR"] = str(TEST_ROOT / "data" / "models")
os.environ["EXPORT_DIR"] = str(TEST_ROOT / "data" / "exports")
os.environ["WORKSPACE_DIR"] = str(TEST_ROOT / "data" / "workspace")
os.environ["SANDBOX_DIR"] = str(TEST_ROOT / "sandbox")
os.environ["DATABASE_URL"] = f"sqlite:///{(TEST_ROOT / 'data' / 'test.db').as_posix()}"
os.environ["APP_SECRET_KEY"] = secrets.token_urlsafe(48)
os.environ["DATA_ENCRYPTION_KEY"] = base64.urlsafe_b64encode(os.urandom(32)).decode()
os.environ["DATA_ENCRYPTION_KEY_PREVIOUS"] = ""
os.environ["FRONTEND_URL"] = "http://testserver"
os.environ["BACKEND_URL"] = "http://testserver"
os.environ["GOOGLE_CLIENT_ID"] = ""
os.environ["GOOGLE_CLIENT_SECRET"] = ""
os.environ["AUTH_RATE_LIMIT"] = "10000"
os.environ["ENABLE_WORKER_IN_APP"] = "false"
os.environ["TRAINING_MAX_STEPS"] = "30"
os.environ["SEED_CORPUS_PATH"] = str(ROOT / "datasets" / "seed_corpus.jsonl")
os.environ["SMTP_HOST"] = ""
os.environ["CLOUD_AI_ENABLED"] = "false"
os.environ["CLOUD_AI_API_KEY"] = ""
os.environ["CLOUD_AI_PROVIDER"] = "openai"
os.environ["CLOUD_AI_MODEL"] = ""
os.environ["CLOUD_AI_BASE_URL"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from backend.activity.service import log_auth_event  # noqa: E402
from backend.auth.service import create_user, find_user_by_email  # noqa: E402
from backend.db import SessionLocal  # noqa: E402
from backend.learning.model_service import bootstrap_initial_model, get_active_model  # noqa: E402
from backend.learning.service import prepare_dataset  # noqa: E402
from backend.main import app, bootstrap_database  # noqa: E402

ADMIN_EMAIL = "admin@example.org"
ADMIN_PASSWORD = "TestAdminPass123!"
DEFAULT_PASSWORD = "StrongPass123!"
TINY_CONFIG = {
    "steps": 6, "batch_size": 8, "block_size": 32, "n_layer": 1, "n_head": 2, "n_embd": 32,
    "vocab_size": 280, "eval_interval": 3, "seed": 42, "learning_rate": 0.005, "warmup_steps": 2,
}


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.org"


class ApiUser:
    """A separate cookie jar and CSRF token for one test user."""

    def __init__(self, client: TestClient, user: dict, csrf: str, password: str):
        self.client = client
        self.user = user
        self.csrf = csrf
        self.password = password

    @classmethod
    def register(cls, prefix: str = "user", email: str | None = None, name: str = "Test User") -> "ApiUser":
        client = TestClient(app)
        email = email or unique_email(prefix)
        resp = client.post("/api/auth/register", json={"email": email, "password": DEFAULT_PASSWORD, "name": name})
        assert resp.status_code == 201, resp.text
        data = resp.json()
        return cls(client, data["user"], data["csrf_token"], DEFAULT_PASSWORD)

    @classmethod
    def login(cls, email: str, password: str) -> "ApiUser":
        client = TestClient(app)
        resp = client.post("/api/auth/login", json={"email": email, "password": password})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        return cls(client, data["user"], data["csrf_token"], password)

    def headers(self, csrf: bool = True) -> dict:
        return {"X-CSRF-Token": self.csrf} if csrf else {}

    def get(self, path: str, **kwargs):
        return self.client.get(path, **kwargs)

    def post(self, path: str, **kwargs):
        headers = {**self.headers(), **kwargs.pop("headers", {})}
        return self.client.post(path, headers=headers, **kwargs)

    def patch(self, path: str, **kwargs):
        headers = {**self.headers(), **kwargs.pop("headers", {})}
        return self.client.patch(path, headers=headers, **kwargs)

    def put(self, path: str, **kwargs):
        headers = {**self.headers(), **kwargs.pop("headers", {})}
        return self.client.put(path, headers=headers, **kwargs)

    def delete(self, path: str, **kwargs):
        headers = {**self.headers(), **kwargs.pop("headers", {})}
        return self.client.delete(path, headers=headers, **kwargs)

    def new_conversation(self, title: str | None = None) -> str:
        resp = self.post("/api/conversations", json={"title": title} if title else {})
        assert resp.status_code == 201, resp.text
        return resp.json()["conversation"]["id"]

    def chat(self, content: str, conversation_id: str | None = None) -> dict:
        cid = conversation_id or self.new_conversation()
        resp = self.post(f"/api/conversations/{cid}/messages", json={"content": content})
        assert resp.status_code == 200, resp.text
        return {"conversation_id": cid, **resp.json()}

    def feedback(self, conversation_id: str, message_id: str, score: int, correction: str | None = None, comment: str | None = None) -> dict:
        resp = self.post(f"/api/conversations/{conversation_id}/feedback", json={
            "message_id": message_id, "score": score, "correction": correction, "comment": comment,
        })
        assert resp.status_code == 200, resp.text
        return resp.json()


def run_jobs_until_idle(limit: int = 20) -> int:
    from backend.workers.service import process_next_job

    count = 0
    db = SessionLocal()
    try:
        for _ in range(limit):
            job = process_next_job(db)
            if job is None:
                break
            count += 1
    finally:
        db.close()
    return count


@pytest.fixture(scope="session", autouse=True)
def initialized_app():
    bootstrap_database()
    yield
    shutil.rmtree(TEST_ROOT, ignore_errors=True)


@pytest.fixture(scope="session")
def admin_user(initialized_app) -> ApiUser:
    db = SessionLocal()
    try:
        user = find_user_by_email(db, ADMIN_EMAIL)
        if not user:
            user = create_user(db, ADMIN_EMAIL, ADMIN_PASSWORD, "Test Administrator", role="admin", verified=True)
            log_auth_event(db, "account_created", user_id=user.id, method="password")
            db.commit()
    finally:
        db.close()
    return ApiUser.login(ADMIN_EMAIL, ADMIN_PASSWORD)


@pytest.fixture(scope="session")
def baseline_model(admin_user):
    db = SessionLocal()
    try:
        active = get_active_model(db)
        if not active:
            dataset = db.query(__import__("backend.models", fromlist=["Dataset"]).Dataset).filter_by(status="ready").order_by(__import__("backend.models", fromlist=["Dataset"]).Dataset.created_at.desc()).first()
            if not dataset:
                dataset = prepare_dataset(db, created_by=admin_user.user["id"], include_seed=True)
                db.commit()
            baseline_cfg = dict(TINY_CONFIG)
            baseline_cfg["steps"] = 4
            active = bootstrap_initial_model(db, admin_user.user["id"], baseline_cfg)
        return active.version
    finally:
        db.close()
