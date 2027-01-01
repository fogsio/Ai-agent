# Self-Evolving AI

An independent, multi-user, self-evolving AI application. It contains its own byte-level BPE tokenizer, an original trainable transformer implemented with PyTorch primitives, a hybrid assistant, private encrypted storage, consent-based shared learning, background workers, approval-gated model promotion, and an administrator console.

The local engine does **not** call OpenAI, Anthropic, Gemini, Hugging Face, Ollama, LangChain or any other AI service. It has no downloaded pretrained weights or tokenizers: every local neural weight starts from random initialization. An administrator can optionally connect a **Cloud AI brain** in **Admin → System**: OpenAI (GPT), Anthropic (Claude), OpenRouter, or another OpenAI-compatible API. When connected, open-ended chat uses that provider's model. OpenAI, Anthropic and OpenRouter use the provider's native web search tool, so the assistant can read current internet information and show cited sources. Without a Cloud AI key, chat stays fully local. There are no token, message, hourly or subscription quotas.

> **Honest scope:** the local neural model is a compact decoder-only transformer (about 262,000 parameters in the reference baseline). It learns short text patterns and completes text. It is **not** a general-purpose chatbot with the knowledge of a large commercial model. Deterministic tools handle arithmetic, number summaries, reports, approved memory and knowledge retrieval, and safe private-workspace files. When Cloud AI is enabled, a high-power external model answers open-ended chat and can search the web. When it is disabled, the local continuation is clearly labeled as pattern completion. Tool results, Cloud AI answers, symbolic plans and local neural continuations are labeled separately in the API and UI.

Full requirement-by-requirement status is in [REQUIREMENTS_STATUS.md](REQUIREMENTS_STATUS.md). Read it before evaluating the project: it lists what is verified and what is blocked or incomplete.

## What is implemented

| Layer | Contents |
|---|---|
| User application | React 19 + TypeScript + Vite SPA: landing page, login/registration/password reset, dashboard, AI workspace, memory center, task manager, approval center, skill library, tool manager, privacy center, settings, and a separate admin console. |
| Application server | FastAPI: Argon2id passwords, opaque session cookies with hashed tokens, CSRF, rate limiting, Google OAuth 2.0 / OIDC, email verification and reset, user isolation, encrypted field storage, exports, deletion workflow, audit logs, activity analytics. |
| Intelligence engine | Original tokenizer and `TinyTransformerLM` with manual causal multi-head attention, training loop, checkpoints, inference, BM25 memory retrieval, symbolic intent rules and plans, tool execution, skills, Bayesian experience learning, feedback adaptation. Optional Cloud AI brain (`backend/cognition/cloud_ai.py`) for high-power general chat with native web search, cited sources and local fallback. |
| Learning infrastructure | Consent records, sanitized learning records with review, versioned datasets with grouped splits, candidate training in separate version folders, held-out evaluation against the active model, experiment reports, approval requests, promotion and rollback, persistent DB-backed job queue and background worker. |
| Operations | Dockerfiles, Docker Compose (PostgreSQL + API + worker + Nginx), server and cloud deployment notes, encrypted backup/restore, key rotation, health endpoint, audit log, CI workflow. |

## Project structure

```
backend/            FastAPI app, auth, privacy, activity, cognition, memory, learning, tools, skills, workers
intelligence/       Original tokenizer, transformer model, training, inference, checkpoints, registry helpers, benchmarks
frontend/           React + TypeScript application (src/pages, src/pages/admin, src/components, src/api.ts, src/auth.tsx, styles.css)
datasets/           seed_corpus.jsonl (92 project-authored CC0 examples)
scripts/            bootstrap, train, resume, infer, worker, admin, secrets, backup, restore, rotate, decrypt, seed generator
tests/              unit, integration and end_to_end tests
deployment/         Docker, server (systemd/Caddy), cloud deployment notes
docs/               architecture, model design, training, authentication, privacy, permissions, API, deployment, backup, decisions, roadmap
database/           schema notes and migration guidance
sandbox/            experiment reports and isolated candidates (runtime output)
data/               local runtime data: SQLite DB, encrypted exports, model versions, user workspaces (gitignored)
REQUIREMENTS_STATUS.md
```

## Requirements

- Python 3.11+ (tested on Python 3.12)
- Node.js 20+ and npm (tested on Node 24 / npm 11)
- CPU-only is enough. GPU (CUDA) is optional for training.
- No paid AI API key is needed for the local engine, and no model weights are downloaded. An optional Cloud AI key (OpenAI, Anthropic, OpenRouter or compatible) enables GPT/Claude-class chat and internet search.
- For production: PostgreSQL 16 and Docker (optional).

