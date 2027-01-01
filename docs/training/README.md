# Training and the learning pipeline

## Three learning mechanisms

| Mechanism | What changes | How it is verified |
|---|---|---|
| Memory-based | Private `memories` rows; retrieval changes the next answer immediately | Memory CRUD + BM25 ranking + cross-user isolation tests; “remember that …” in the workspace |
| Experience-based | `experience_records` (Beta-Bernoulli) for answer style and tool success; corrections stored as procedural memory; preference adaptation | Feedback tests: positive/negative feedback changes future `chat_style` selection and correction text is applied later |
| Neural | A new candidate checkpoint under `data/models/versions/<version>/`; production weights change only after approval | Training tests prove weights change, loss decreases, checkpoint reloads; candidate promotion and rollback integration tests |

## Data flow

1. **Collect:** a user with active consent gives feedback (and optionally a correction) on an assistant message. The global switch `learning_enabled` must be on. Unknown/private text is passed through `sanitize_text()` (emails, credentials, API keys, long numbers replaced with placeholders). Records are upserted per `(conversation, message, user)` with pseudonymous user reference, category, quality/confidence, review status `pending`, consent status `granted`. Without consent, no learning record is created.
2. **Review:** an administrator opens Admin → Learning, sees sanitized records, and approves or rejects. Approving marks verified facts/corrections; withdrawn records cannot be approved. Every view/decision is audited.
3. **Prepare:** Admin → Learning “Queue dataset preparation” (or `prepare_dataset()`). It includes the approved seed corpus (if checked) and approved records from consenting users (with `include_seed=false`, only user records). Dataset examples are encrypted, grouped by source (`conversation:<id>` or seed `source_group`), split 80/10/10 by group with SHA-256 ordering. A dataset version row stores counts, checksum, provenance and status. Duplicate texts are dropped.
4. **Train:** Admin → Model Lab or `queue_candidate_training()` enqueues `train_candidate`. The worker trains in `data/models/versions/<new-version>/` from random initialization with grouped train/validation text. It never overwrites or activates an existing version.
5. **Evaluate:** after training, the worker evaluates test texts with the candidate and, if present, the active model (`baseline_test`, delta). Metrics are stored in `model_versions.evaluation_results`, `evaluation_results`, `training_runs.metrics` and the experiment report under `sandbox/reports/`.
6. **Approve:** the worker creates an `experiments` row, an `improvement_proposals` row and a pending `model_promotion` approval with the report as the reason. The candidate stays `deployment_status=candidate`, `approval_status=pending`.
7. **Deploy:** an administrator approves the request. The approvals service calls `promote_model()`: previous active model becomes `retired`, candidate becomes `active/approved`, inference cache is cleared, audit log records the change. Rejecting marks the candidate rejected. `rollback_model()` re-activates a previously approved model with an audit record.

Manual training commands are in the top-level README. The standalone `scripts/train.py` writes checkpoints + `metrics.json` to the output directory and does not change the production registry; use the admin Model Lab to promote.

## Reference baseline run (actual)

- Dataset `ds-20261231060728-f5f8c5`: 92 examples (62 train / 20 validation / 10 test) from `datasets/seed_corpus.jsonl`.
- Config: vocab 320, block 96, 2 layers, 4 heads, 96 embedding, 120 steps, batch 16, LR 0.003, seed 1337, CPU.
- Result: 262,080 parameters; train loss 5.77 at step 1 → 2.25 at step 120; validation loss 4.17 (step 20) → 3.8066 (40) → 3.6765 (60) → 3.7128 (80) → 3.6538 (100) → **3.654552** (120); validation perplexity 38.65; validation token accuracy 0.1389; held-out test loss **2.59336**, perplexity **13.3746**, token accuracy **0.367188** on 768 tokens; duration 10.772 s; device CPU. Checkpoints: `checkpoint.pt` plus `checkpoint_step_40/80.pt`.
- Interpretation: the loss decrease is real and measured. The tiny model and small corpus limit generalization; the test loss differs from validation loss because the test split is small (10 examples). Do not generalize these numbers beyond this corpus.

## Reproducibility

Seeds are set with `torch.manual_seed`; data split order is deterministic (SHA-256 of group key). CPU training with the same versions and seed is reproducible within PyTorch numeric limits. Evaluation and training configuration, dataset version, seed, device, duration and parameter count are recorded on each model row and report. The test suite includes a reproducibility check for the training loop.

## Resource management

- Training steps are capped by `TRAINING_MAX_STEPS`; the admin API validates architecture ranges.
- `training_paused` stops queued training jobs from starting; `emergency_stop` stops all job processing; cancellation marks `cancel_requested` and the training loop stops at the next progress update.
- Worker timeouts and bounded retries are stored per job. `recover_stale_jobs()` re-queues abandoned running jobs once the timeout passes if attempts remain.
- Backups of model files must include `data/models/versions/`; the application backup script does this by default.
