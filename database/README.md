# Database

The application uses SQLAlchemy 2 with SQLite for local development and PostgreSQL for production. All ORM models and constraints are defined in `backend/models.py`; tables are created by `init_db()` in `backend/db.py` (called by the API on start and by `scripts/bootstrap.py`).

## Tables (32)

`users`, `user_roles`, `authentication_identities`, `sessions`, `authentication_events`, `user_activity_events`, `conversations`, `messages`, `feedback`, `learning_consents`, `learning_records`, `memories`, `memory_versions`, `knowledge_records`, `datasets`, `dataset_examples`, `dataset_versions` (model class `DatasetVersion`), `model_versions`, `model_checkpoints`, `training_runs`, `evaluation_results`, `tasks`, `task_events`, `tool_registry`, `tool_calls`, `skills`, `skill_versions`, `approval_requests`, `permission_grants`, `improvement_proposals`, `experiments`, `audit_logs`, plus operational tables `jobs`, `data_exports`, `verification_tokens`, `user_tool_preferences`, `experience_records`, `system_controls`, `user_preferences`-equivalent JSON on `users`.

## Data separation

| Category | Where it lives | Protection |
|---|---|---|
| Authentication data | `users` (Argon2id hash), `authentication_identities`, `sessions` (SHA-256 token hash), `verification_tokens` (hashed) | Not used as learning data; audit logs carry no secrets |
| Private conversation data | `conversations`, `messages`, `feedback` | Text encrypted with AES-256-GCM; every query filtered by `user_id` |
| Personal memory | `memories`, `memory_versions` | Content encrypted; BM25 runs only on that user's decrypted records |
| Shared learning data | `learning_records`, `datasets`, `dataset_examples`, `dataset_versions` | Pseudonymous; sanitized; consent-checked; review required |
| Model artifacts | Files under `data/models/versions/<version>/`, registry rows in `model_versions`, `model_checkpoints`, `evaluation_results` | Training must use approved dataset text; checkpoint dir separate from source |
| Operational logs | `authentication_events`, `user_activity_events`, `audit_logs`, `jobs` | No passwords/cookies/tokens; activity analytics reads aggregate counts |

## Indexing and constraints

- Primary keys are UUID strings. Foreign keys are enabled (SQLite `PRAGMA foreign_keys=ON`).
- Unique constraints exist for email, user+provider identities, dataset version, model version, tool name, skill version and similar natural keys.
- Explicit indexes cover `user_id`, timestamps, statuses and foreign-key columns used by list/queries.
- Content columns that hold private text are `*_enc` (`LargeBinary`/`Text`). The ciphertext includes a key version and authentication tag.

## Migrations — current status

`init_db()` / `Base.metadata.create_all()` creates missing tables. There is **no Alembic migration history yet**. For a new installation this is sufficient. For schema changes on an existing production database, back up first, then either add a manually reviewed SQL migration or introduce Alembic before changing models. This gap is tracked in `REQUIREMENTS_STATUS.md`.

## Backups

Use `scripts/backup.py` (recommended, authenticated encryption, includes checkpoints) and `scripts/restore_backup.py`. Raw `pg_dump`/`pg_restore` works but leaves private fields encrypted with the application key; keep `DATA_ENCRYPTION_KEY` separate from the dump.
