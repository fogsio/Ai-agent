# Database

The application uses SQLAlchemy 2 with SQLite for local development and PostgreSQL for production. All ORM models and constraints are defined in `backend/models.py`.

Schema management uses **Alembic** (`alembic.ini`, `migrations/`). The baseline revision `0001_initial` creates the full original schema from the ORM metadata; existing databases that predate Alembic receive an `alembic_version` row without data loss. `init_db()` in `backend/db.py` runs `alembic upgrade head` and is called by the API on start, by `scripts/bootstrap.py` and by the worker.

## Tables (37)

`approval_requests`, `audit_logs`, `authentication_events`, `authentication_identities`, `conversations`, `data_exports`, `dataset_examples`, `dataset_versions`, `datasets`, `evaluation_results`, `experience_records`, `experiments`, `feedback`, `improvement_proposals`, `jobs`, `knowledge_records`, `learning_consents`, `learning_records`, `memories`, `memory_versions`, `messages`, `model_checkpoints`, `model_versions`, `permission_grants`, `sessions`, `skill_versions`, `skills`, `system_controls`, `task_events`, `tasks`, `tool_calls`, `tool_registry`, `training_runs`, `user_activity_events`, `user_tool_preferences`, `users`, `verification_tokens`.

## Data separation

| Category | Where it lives | Protection |
|---|---|---|
| Authentication data | `users` (Argon2id hash), `authentication_identities`, `sessions` (SHA-256 token hash), `verification_tokens` (hashed) | Not used as learning data; audit logs carry no secrets |
| Private conversation data | `conversations`, `messages`, `feedback` | Text encrypted with AES-256-GCM; every query filtered by `user_id` |
| Personal memory | `memories`, `memory_versions` | Content encrypted; BM25 runs only on that user's decrypted records |
| Shared learning data | `learning_records`, `datasets`, `dataset_examples`, `dataset_versions` | Pseudonymous; sanitized; consent-checked; review required |
| Model artifacts | Files under `data/models/versions/<version>/`, registry rows in `model_versions`, `model_checkpoints`, `evaluation_results` | Training must use approved dataset text; checkpoint dir separate from source |
| Operational logs | `authentication_events`, `user_activity_events`, `audit_logs`, `jobs` | No passwords/cookies/tokens; activity analytics reads aggregate counts; old auth events are pruned by `retention_cleanup` (`AUTH_EVENT_RETENTION_DAYS`, default 180) |

## Indexing and constraints

- Primary keys are UUID strings. Foreign keys are enabled (SQLite `PRAGMA foreign_keys=ON`).
- Unique constraints exist for email, user+provider identities, dataset version, model version, tool name, skill version and similar natural keys.
- Explicit indexes cover `user_id`, timestamps, statuses and foreign-key columns used by list/queries.
- Content columns that hold private text are `*_enc` (`LargeBinary`/`Text`). The ciphertext includes an authentication tag and associated data.

## Migrations

```bash
.venv/bin/alembic upgrade head     # apply migrations
.venv/bin/alembic current          # show the current revision
.venv/bin/alembic revision --autogenerate -m "describe change"   # future schema changes
```

Current revision: **`0001_initial`** (baseline only). It was tested on an empty SQLite database (upgrade, downgrade to base, upgrade again) by `tests/unit/test_migrations.py`. The API and bootstrap also stamp existing local databases created before Alembic.

Important limits: only the baseline revision exists. Adding future schema changes requires new revisions generated from the models and reviewed by hand. The Alembic upgrade path has **not been run against PostgreSQL** in this environment. Back up the database before every migration.

## Backups

Use `scripts/backup.py` (recommended, authenticated encryption, includes checkpoints) and `scripts/restore_backup.py`. Raw `pg_dump`/`pg_restore` works but leaves private fields encrypted with the application key; keep `DATA_ENCRYPTION_KEY` separate from the dump.
