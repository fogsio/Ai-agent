# Privacy and data governance

## What is stored and where

- Account: email, display name, Argon2id password hash, role, status, preferences (JSON), timestamps.
- Content: conversations and messages, personal memories with version rows, feedback, tasks and task events, approvals, tool calls, learning consent history, sanitized learning records, encrypted data exports.
- Sessions and activity: session rows (hashed token), encryption-safe authentication events, application activity events, audit log, jobs, verification tokens (hashed).
- Artifacts: model checkpoints (trained from approved dataset text), dataset versions/examples (encrypted), experiment reports in `sandbox/`.

Private text is encrypted with AES-256-GCM before it reaches the database. Encryption keys come from environment variables/secret manager, never from the database or repository. The key file is never next to the data in production. In local development only, missing keys are generated into `data/dev_*` (gitignored, mode 600).

## Isolation model

- Every query for conversations, messages, memories, tasks, sessions, exports, approvals, learning records (user view) and tool calls filters by `user_id = authenticated user`.
- Objects belonging to another user return 404 rather than leaking existence.
- Admin user detail exposes account status, counts, consent summary, auth events and sessions — not conversation/memory text.
- Admin access to learning records/dataset examples is audited. There is no API for administrators to read private conversations or private memories.
- Private workspace files live under `data/workspace/<user_id>/`; path traversal is rejected.
- BM25 memory search only receives the requesting user's decrypted memories. Shared learning records are pseudonymous and never expose a user ID to other users.

## Cloud AI processing (optional, admin-controlled)

- Cloud AI is off by default. With no provider key, no chat content leaves the server; the local engine answers.
- When an administrator enables Cloud AI, a general chat request, recent conversation turns, and any retrieved private memory or approved knowledge are sent to the configured provider (OpenAI, Anthropic, OpenRouter or an OpenAI-compatible endpoint) to produce that answer. The provider's own retention and privacy terms then apply. The workspace header, composer hint and privacy policy state when Cloud AI is active.
- Deterministic tool calls, workspace files, local memory storage, learning records and local model training stay on this server. Cloud AI output is not used automatically for local model training; feedback still follows the explicit consent and review flow.
- The Cloud AI API key is stored encrypted with AES-256-GCM and is never returned by the API or written to logs. Admin changes and connection tests are recorded in the audit log without the key.

## Learning consent and withdrawal

- Consent is opt-in. A `learning_consents` row records every change with policy version and timestamp. Conversation rows snapshot consent at write time.
- Learning records are created only when consent is active, global learning is enabled and feedback is submitted. Text is sanitized before storage (emails, credentials, API keys, card-like and phone-like numbers, long identifiers).
- Users can toggle consent at any time, review their contributions in the Privacy Center, and delete individual records. Withdrawing consent marks pending learning records withdrawn and deactivates dataset examples derived from that user where required. Deletion deactivates examples tied to the record. Future datasets exclude inactive examples.
- **Limitation:** removing data already learned by neural weights is not possible through record deletion alone. It requires retraining a model on a dataset that excludes the data, or a validated unlearning procedure (not implemented). This is stated in the UI and policy.

## Exports and deletion

- Encrypted export: `POST /api/privacy/export` builds a JSON bundle (profile, preferences, conversations, messages, memories with versions, feedback, consent, learning contributions, sessions, auth/activity events, tasks, approvals, knowledge records) and encrypts it with AES-256-GCM. With a user passphrase, the key is derived with scrypt and stored nowhere; without a passphrase, the server key is used. Files live in `data/exports/` (gitignored), download requires the owning session, default expiry 24 h, and deletion is available. Logs record export creation/download/deletion without contents. `scripts/decrypt_export.py` decrypts locally.
- Account deletion: `POST /api/privacy/delete-account` revokes sessions, marks the account `pending_deletion`, logs the request and clears the cookie. An administrator processes the purge from Admin → Users (`POST /api/admin/users/{id}/purge`): private rows are deleted, learning records removed, dataset examples deactivated, audit entries kept with minimal identifiers, and the account row removed/anonymized as implemented in `backend/privacy/service.py`. A user can also use “Edit” on memories and delete conversations/memories directly.

## Retention and operational data

- `retention_cleanup` job: expires stale approvals, deletes expired exports, marks expired sessions and writes `session_expired`, removes old verification tokens and deletes authentication events older than `AUTH_EVENT_RETENTION_DAYS` (default 180; configure in `.env`).
- Authentication events and activity events are used in aggregate for analytics. They never contain passwords, session cookies, reset tokens, OAuth access tokens or other secrets. Automatic pruning is implemented for authentication events only; user activity events and audit logs have no automatic purge yet — see the status file.
- Errors recorded in job errors and logs must avoid private content; learning text is never put in server logs.

## Activity analytics

`backend/activity/service.py` computes total registered users, DAU/WAU/MAU, new registrations, returning users, login frequency, average session duration, conversation frequency and average conversations per user, feedback submission rate, feature usage, job counts and common job errors. These are shown only in the admin overview/activity pages.

## Data categories kept separate

Authentication data, private conversation data, personal memory, shared learning data, operational analytics, and model training artifacts are separate tables and services. Authentication secrets never enter learning datasets or analytics.
