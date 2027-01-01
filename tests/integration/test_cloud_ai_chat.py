"""Optional Cloud AI brain: encrypted config, provider protocols, web sources, history and fallback."""
from __future__ import annotations

import json

import httpx
import pytest

from backend.cognition import cloud_ai
from backend.db import SessionLocal
from backend.models import SystemControl
from tests.conftest import ApiUser

CLOUD_KEYS = (
    "cloud_ai_enabled", "cloud_ai_provider", "cloud_ai_model", "cloud_ai_base_url",
    "cloud_ai_web_search", "cloud_ai_api_key_enc",
)
SECRET = "sk-test-secret-12345678"


@pytest.fixture(autouse=True)
def reset_cloud_ai_controls():
    yield
    db = SessionLocal()
    try:
        for key in CLOUD_KEYS:
            row = db.get(SystemControl, key)
            if row is not None:
                db.delete(row)
        db.commit()
    finally:
        db.close()


def _configure(admin: ApiUser, **overrides) -> dict:
    payload = {
        "enabled": True, "provider": "openai", "model": "gpt-test-high",
        "base_url": "https://api.openai.test/v1", "web_search": True, "api_key": SECRET,
    }
    payload.update(overrides)
    resp = admin.put("/api/admin/cloud-ai", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["config"]


def _mock_client(monkeypatch, handler):
    calls: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    monkeypatch.setattr(
        cloud_ai, "_make_client",
        lambda timeout, transport=None: httpx.Client(transport=httpx.MockTransport(wrapped), timeout=timeout),
    )
    return calls


def test_cloud_ai_config_is_masked_encrypted_and_admin_only(admin_user):
    cfg = _configure(admin_user)
    assert cfg["enabled"] is True and cfg["usable"] is True
    assert cfg["api_key_source"] == "database" and cfg["api_key_hint"] == "...5678"
    assert SECRET not in json.dumps(cfg)
    assert {p["id"] for p in cfg["providers"]} >= {"openai", "anthropic", "openrouter", "openai_compatible"}

    db = SessionLocal()
    try:
        row = db.get(SystemControl, "cloud_ai_api_key_enc")
        assert row is not None and SECRET not in json.dumps(row.value)
    finally:
        db.close()
    system = admin_user.get("/api/admin/system").json()
    assert "cloud_ai_api_key_enc" not in system["controls"]

    normal = ApiUser.register("cloud-nonadmin")
    assert normal.get("/api/admin/cloud-ai").status_code == 403
    assert normal.put("/api/admin/cloud-ai", json={"enabled": True}).status_code == 403
    assert normal.post("/api/admin/cloud-ai/test").status_code == 403


def test_cloud_ai_rejects_enabling_without_key(admin_user):
    resp = admin_user.put("/api/admin/cloud-ai", json={
        "enabled": True, "provider": "openai", "model": "gpt-4.1", "clear_api_key": True,
    })
    assert resp.status_code == 400
    assert "API key" in resp.json()["detail"]["message"]
    cfg = admin_user.get("/api/admin/cloud-ai").json()["config"]
    assert cfg["enabled"] is False and cfg["api_key_configured"] is False


def test_openai_responses_uses_web_search_sources_and_conversation_history(admin_user, monkeypatch):
    _configure(admin_user, provider="openai", model="gpt-test-high", base_url="https://api.openai.test/v1")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "output": [
                {"type": "web_search_call", "id": "ws_1", "status": "completed"},
                {"type": "message", "role": "assistant", "content": [{
                    "type": "output_text",
                    "text": "I am a mock high-power model. Here is the latest news: [Example News](https://example.org/news).",
                    "annotations": [{"type": "url_citation", "url": "https://example.org/news", "title": "Example News"}],
                }]},
            ],
            "usage": {"input_tokens": 10, "output_tokens": 32, "total_tokens": 42},
        })

    calls = _mock_client(monkeypatch, handler)
    user = ApiUser.register("cloud-openai")
    conv = user.new_conversation()
    first = user.chat("Hello there, who are you?", conv)
    assistant = first["assistant_message"]
    assert "mock high-power model" in assistant["content"]
    details = assistant["details"]
    assert details["reasoning_type"] == "cloud_ai+web"
    assert details["cloud_ai"]["provider"] == "openai" and details["cloud_ai"]["model"] == "gpt-test-high"
    assert details["cloud_ai"]["web_search"] is True and details["cloud_ai"]["web_search_used"] is True
    assert details["cloud_ai"]["sources"] == [{"url": "https://example.org/news", "title": "Example News"}]
    assert details["cloud_ai"]["usage"]["total_tokens"] == 42
    assert assistant["model_version"] == "cloud:openai"

    req = calls[0]
    assert str(req.url) == "https://api.openai.test/v1/responses"
    assert req.headers["authorization"] == f"Bearer {SECRET}"
    body = json.loads(req.content)
    assert body["model"] == "gpt-test-high" and body["tools"] == [{"type": "web_search"}] and body["store"] is False
    assert "web search" in body["instructions"].lower()

    second = user.chat("Follow-up question?", conv)
    assert second["assistant_message"]["details"]["reasoning_type"] == "cloud_ai+web"
    body2 = json.loads(calls[1].content)
    assert [m["role"] for m in body2["input"]] == ["user", "assistant", "user"]
    assert body2["input"][0]["content"] == "Hello there, who are you?"
    assert "mock high-power model" in body2["input"][1]["content"]
    assert body2["input"][2]["content"] == "Follow-up question?"

    # Deterministic tools still win when a goal matches; they do not call the cloud model.
    before = len(calls)
    calc = user.chat("calculate 2 + 2")
    assert calc["assistant_message"]["details"]["tool"] == "calculator"
    assert "4" in calc["assistant_message"]["content"]
    assert len(calls) == before


