# Review fixes: P0 / P1

This review addresses the 12 reported P0/P1 issues. P2 items remain intentionally deferred.

## P0

1. **Runtime secret validation** — `app.main.lifespan` calls `settings.validate_runtime()` before initializing the database engine. Empty, short, or `CHANGE_ME` secrets fail startup; mock LLM does not require an LLM API key.
2. **Salted API-key verification** — API keys are stored as HMAC-SHA256 using `AGENTGUARD_HASH_SALT`; authentication uses `api_key_matches()` / `hmac.compare_digest`. Existing keys created by the old unsalted hash must be rotated with `python -m scripts.rotate_api_key --username <name>`.
3. **Task JWT endpoint** — `GET /api/v1/tasks/{task_id}/token` is implemented in `app/services/token_service.py`. It checks owner/admin, only issues for queued/running tasks, sets `aud=gateway`, and uses `task_token_ttl_seconds` (default 900). The MCP demo now obtains its token through this service rather than signing one directly in the script.
4. **Audit query endpoint** — `GET /api/v1/tasks/{task_id}/audit` checks owner/admin and returns events ordered by `created_at ASC, id ASC`.
5. **CORS** — FastAPI installs `CORSMiddleware` using `settings.allowed_origins` and explicit methods/headers.
6. **Task lifecycle** — `mark_running`, `mark_completed`, and `mark_failed` enforce legal state transitions, update timestamps/result/error fields, and append lifecycle audit events. A Worker is still not included.

## P1

7. **One path normalizer** — `security/permissions/paths.py` is the shared implementation used by template validation, policy evaluation, and workspace resolution. Workspace resolution retains the symlink-boundary check.
8. **Single quota source** — `tasks.max_tool_calls` was removed from the ORM model. Runtime quota checks use `task_authorizations.max_tool_calls`; `tasks.tool_call_count` remains the mutable counter. Migration `0002` drops the duplicate column.
9. **Client idempotency key** — MCP `read_file` and `call_echo` require `call_id`; the policy request carries it; `audit_events` has a unique `(task_id, client_call_id)` constraint. Duplicate IDs are denied before downstream execution and audited. Concurrent duplicate inserts are handled via the unique constraint and rollback path.
10. **Stable policy errors** — `PolicyReason` centralizes reason codes; `PolicyDecision.reason_code` and `PolicyDeniedError` expose stable machine-readable codes to Gateway callers.
11. **Downstream failure audit** — Gateway catches downstream transport/tool errors, writes `tool.call.failed` with the client call ID in its payload, then returns the stable `downstream_failed` error.
12. **Strong policy context** — `SecurityContext` is a typed dataclass. `evaluate_tool_call()` accepts `SecurityContext | None` and no longer uses `Any`/`getattr` for authorization data.

## P2 intentionally deferred

The planned `tool_calls`, `policy_decisions`, `approvals`, `data_*`, and `policy_versions` tables; database/email tools; minimizer/lineage/approval modules; Agent Runtime and Worker; service-container deployment; YAML rule evolution and policy-version binding remain future milestones.

## Verification

- `python -m compileall -q .`: passed.
- `python -m pytest -o addopts='' -q`: **46 passed, 8 skipped**.
- `alembic heads`: `0002 (head)`.
- `AGENTGUARD_DATABASE_URL=mysql+asyncmy://u:p@localhost/db alembic upgrade head --sql`: generated MySQL migration SQL successfully.
- Skips: MCP tests because `httpx2` is not installed in this environment; MySQL API integration tests because `AGENTGUARD_TEST_DATABASE_URL` is not configured. These are not counted as passed. Ruff is also not installed here, so Ruff checks were not run.