## Quick start (local development)

```bash
# 1. Python environment
python3 -m venv .venv
source .venv/bin/activate                  # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -e ".[dev]"

# 2. Secrets and environment
python scripts/generate_secrets.py --write .env    # creates .env (mode 600); never commit it

# 3. Database + admin + seed corpus + dataset + first baseline model (trains from random weights)
python scripts/bootstrap.py --admin-email admin@example.com --steps 120
#    No password is built in. A strong password is generated and saved to data/admin_credentials.txt (gitignored, mode 600).
#    Or supply your own via: BOOTSTRAP_ADMIN_PASSWORD='...' python scripts/bootstrap.py --admin-email admin@example.com

# 4. API server
uvicorn backend.main:app --host 127.0.0.1 --port 8000

# 5. Background worker (separate terminal, same venv)
python scripts/run_worker.py

# 6. Frontend (separate terminal)
cd frontend
npm install
npm run dev            # http://localhost:5173 — proxies /api to http://127.0.0.1:8000
```

Open `http://localhost:5173`. Sign in with the administrator account from step 3, or register a normal user. API docs are at `http://127.0.0.1:8000/docs` (set `DOCS_ENABLED=false` to disable in production).

### Exact commands reference

| Task | Command |
|---|---|
| Generate secrets / `.env` | `python scripts/generate_secrets.py --write .env` or `--print` |
| Create first admin or promote | `python scripts/create_admin.py --email admin@example.com` (or `--password-env ADMIN_PASSWORD`, `--promote-existing`) |
| Apply database migrations | `.venv/bin/alembic upgrade head` (API start and bootstrap also run this; baseline revision `0001_initial`) |
| Show migration revision | `.venv/bin/alembic current` |
| Initialize DB and seed tools/skills | `python -c "from backend.main import bootstrap_database; bootstrap_database()"` (runs Alembic migrations, also runs on API start) |
| Bootstrap everything | `python scripts/bootstrap.py --admin-email admin@example.com --steps 120` |
| Regenerate seed corpus | `python scripts/generate_seed_corpus.py --output datasets/seed_corpus.jsonl` |
| Standalone training from scratch | `python scripts/train.py --corpus datasets/seed_corpus.jsonl --output data/manual_model --steps 120` |
| Resume training | `python scripts/resume_training.py --checkpoint data/manual_model/checkpoint.pt --corpus datasets/seed_corpus.jsonl --steps 40 --output data/manual_model` |
| Inference | `python scripts/infer.py --model-dir data/models/versions/<version> --prompt "User: calculate 2 + 2" --max-new-tokens 32` |
| Start API | `uvicorn backend.main:app --host 127.0.0.1 --port 8000` |
| Start worker | `python scripts/run_worker.py` (add `--once` to process one job) |
| Start frontend dev | `cd frontend && npm run dev` |
| Production frontend build | `cd frontend && npm run build` |
| Tests | `.venv/bin/python -m pytest -q` |
| Encrypted backup | `BACKUP_PASSPHRASE='long passphrase' python scripts/backup.py --output backups/backup.enc.json` |
| Restore backup | `BACKUP_PASSPHRASE='long passphrase' python scripts/restore_backup.py backups/backup.enc.json --force` |
| Rotate field encryption key | `python scripts/generate_key.py`; set `DATA_ENCRYPTION_KEY_PREVIOUS` to the old key and `DATA_ENCRYPTION_KEY` to the new one; stop traffic; `python scripts/rotate_keys.py`; remove the previous key; restart API and worker |
| Decrypt a data export | `EXPORT_PASSPHRASE='...' python scripts/decrypt_export.py --input export.enc.json --output export.json` (or `--use-app-key`) |
| Update application | `git pull`, reinstall deps, `init_db`, rebuild frontend, restart API/worker |
| Roll back deployment | redeploy the previous Git tag/image, keep the same database volume, run the previous backend image; restore a backup only if a schema/data change requires it |

## Training and the original model

- **Model:** `TinyTransformerLM` — token and learned positional embeddings, pre-LayerNorm decoder blocks, causal multi-head self-attention written directly with tensor operations, GELU MLP, tied output head, cross-entropy loss.
- **Reference baseline:** 320-token vocabulary, context 96, 2 layers, 4 heads, embedding size 96 → **262,080 parameters**, seed 1337, 120 steps, batch 16, AdamW, cosine learning-rate schedule with warmup, gradient clipping 1.0, CPU. Trained 10.772 s on the VM's CPU.
- **Tokenizer:** byte-level BPE learned from the training texts (256 byte tokens + END + merges). No pretrained tokenizer.
- **Reference results:** validation loss dropped from about 5.8 to 3.6546 (step 120); held-out test loss 2.59336, test perplexity 13.3746, token accuracy 0.3672 on 10 held-out seed examples. These are actual measured values stored in `data/models/versions/<version>/metrics.json` and the database.
- Training and candidate promotion flow is described in [docs/training/README.md](docs/training/README.md). Nothing is promoted without an explicit administrator approval.

