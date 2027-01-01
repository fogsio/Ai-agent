# Roadmap

This roadmap lists measurable next milestones. Nothing below is claimed as implemented unless it is in the code and verified.

## Near term (next release)

1. **Verified external integrations:** run a live Google OAuth login with real credentials; configure SMTP and test verification/reset delivery; deploy the Compose stack on a VPS with HTTPS; record evidence in `REQUIREMENTS_STATUS.md`.
2. **Schema migrations follow-up:** the Alembic baseline (`0001_initial`) and SQLite upgrade/downgrade test exist. Next: test migration from a prior backup, verify on PostgreSQL, and generate a reviewed revision for each future model change.
3. **Dedicated end-to-end suite in CI:** the `tests/end_to_end` test runs in the normal suite on a temporary database; add a browser-based smoke test (Playwright) against the built frontend when a browser runner is available.
4. **Model improvements with measurement:** KV cache for inference speed; configurable context and vocabulary; train/validation curves shown live from `training_runs`; compare multiple seeds to separate signal from noise.
5. **Evaluation expansion:** per-category evaluation set from approved corrections, repeated-error tracking, and task-completion metrics with a fixed, documented protocol.

## Medium term

- Semantic retrieval using embeddings trained inside this project (the transformer’s hidden state or a small contrastive model), evaluated against the BM25 baseline before switching.
- Richer memory consolidation: contradiction detection reports and standard merge suggestions. Authentication-event retention cleanup is implemented; automatic retention for user activity events and audit logs is still open.
- More local tools: CSV/JSON structured analysis, approved document parsing (text/PDF with explicit upload limits), local full-text search over the user’s workspace — all through the same permission layer and with tests.
- Skill discovery: propose skills when the same tested tool workflow succeeds repeatedly across a user’s tasks; include test cases automatically generated from successful runs (no external model).
- Sandbox execution for improvement proposals: apply a proposed patch only inside `sandbox/candidates/`, run tests, produce a diff and report, then require administrator approval to merge. Keep permission and security files excluded from automated changes.

## Longer term

- Optional multi-agent delegation with explicit per-agent permissions, budgets, audit trails and no permission expansion — only if benchmarks show a measurable benefit over the single-agent loop.
- Larger original models and GPU training (mixture-of-experts or deeper transformers) with quantization and efficient attention.
- Distributed training and object storage for checkpoints/datasets (requires storage abstraction code).
- Multilingual UI and language training, including Arabic data authored or licensed appropriately.
- Vision/audio modules trained from scratch or on appropriately licensed data — only when resources and evaluation protocol exist.

Each milestone must include tests and an honest status update in `REQUIREMENTS_STATUS.md`.
