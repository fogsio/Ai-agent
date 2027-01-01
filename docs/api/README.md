# API overview

Base URL: `http://localhost:8000` (or same-origin `/api` through the frontend proxy). Interactive OpenAPI docs are served at `/docs` while `DOCS_ENABLED=true`. All endpoints are JSON unless noted. Errors use `{"detail": {"code": "...", "message": "..."}}` (validation errors follow FastAPI's list form).

## Authentication and session conventions

- After login/register, the server sets an HttpOnly session cookie and returns `csrf_token` plus `user`. `/api/auth/me` returns the current user and CSRF token.
- Every `POST`, `PATCH`, `DELETE`, `PUT` under `/api` (except Google callback) requires header `X-CSRF-Token` matching the session CSRF token.
- Unauthenticated access returns 401; insufficient role returns 403; missing/other resources return 404.

## Endpoints

### Auth — `/api/auth`
`GET /config` (app name, Google enabled) · `POST /register` · `POST /login` · `GET /me` · `POST /logout` · `POST /verify-email` · `POST /resend-verification` · `POST /forgot-password` · `POST /reset-password` · `POST /change-password` · `GET /google/start` · `GET /google/callback` · `POST /cancel-deletion`

### User, privacy, exports — `/api`
`GET /users/dashboard` · `PATCH /users/me` · `PATCH /users/me/preferences` · `GET /privacy/overview` · `POST /privacy/consent` · `GET /privacy/contributions` · `DELETE /privacy/contributions/{id}` · `POST /privacy/export` · `GET /privacy/exports` · `GET /privacy/exports/{id}/download` · `DELETE /privacy/exports/{id}` · `GET /privacy/sessions` · `POST /privacy/sessions/{id}/revoke` · `GET /privacy/activity` · `POST /privacy/delete-account`

### Conversations — `/api/conversations`
`GET ""` (optional `?q=`) · `POST ""` · `GET /{id}` · `PATCH /{id}` (rename) · `DELETE /{id}` · `POST /{id}/messages` (`{content}` → user/assistant messages, `task_id`, `approval_required`) · `POST /{id}/feedback` (`{message_id, score: 1|-1, correction?, comment?}`)

### Memory — `/api/memories`
`GET ""` (`q`, `type`, `limit`) · `POST ""` · `PATCH /{id}` · `DELETE /{id}` · `GET /{id}/versions` · `POST /consolidate` (202 job)

### Tasks and approvals — `/api`
`GET /tasks` (`?status=`) · `POST /tasks` · `GET /tasks/{id}` · `POST /tasks/{id}/cancel` · `GET /approvals` (`?status=`) · `POST /approvals/{id}/decide` (`{decision: approved|rejected, note}`)

### Tools and skills — `/api`
`GET /tools` (includes `permission_checks`, `allowed`, `blocked_reason`) · `POST /tools/{name}/preference` (`{enabled}`) · `POST /tools/execute` (`{tool, arguments}`) · `GET /skills` · `POST /skills` · `POST /skills/{id}/test` · `POST /skills/{id}/activate` · `POST /skills/{id}/disable` · `POST /skills/{id}/rollback` (`{version}`) · `POST /skills/{id}/versions` · `POST /skills/{id}/execute` (`{input, version?}`)

### Admin — `/api/admin` (role `admin`, audited)
- `GET /overview` — live counts, resources, active model, analytics, job summary.
- `GET /users` (`q`, `status`) · `GET /users/{id}` · `PATCH /users/{id}/role` · `POST /users/{id}/status` (`{action: suspend|restore, reason}`) · `POST /users/{id}/purge`
- `GET /activity` (`date_from`, `date_to`, `event_type`, `user_id`, `method`, `success`, `limit`) — events + analytics.
- `GET /learning` (`review_status`) · `POST /learning/{id}/review` (`{decision: approved|rejected}`) · `DELETE /learning/{id}`
- `GET /datasets` · `POST /datasets/prepare` (202) · `GET /datasets/{id}/examples` · `GET /datasets/{id}/export` (JSONL) · `DELETE /datasets/{id}`
- `GET /jobs` · `POST /jobs` (allowed operational job types) · `POST /jobs/{id}/cancel`
- `GET /models` · `POST /models/train` (202) · `GET /models/{id}` · `POST /models/{id}/evaluate` (202) · `POST /models/{id}/generate` · `POST /models/{id}/promote` · `POST /models/{id}/rollback`
- `GET /approvals` · `GET /proposals` · `POST /proposals/generate` · `POST /proposals/{id}/request-approval` · `GET /experiments`
- `GET /system` · `PATCH /system/controls` (`{key, value}`) · `GET /cloud-ai` (effective config, masked key hint, provider list) · `PUT /cloud-ai` (`{enabled?, provider?, model?, base_url?, web_search?, api_key?, clear_api_key?}`) · `POST /cloud-ai/test` (tests the saved config; returns `{ok, provider, model, latency_ms, reply? | error?}`) · `PATCH /tools/{name}` (`{enabled}`) · `GET /audit-logs` (`limit`, `action`)
- Cloud AI providers: `openai` (Responses API + `web_search`), `anthropic` (Messages API + `web_search_20250305`), `openrouter` (Chat Completions + `web` plugin), `openai_compatible` (Chat Completions, no native web search). The API key is encrypted at rest and never returned.

### Health
`GET /api/health` — status, version, uptime, database check, active model version, queued job count, `unlimited_usage: true`, and a secret-free `cloud_ai` summary (`enabled`, `provider`, `model`, `web_search`).
`GET /api/meta/policy` — public policy summary, including `intelligence.cloud_ai` and whether external AI services are active.

When Cloud AI answers a message, `assistant_message.details` contains `reasoning_type` (`cloud_ai` or `cloud_ai+web`), `cloud_ai` (`provider`, `model`, `web_search`, `web_search_used`, `sources`, `usage`, `latency_ms`) and `model_version` such as `cloud:openai`. If the provider fails, `cloud_ai.attempted` and `cloud_ai.error` are set and the local engine answers.

## Representative payloads

```json
POST /api/conversations/8f.../messages
{"content": "calculate 12 + 7 * 3"}
→ 200 {"user_message": {...}, "assistant_message": {"content": "The result of `12 + 7 * 3` is 33.", "details": {"intent": "calculate", "tool": "calculator", "reasoning_type": "deterministic_tool", "plan": [...], "evidence": [...]}}, "task_id": "...", "approval_required": false}
```

```json
POST /api/admin/models/train
{"dataset_version": "ds-...", "include_seed": true, "config": {"steps": 60, "n_layer": 2, "n_head": 4, "n_embd": 64, "block_size": 64, "batch_size": 8, "seed": 1337, "learning_rate": 0.003, "vocab_size": 280}}
→ 202 {"job": {...}, "run": {...}}
```

```json
POST /api/admin/system/controls
{"key": "emergency_stop", "value": true}
→ 200 {"controls": {...}}
```
