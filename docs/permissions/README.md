# Permissions, tools, skills and autonomy

## Execution-layer enforcement

All tool execution goes through `backend/tools/service.py:execute_tool()`. An approval decision does not bypass it: approving re-checks the owner's permissions and system controls before running. The model cannot grant permissions, change autonomy level, disable controls or call a tool that the layer rejects.

Checks in order:

1. Tool exists in `tool_registry`.
2. Tool is globally enabled by an administrator.
3. User has not disabled the tool in their own preferences (Tool Manager).
4. Required permission is granted: administrators have all; otherwise `permission_grants` row if present, else `DEFAULT_USER_PERMISSIONS` (`tools.calculator`, `tools.data_analyze`, `memory.read`, `memory.write`, `knowledge.read`, `files.read`, `files.write`, `reports.generate`, `tasks.schedule`).
5. System controls: `emergency_stop` blocks everything; `task_execution_paused` blocks tools.
6. Required arguments exist; values are bounded by each tool's limits (expression length, list size, text length, allowed file suffixes, 100 KB file limit, workspace path jail).
7. Approval requirement: computed from user autonomy level and tool risk.
8. Execution with duration check against the tool timeout; outcome and arguments are recorded encrypted; experience record updated.

## Built-in tools

| Tool | Risk | Side effect | Notes |
|---|---|---|---|
| `calculator` | low | none | Bounded AST evaluation: numbers, `+ - * / % **`, `sqrt`, `abs`, `round`. No `eval`, no shell. |
| `data_analyze` | low | none | count, sum, mean, median, min, max, sample std dev. |
| `memory_write` | low | adds private memory | Current user only. |
| `memory_search` | low | none | BM25 over the user's own memories. |
| `knowledge_search` | low | none | Approved shared knowledge + own records. |
| `file_read`, `document_inspect` | low | none | Private workspace only, safe text extensions, 100 KB. |
| `file_write` | medium | creates/replaces a workspace file | Needs approval at levels 1–2; runs within limits at level 3. |
| `report_generate` | low | none | Markdown returned in the result, not written to disk. |
| `schedule_task` | low | adds a pending task | Own task list only. |

There is **no shell/command execution tool**, no arbitrary network tool, and no external account write tool in this release. External integrations would be optional tools with explicit authorization; none are implemented.

## Autonomy levels

- **Level 1 — Suggestion:** every tool call creates an approval; nothing executes until the user approves.
- **Level 2 — Approval (default):** low-risk tools with no side effect run immediately; side-effecting or higher-risk tools create an approval.
- **Level 3 — Bounded autonomous:** approved medium-risk local tools run directly within permission and resource limits; high-risk tools still require approval.

Levels are stored in `users.preferences.autonomy_level` and can be set in Settings. They never expand permission grants or bypass administrator controls.

## Approvals

- Stored in `approval_requests` with user, target type (`tool`, `model_promotion`, `improvement`), action, reason, permissions, expected side effects, risk, expiry (1 hour for tools, 7 days for models/improvements), decision, decider, note.
- Pending approvals expire automatically when read/listed (`expire_stale_approvals`). Rejecting a tool approval marks the task failed. Cancelling a task expires its pending approval. Approving a model promotion promotes the model and retires the previous one.
- Only the requesting user or an administrator can decide a personal tool approval. Only administrators can decide model promotion and improvement approvals.

## Skills

A skill is a versioned workflow of existing tools (`backend/skills/service.py`). Creation validates each step's tool and computes required permissions as the union of the tools' permissions. It cannot add permissions. A skill must pass all its test cases (`test_skill_version`) before activation. Every execution passes through `execute_tool` per step, so approvals, system controls, permissions and timeouts apply step by step. Built-in skills: `calculate_expression`, `summarize_numbers`, `make_report`. Users can create their own, add versions, test, activate, disable and roll back to a tested version. Built-in skill changes require an administrator.

Limitation: a first step that executes before a later step needs approval can leave partial side effects; the task is then marked `awaiting_approval`. Workflows with side-effecting steps should be checked in the Approval Center.

## Controlled self-improvement

- Evidence sources: learning records (corrections/negative feedback), failed jobs, model evaluation results. `POST /api/admin/proposals/generate` produces inspectable `improvement_proposals` rows; it never edits code or permissions.
- Candidate model experiments are the implemented sandbox path: separate version folders, held-out comparison, written report, approval gate, rollback.
- Administrative proposal approval allows isolated sandbox work only. There is no automated source-code patching, no automatic deployment, and no path for the agent to alter security settings.
