# Architecture

## Four layers

1. **User application** (`frontend/`): React SPA. It never enforces privacy or permission rules by itself; hidden UI is not a security boundary. All controls call real API endpoints.
2. **Central application server** (`backend/api`, `backend/auth`, `backend/activity`, `backend/privacy`, `backend/tasks`, `backend/tools`, `backend/skills`): FastAPI routes, cookie sessions, CSRF, rate limiting, authorization, encrypted storage, approval execution, exports and deletion.
3. **Independent AI engine** (`intelligence/`, `backend/cognition`, `backend/memory`): tokenizer, transformer, inference, BM25 memory, symbolic intent rules, planning, tool selection, and reasoning-trace generation. The local engine uses no external AI service. An optional Cloud AI adapter (`backend/cognition/cloud_ai.py`) can answer open-ended chat through OpenAI Responses, Anthropic Messages, OpenRouter or an OpenAI-compatible Chat Completions API, with the provider's native web search when supported. It is disabled until an administrator configures a provider key.
4. **Continuous learning infrastructure** (`backend/learning`, `backend/workers`, admin pages): consent → sanitized learning record → admin review → versioned dataset → candidate training in a separate directory → held-out evaluation vs. active model → experiment report and approval request → administrator approval → promotion; rollback keeps previous approved weights.

## Request flow for a workspace message

```
POST /api/conversations/{id}/messages
  → auth + CSRF + isolation check (conversation.user_id == session.user.id)
  → store encrypted user message
  → run_cognition(user, text)
       ├─ rule-based intent and slot extraction (deterministic)
       ├─ private BM25 memory retrieval + approved knowledge search
       ├─ if a deterministic tool/skill applies: build structured plan → execute through permission layer
       │     └─ _needs_approval() → create approval row and task, return "awaiting_approval"
       ├─ else: if Cloud AI is enabled and usable → send recent conversation history, retrieved memory/knowledge and the request to the provider (native web search when enabled); otherwise → local neural continuation from the active checkpoint (clearly labeled) + evidence
       └─ record task, task events, activity event (no secrets); assistant details label cloud_ai, web sources and reasoning type
  → store encrypted assistant message with trace details
  → return messages + approval flag
```

User feedback (`POST /api/conversations/{id}/feedback`) updates Bayesian style/tool strategy scores (experience learning), saves a private procedural memory for corrections, and — only if consent is active and global learning is enabled — upserts a sanitized `learning_records` row with pseudonymous user reference.

## Approval and permission flow

`backend/tools/service.py:execute_tool` is the single execution path. It checks: tool exists → globally enabled → user preference enabled → required permission grants → emergency stop and task-execution pause → argument validation → approval requirement from autonomy level and risk → execute with timeout check. Approving an approval calls the same function's approval branch, which re-checks permissions at execution time. Skills pre-check every step's tool permission before side effects and pass through `execute_tool` per step.

## Background jobs

`jobs` table is the queue. `backend/workers/service.py` claims queued jobs with `status='running'`, bounded attempts, timeout, cancellation flag and progress. `recover_stale_jobs()` re-queues jobs abandoned beyond their timeout. Handlers: `prepare_dataset`, `train_candidate`, `evaluate_model`, `analyze_learning`, `consolidate_memory`, `retention_cleanup`, `generate_improvement_proposals`. The worker runs as a separate process (`scripts/run_worker.py`) or optionally inside the API (`ENABLE_WORKER_IN_APP=true`, not recommended in production).

## Storage & isolation

- SQLite for local development, PostgreSQL for production (`DATABASE_URL`).
- Every user-owned row has `user_id`; route and service queries filter by the authenticated user. Tools operate only on `data/workspace/<user_id>/...` with `..` traversal rejection and suffix limits.
- Private text uses AES-256-GCM (`backend/core/crypto.py`) with key versioning and previous-key decryption for rotation. The optional Cloud AI API key is encrypted the same way in `system_controls` and excluded from the admin controls listing.
- Admin learning-content and dataset views write audit records. Admin user detail does not return conversation/memory content.

## Deployment topology

Single-server deployment: Nginx serves the SPA and proxies `/api` → FastAPI (CPU inference) → PostgreSQL; a worker process shares the database and the `/data` volume. To scale later, separate the API, worker and training onto different hosts against the same PostgreSQL; the DB queue supports multiple workers with row claiming (SQLite is not intended for multi-host use). The frontend is static. GPU training is optional through the installed PyTorch build.
