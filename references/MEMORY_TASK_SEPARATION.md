# Memory-Task Separation Architecture (`v5.2.1`)

`v5.1.4` delivers tamper-evident memory reads, HMAC-SHA256 task capability tokens, claim-to-evidence verification, zero-shell MCP verification, and recoverable 2PC WAL recovery across `runtime/memory_separation.py`, `runtime/scheduler.py`, `runtime/context_gateway.py`, `runtime/b2b_runtime.py`, and `integrations/mcp_server.py`.

## Controls and assumptions

1. **Read-Time Tamper Detection**: `promotion_audit.jsonl` stores `content_sha256` for every promoted fact; `retrieve_namespace()` / `MemoryGateway.read_for_task()` verify both the 256-bit audit chain and every fact's recomputed digest — Fail-Closed (`TAMPERED_MEMORY_FACT_DETECTED`) on any disk tampering.
2. **Task Capability Tokens (Anti-Impersonation)**: `save_acl_policy()` issues a 256-bit HMAC-SHA256 `task_token`. All MCP memory tools enforce `require_task_token=True` and honor server-pinned `B2B_MEMORY_ROOT` / `B2B_TASKS_ROOT`.
3. **Claim-to-Evidence Binding & Zero-Shell MCP Verify**: `MemoryVerificationAuthority.verify_and_attest()` verifies that `evidence_files` substantiate the candidate claim and never exposes `check_cmd` / `allow_shell=True`.
4. **Recoverable 2PC WAL**: `recover_pending_promotions()` checks `promotion_audit.jsonl` for `tx_id` first — rolling forward if audit committed before crash, or rolling back `facts.jsonl` if not.
5. **Core Lifecycle Integration**: `scheduler.plan_next()`, `context_gateway.build_handoff_package()`, `b2b_runtime.py handoff`/`plan-next`, and MCP `b2b_handoff`/`b2b_plan_next` all forward ACL- and token-gated `SHARED_MEMORY`.

## v5.1.4 Trust Boundary & Integrity Closure
- **Full-Field Fact Digest (`compute_fact_integrity_sha256`)**: Covers all 15 semantic & retrieval-affecting fields (`keywords`, `tags`, `links`, `priority`, `status`, `valid_to`, `needs_review`, etc.) so metadata tampering fails closed and logs to `security_events.jsonl`.
- **Keyed HMAC Audit Chain**: Every `promotion_audit.jsonl` record carries `audit_hmac_sha256` keyed via `B2B_AUTHORITY_KEY_HEX` or external `authority_key_path` outside `memory_root`.
- **Structured Evidence + Anti-Fiction Guard**: Evidence must be structured JSON/JSONL or an explicit assertion (`subject.predicate = value`) with zero fiction/negation markers.
- **MCP execution** — The server accepts registered IDs scoped to the configured
  project. Legacy shell and executable allowlist settings no longer grant execution.

## v5.1.7 migration

Local evidence is either an exact `subject.predicate = value` assertion or JSON/JSONL
with only subject, predicate, value. Use a separate evidence file for commentary.
Local assertions establish matching content. They cannot establish objective truth.
The receipt's evidence_class is descriptive. Admission uses the authenticated verifier ID.

Set `B2B_TRUSTED_NAMESPACES` to comma-separated namespaces (or `*`) to require
a trusted server-side Python verifier callback when attesting and promoting new facts.
Under `B2B_MCP_STRICT_ROOTS=1`, this applies to every namespace. Standalone MCP cannot
supply callbacks. Have the trusted operator run `verify_and_attest(..., verifier_fn=...)`
in a trusted process before promoting. Existing historical facts keep their original trust level.
Review existing records separately before relying on them under a stricter policy.

Strict startup needs B2B_MEMORY_ROOT and the original 32-byte key supplied as
B2B_AUTHORITY_KEY_HEX or via a provisioned absolute B2B_AUTHORITY_KEY_PATH
outside the memory, project and task roots. Set B2B_TASKS_ROOT for task operations
and B2B_PROJECT_ROOT for verification. Keep roots distinct and restrict host permissions.
Move the original key under operator control when changing deployment modes. Back up
first, validate the complete audit and permissions, then retire redundant local copies.
Never substitute a new key for an existing signed history. Restart after configuration changes.

## v5.1.5 Memory and task lifecycle

- **Independent lifespan:** moving/archiving a task workspace does not modify the
  shared memory root. Keep the roots separate; the source task's ledger remains
  provenance rather than the live store for already-promoted knowledge.
- **Read without mutation:** the shared gateway retrieves facts with
  `record_access=False`. Ordinary reads of a settled namespace therefore do not
  update shared access statistics. Pending WAL recovery may still write recovery
  data. Task-local Mode C keeps its access-counter behavior.
- **Verified revision:** the next approved promotion for the same subject and
  predicate closes the previous fact's validity interval and preserves both
  versions. The new signed promotion record contains `fact_updates` with the
  earlier and later integrity digests. The original signed records are not
  rewritten. Read-time verification replays those transitions.
- **Commit point:** a durable signed promotion audit is the commit point.
  Pre-commit exceptions restore the pre-image; post-commit marker errors preserve
  the post-image. Recovery validates the existing committed projection before
  finalizing. Missing recovery material requires manual intervention.
- **Audit:** `b2b memory-audit --memory-root <path>` and existing MCP
  `b2b_memory_audit` report `ok`, `chain_ok`, `namespace_checks`, and
  `wal_recovery`. A valid chain alone does not imply a healthy projection.
- **Budget:** the character cap covers the rendered fact-text and its separator;
  JSON metadata/envelopes are not token-budget measurements.

### Upgrade and limitations

Back up the shared memory root, including the authority key, and task workspaces
before upgrading. Existing healthy signed v5.1.4 records are accepted as the
initial digests without re-signing them. If an older store has already become
inconsistent after a temporal update, do not silently re-sign or overwrite it:
restore a known-good backup or perform operator-reviewed recovery. Older
runtimes do not understand the new signed revision deltas; do not downgrade a
store after writing v5.1.5 promotions without restoring a matching backup.

These invariants were exercised with deterministic local regression tests and
simulated I/O failures; real power-loss and multi-host operating-system
isolation require separate validation. The local CLI is a trusted operator
interface. Maintaining filesystem isolation and protecting the authority key
remain deployment responsibilities.