Commands:

```bash
# Train a candidate through the admin UI or API (worker required), or standalone:
python scripts/train.py --corpus datasets/seed_corpus.jsonl --output data/manual_model --steps 120
python scripts/infer.py --model-dir data/manual_model --prompt "User: calculate 12 + 7 * 3" --max-new-tokens 40
```

The seed corpus is at `datasets/seed_corpus.jsonl`: 92 project-authored examples in 24 source groups, licensed CC0-1.0. See [datasets/README.md](datasets/README.md).

## Configuration

Copy `.env.example` to `.env` for local use. Required in production:

- `APP_SECRET_KEY` — signs session tokens.
- `DATA_ENCRYPTION_KEY` — 32-byte URL-safe base64 key for AES-256-GCM field encryption.
- `DATABASE_URL` — `postgresql+psycopg://...`; empty uses SQLite (`data/app.db`) for local development.
- `FRONTEND_URL`, `BACKEND_URL` — public URLs.
- `COOKIE_SECURE=true` behind HTTPS.
- Optional: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`; SMTP settings for real email delivery; `AUTH_EVENT_RETENTION_DAYS` (default 180) for authentication-event cleanup.
- Optional Cloud AI: `CLOUD_AI_PROVIDER` (`openai`, `anthropic`, `openrouter`, `openai_compatible`), `CLOUD_AI_MODEL`, `CLOUD_AI_BASE_URL`, `CLOUD_AI_API_KEY`, `CLOUD_AI_WEB_SEARCH` (default true), `CLOUD_AI_ENABLED`, `CLOUD_AI_TIMEOUT_SECONDS` (default 90). These can also be set in **Admin → System**, where the key is stored encrypted in the database and takes priority over the environment.

Never commit `.env`, `data/`, backups, model files from private data, or credentials. `.gitignore` excludes them.

### Cloud AI brain and internet access

The local engine is the default. To use a high-power model and live web search:

1. Open **Admin → System → Cloud AI brain & internet access**.
2. Choose a provider and enter an exact model ID for your account. Leave the model empty to use the provider default (`gpt-4.1` for OpenAI, `claude-sonnet-4-20250514` for Anthropic, `openai/gpt-4.1` for OpenRouter).
3. Paste the provider API key. It is encrypted with AES-256-GCM before storage and is never returned by the API. The field only shows the last four characters.
4. Keep **Internet web search** on. OpenAI uses the Responses API `web_search` tool, Anthropic uses the Messages API `web_search_20250305` tool, and OpenRouter uses its `web` plugin. Answers show cited sources when the provider returns them.
5. Save and click **Test saved connection**, then open **AI Workspace** and ask a general question. The chat header shows the active Cloud AI model.

`openai_compatible` connects to any Chat Completions endpoint at a custom base URL, but it has no native web search. Deterministic tools (calculator, reports, files, memory search) still run locally when a goal matches. If the provider call fails, the assistant says so and falls back to the local engine. When Cloud AI answers, the current request, recent conversation turns, and any retrieved private memory or approved knowledge are sent to the configured provider. Do not enable it if your users' prompts may not leave your server.

These adapters were tested with a mock HTTP provider and the admin/workspace UI was tested with a local mock provider. **No real OpenAI, Anthropic or OpenRouter key was available in this environment, so a live provider call, real web citations and real model IDs were not verified.**

### Google Sign-In setup

1. In Google Cloud Console create an OAuth 2.0 Client ID (Web application).
2. Add the authorized redirect URI: `https://your-domain.example/api/auth/google/callback` (local: `http://localhost:8000/api/auth/google/callback`).
3. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` in `.env` and restart the API.
4. The login and registration pages show “Continue with Google”. Without credentials the server returns HTTP 503 with a clear message and email/password still works.

The backend exchanges the authorization code server-side, validates the ID token claims against the configured client ID, and creates or links the account. Google is used only for authentication. **Live Google sign-in was not verified in this environment because no Google credentials were available.**

### Email delivery

If `SMTP_HOST` is empty, verification and password-reset tokens are returned as `debug_token` in non-production environments so local flows work. Set SMTP settings for real email. Real SMTP delivery was not verified here.

## Tests

```bash
.venv/bin/python -m pytest -q
```

The suite covers tokenizer training, model initialization/forward/loss/gradients/updates, checkpoint save/load, training reproducibility, grouped leakage-free splits, BM25 memory, Bayesian feedback learning, encryption and key rotation, encrypted backup/restore, Alembic upgrade/downgrade/re-upgrade, registration/login/logout/session events, Google-unconfigured behavior, user isolation, consent and withdrawal, dataset creation, approval-gated training/promotion, rollback, tool permissions, approvals, task cancellation, skills, worker recovery, encrypted export, persistence, Cloud AI configuration/protocol/fallback with a mock provider (8 tests), and the 35-step end-to-end workflow. See [REQUIREMENTS_STATUS.md](REQUIREMENTS_STATUS.md) for the latest actual run and evidence.

## Deployment

Docker Compose (PostgreSQL + API + worker + Nginx frontend):

```bash
cp .env.example .env    # set production secrets, POSTGRES_PASSWORD, URLs, COOKIE_SECURE
docker compose up -d --build
docker compose exec backend python scripts/bootstrap.py --admin-email admin@example.com --steps 120
# put TLS (Caddy/Nginx/Traefik) in front of port 8080, set COOKIE_SECURE=true, restart backend
```

Bare-metal server with systemd and Caddy examples: [deployment/server/README.md](deployment/server/README.md). Cloud notes: [deployment/cloud/README.md](deployment/cloud/README.md). Docker details and backup/restore: [deployment/docker/README.md](deployment/docker/README.md).

The Docker images and Compose file are provided but were **not built or deployed** in this environment (Docker is not available here). Application deployment was not verified on a public server.

## Data protection summary

- Private content (conversations, messages, memories, learning record text, task text, tool arguments/results, exports, dataset examples) uses AES-256-GCM authenticated encryption before storage.
- Passwords use Argon2id. Session tokens are random and stored only as SHA-256 hashes. Cookies are HttpOnly and SameSite=Lax; state-changing requests need the CSRF token.
- Every conversation, memory, task, export, session and learning record query is scoped by the authenticated user ID on the backend. Administrators cannot read conversation or memory content through the admin API.
- Users can withdraw consent, delete memories/conversations/contributions, export data as an encrypted file, revoke sessions and request account deletion. An administrator processes the purge; private rows are removed and dataset examples from that account are deactivated. Information already inside model weights requires retraining to remove.
- Login, logout, failed login, session creation, expiry and revocation are recorded in `authentication_events`, separate from learning data. Passwords, cookies, reset tokens and OAuth tokens are never written to activity logs or learning data. The `retention_cleanup` job deletes authentication events older than `AUTH_EVENT_RETENTION_DAYS` (default 180).
- Cloud AI is disabled by default. Its API key is encrypted at rest and excluded from the admin system-controls response. When an administrator enables Cloud AI, that fact is shown in the workspace and privacy policy, and the text needed for an answer is sent to the configured provider.

See [docs/privacy/README.md](docs/privacy/README.md) and [docs/authentication/README.md](docs/authentication/README.md).

## Known limitations (summary)

- The local neural model is tiny and trained on a small corpus. Without Cloud AI it cannot hold a general conversation; most useful answers come from deterministic tools and rules and are labeled as such.
- Cloud AI (OpenAI, Anthropic, OpenRouter, compatible APIs) is implemented and tested with a mock provider only. No real provider API key was available here, so live answers, real web search citations, provider rate limits and current model IDs are unverified. `openai_compatible` mode has no native web search. Internet access exists only through a configured Cloud AI provider.
- Google OAuth, SMTP delivery, GPU training and Docker deployment are implemented but unverified here (no credentials, no GPU, no Docker daemon).
- Retrieval is BM25/full-text plus metadata; semantic/vector retrieval using internally trained embeddings is not implemented.
- Memory vs. dialogue relations are not a general graph; graph-like relations are stored per memory but traversal is limited.
- Self-improvement proposals are generated from measured evidence and stored for review. The sandbox does not apply source-code edits automatically.
- Multi-agent orchestration is only a documented interface boundary; the product runs as one agent with tools and skills.
- Schema management uses Alembic with one baseline revision (`0001_initial`). Upgrade, downgrade and re-upgrade pass on SQLite; migrations have not been tested against PostgreSQL, and future model changes need new revisions.
- There is no dedicated queue server; the persistent DB-backed job queue with worker recovery is used instead of Redis.
- Evaluation focuses on held-out language-model loss/perplexity/accuracy, task completion, tool and permission tests, and feedback behavior. It does not claim broad reasoning benchmarks.

The full list is in section K of the final report and in [REQUIREMENTS_STATUS.md](REQUIREMENTS_STATUS.md).
