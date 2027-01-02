# Brick-by-Brick v5.3 — Event Dictionary & Field Report Privacy Contract (T01 / R01)

**Schema Version:** `b2b-field-report-1.0`  
**Scope:** Local-only diagnostic reporting (`/b2b-report`, `b2b export-report`, `b2b_export_report`) and ledger-isolated MCP tool telemetry (`.b2b/mcp_usage.jsonl`).

## 1. Architectural Boundaries (Invariants)
- **Local-only by default**: Exporting a field report writes `.b2b/B2B_FIELD_REPORT.md` locally. Brick-by-Brick never uploads telemetry or reports automatically.
- **Strictly read-only on authoritative state**: Report export reads `.b2b/events.jsonl` plus `.b2b/evidence/EV-*.json` and `.b2b/mcp_usage.jsonl` read-only and never modifies ledger state, task status, or `GlobalMemoryStore`.
- **No memory body access**: Long-term memory content is never read during report generation.
- **Dynamic usage log cap**: `.b2b/mcp_usage.jsonl` is isolated from `.b2b/events.jsonl`, fails silently on I/O errors so task execution is never impacted, and auto-prunes its oldest half using `resolve_dynamic_usage_cap_bytes()` (2 MiB default baseline, dynamically scaled down to 512 KiB under low disk `< 200 MiB`, up to 8 MiB on roomy disks with large ledgers, or overridden via `B2B_USAGE_MAX_BYTES` clamped to `[256 KiB, 50 MiB]`).

## 2. Field Allowlist & Explicit Exclusions

| Field | Type | Allowed Content | Notes |
| --- | --- | --- | --- |
| `report_schema_version` | string | `"b2b-field-report-1.0"` | Fixed versioned schema identifier |
| `b2b_version` | string | Semver string | Local runtime/skill version |
| `mode` | string | `"Mode A (Runtime)"` / `"Mode B (Protocol Only)"` | Pure protocol reports self-declare source |
| `evidence_level` | string | `"runtime_ledger"` / `"partial_or_missing"` / `"protocol_self_report"` | Never claims runtime enforcement in Mode B |
| `os_family` | string | `"windows"` / `"macos"` / `"linux"` / `"other"` | Coarse OS only; no kernel/hostname |
| `task_category` | string | Fixed enum from ALLOWED_TASK_CATEGORIES | Defaults to `"unspecified"` |
| `ledger` | object | `attempts_total`, `unique_events`, `bricks_total`, `bricks_by_state` | Distinguishes raw attempts vs deduplicated events |
| `event_outcomes` | object | `detected`, `blocked`, `confirmed`, `resolved`, `false_positive`, `unreviewed` | 6-state lifecycle outcome buckets |
| `extended_events` (opt-in `--extended`) | list | Per-report ephemeral `RPT-001` IDs, relative seq, outcome, `false_positive` | Only included when `--extended` is requested |
| `verification` | object | `source`, `runs`, `passed`, `failed`, `unknown`, `ledger_runs`, `cache_hits`, `blocked_by_gate`, `duration_buckets` | Real denominators |
| `guard_signals` | object | Counts by allowlisted `GUARD_EVENT_TYPES` | See Section 3 |
| `mcp_usage` | object | `calls_total`, `errors_total`, `unique_tools_used`, `by_tool` (name, calls, errors, duration buckets) | No tool arguments or responses |
| `usage_cap_bytes` / `usage_cap_mode` | int / string | Effective byte cap and resolution mode | `dynamic_adaptive`, `dynamic_low_disk`, `dynamic_default`, `config_custom`, `env_override` |
| `missing_data_flags` | list[string] | Missing or truncated log markers | Explicit `"unknown"` / partial markers |
| `redaction_hits` | int | Count of defense-in-depth `RedactionHook` scrubs | Second-pass safety net |

**Explicitly Excluded (Never Emitted)**: file paths, repository or project names, source code, diffs, CLI arguments, user prompts, long-term memory text, raw log bodies, credentials/tokens/API keys, device/machine IDs, exact wall-clock timestamps, or stable user identifiers.

## 3. Event Dictionary (`GUARD_EVENT_TYPES`)

| Event Type | Meaning |
| --- | --- |
| `DRIFT_DETECTED` | Origin hash mismatch or scope drift detected |
| `ORIGIN_AMENDED` | User-authorized `[B2B:ORIGIN:AMEND]` recorded |
| `VERIFY_PASSED` | Brick passed mechanical verification gate |
| `VERIFY_FAILED` | Brick failed verification gate and was blocked |
| `ROLLBACK_APPLIED` | Snapshot or brick rollback executed |
| `CHECKPOINT_SAVED` | Verified brick checkpoint persisted |
| `ANTIBODY_BLOCKED` | Known failure pattern blocked by immunity guard |
| `SECURITY_BLOCKED` | Path traversal, shell injection, or secret policy block |
| `TIME_TRAVEL_ROLLBACK` | Restore from a named checkpoint |
| `HUMAN_GATE_PAUSED`, `GATE_PAUSED` | Human-in-the-loop gate paused execution |
| `GOAL_EXTENDED` | Goal-Horizon self-extension recorded |

## 4. Processing Pipeline & Threat Model
1. **Read-only load** of `.b2b/events.jsonl` plus `.b2b/evidence/EV-*.json` and `.b2b/mcp_usage.jsonl` (malformed/truncated lines increment corrupt counters and populate `missing_data_flags`).
2. **Allowlist projection & aggregation** (unknown fields are dropped, never forwarded).
3. **Second-pass redaction** through `runtime/redaction.py` (`redact_obj` / `redact_text`) as defense in depth against accidental secret injection in coarse labels.
4. **Local Markdown preview** written to `.b2b/B2B_FIELD_REPORT.md` for user inspection before any voluntary GitHub Issue submission.

## 5. Interpreting RC2 numbers

Use `state_to` with legacy `to_state` fallback. GLOBAL and T00_BASELINE are control records. Receipt counts include cache hits and exclude cache copies. If imported ledger checks and local receipts coexist, use the receipt denominator and flag the other source separately. Missing samples cannot establish a zero rate. The snapshot is best effort. The `recovery` counters include checkpoints and rollbacks. Unknown values are never counted as successes. The log covers a rolling window and may omit calls lacking a project root or lost on I/O failure.

See [the synthetic sample](V53_FIELD_REPORT_EXAMPLE.md) for the output format. The sample represents a fixture, with no real user data.