def test_anthropic_messages_protocol_uses_native_web_search(admin_user, monkeypatch):
    _configure(admin_user, provider="anthropic", model="claude-test", base_url="https://api.anthropic.test/v1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.anthropic.test/v1/messages"
        assert request.headers["x-api-key"] == SECRET
        assert request.headers["anthropic-version"] == "2023-06-01"
        body = json.loads(request.content)
        assert body["model"] == "claude-test"
        assert body["tools"][0]["type"] == "web_search_20250305" and body["tools"][0]["name"] == "web_search"
        assert "Current UTC date" in body["system"]
        return httpx.Response(200, json={
            "content": [
                {"type": "server_tool_use", "id": "srv_1", "name": "web_search", "input": {"query": "news"}},
                {"type": "text", "text": "Claude-style answer with a source.", "citations": [
                    {"type": "web_search_result_location", "url": "https://example.org/claude", "title": "Claude Source"},
                ]},
            ],
            "usage": {"input_tokens": 12, "output_tokens": 20},
        })

    calls = _mock_client(monkeypatch, handler)
    user = ApiUser.register("cloud-claude")
    reply = user.chat("What changed today?")
    assistant = reply["assistant_message"]
    assert assistant["content"] == "Claude-style answer with a source."
    details = assistant["details"]
    assert details["reasoning_type"] == "cloud_ai+web"
    assert details["cloud_ai"]["provider"] == "anthropic" and details["cloud_ai"]["web_search_used"] is True
    assert details["cloud_ai"]["sources"][0] == {"url": "https://example.org/claude", "title": "Claude Source"}
    assert details["cloud_ai"]["usage"] == {"input_tokens": 12, "output_tokens": 20, "total_tokens": None}
    assert len(calls) == 1


def test_openrouter_protocol_uses_web_plugin_and_returns_annotations(admin_user, monkeypatch):
    _configure(admin_user, provider="openrouter", model="anthropic/claude-sonnet-4", base_url="https://openrouter.ai/api/v1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {SECRET}"
        assert request.headers["x-title"] == "Self-Evolving AI"
        body = json.loads(request.content)
        assert body["model"] == "anthropic/claude-sonnet-4"
        assert body["plugins"] == [{"id": "web"}]
        assert body["messages"][0]["role"] == "system"
        return httpx.Response(200, json={
            "choices": [{"message": {
                "role": "assistant", "content": "OpenRouter answer with a source.",
                "annotations": [{"type": "url_citation", "url_citation": {
                    "url": "https://example.org/router", "title": "Router Source", "content": "snippet",
                }}],
            }}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 11, "total_tokens": 18},
        })

    _mock_client(monkeypatch, handler)
    user = ApiUser.register("cloud-router")
    assistant = user.chat("Find current information.")["assistant_message"]
    assert "OpenRouter answer" in assistant["content"]
    details = assistant["details"]
    assert details["reasoning_type"] == "cloud_ai+web"
    assert details["cloud_ai"]["provider"] == "openrouter" and details["cloud_ai"]["web_search_used"] is True
    assert details["cloud_ai"]["sources"][0] == {"url": "https://example.org/router", "title": "Router Source"}
    assert details["cloud_ai"]["usage"] == {"input_tokens": 7, "output_tokens": 11, "total_tokens": 18}


def test_openai_compatible_requires_base_url_and_has_no_native_web_search(admin_user, monkeypatch):
    bad = admin_user.put("/api/admin/cloud-ai", json={
        "enabled": True, "provider": "openai_compatible", "model": "local-model", "base_url": "", "api_key": SECRET,
    })
    assert bad.status_code == 400 and "base URL" in bad.json()["detail"]["message"]
    bad_url = admin_user.put("/api/admin/cloud-ai", json={"base_url": "ftp://example.org/v1"})
    assert bad_url.status_code == 400

    cfg = _configure(admin_user, provider="openai_compatible", model="local-model", base_url="https://compatible.test/v1", web_search=True)
    assert cfg["web_search"] is False and cfg["web_search_supported"] is False and cfg["usable"] is True

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://compatible.test/v1/chat/completions"
        body = json.loads(request.content)
        assert "plugins" not in body and "tools" not in body
        return httpx.Response(200, json={
            "choices": [{"message": {"role": "assistant", "content": "Compatible answer."}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
        })

    _mock_client(monkeypatch, handler)
    user = ApiUser.register("cloud-compatible")
    assistant = user.chat("Explain gravity briefly.")["assistant_message"]
    assert assistant["content"] == "Compatible answer."
    details = assistant["details"]
    assert details["reasoning_type"] == "cloud_ai"
    assert details["cloud_ai"]["web_search"] is False and details["cloud_ai"]["provider"] == "openai_compatible"


def test_cloud_ai_provider_error_falls_back_and_test_endpoint_reports_safely(admin_user, monkeypatch):
    _configure(admin_user, provider="openai", model="gpt-test-high", base_url="https://api.openai.test/v1")

    def fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"Invalid key {SECRET}"}})

    _mock_client(monkeypatch, fail)
    user = ApiUser.register("cloud-fallback")
    assistant = user.chat("Tell me something about the universe.")["assistant_message"]
    assert "The local engine answered instead" in assistant["content"]
    assert "rejected the API key" in assistant["content"]
    assert SECRET not in json.dumps(assistant)
    assert assistant["details"]["cloud_ai"]["attempted"] is True
    assert assistant["details"]["cloud_ai"]["provider"] == "openai"
    assert assistant["details"]["reasoning_type"] != "cloud_ai"

    tested = admin_user.post("/api/admin/cloud-ai/test")
    assert tested.status_code == 200
    result = tested.json()
    assert result["ok"] is False and "rejected the API key" in result["error"]
    assert SECRET not in tested.text

    def ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "OK"}]}],
            "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
        })

    _mock_client(monkeypatch, ok)
    good = admin_user.post("/api/admin/cloud-ai/test").json()
    assert good["ok"] is True and good["reply"] == "OK" and good["provider"] == "openai"


def test_public_policy_reflects_cloud_ai_without_secrets(admin_user):
    user = ApiUser.register("cloud-policy")
    before = user.client.get("/api/meta/policy").json()["intelligence"]
    assert before["cloud_ai"]["enabled"] is False and before["external_ai_services"] is False

    _configure(admin_user, provider="openai", model="gpt-test-high", base_url="https://api.openai.test/v1")
    policy = user.client.get("/api/meta/policy").json()
    cloud = policy["intelligence"]["cloud_ai"]
    assert cloud == {"enabled": True, "provider": "openai", "provider_label": "OpenAI (GPT)", "model": "gpt-test-high", "web_search": True}
    assert policy["intelligence"]["external_ai_services"] is True
    assert "configured provider" in policy["intelligence"]["privacy_note"]
    assert SECRET not in json.dumps(policy)
    health = user.client.get("/api/health").json()
    assert health["cloud_ai"]["enabled"] is True and SECRET not in json.dumps(health)
