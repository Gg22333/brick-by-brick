# Brick-by-Brick Field Report (`5.3.0`)

> **Privacy Notice**: Allowlist-only aggregate metrics (zero source code, file paths, prompts, memory text, or credentials). Please review before sharing.

## 1. Environment & Summary
- **Schema / Version**: `b2b-field-report-1.0` · `v5.3.0`
- **Mode / Evidence**: `Mode A (Runtime)` · `runtime_ledger`
- **OS / Category**: `linux` · `coding`
- **Bricks / Unique Events**: `1` bricks · `2` ledger events
- **Verifications**: `1` total (`0` passed / `1` failed / `0` unknown)
- **Rollbacks** 0 · **Cached checks** 0 · **Verification source** receipts
- **Snapshot** Best effort across local files. Counts describe observed records only.
- **MCP Tool Usage**: `1` calls across `1` unique tools (`1` errors / `0` unknown)

### Rejected checks by gate (one run can trigger several gates)
- review_gate · 1

## 3. Top MCP Tools Used
- `b2b_verify`: `1` calls (`1` errors)

## 4. Optional User Notes (Fill Before Sharing)
- **What helped most?**: 
- **Any friction, false positives, or bypasses noticed?**: 

<details>
<summary>Structured JSON (b2b-field-report-1.0)</summary>

```json
{
  "report_schema_version": "b2b-field-report-1.0",
  "b2b_version": "5.3.0",
  "mode": "Mode A (Runtime)",
  "evidence_level": "runtime_ledger",
  "os_family": "linux",
  "task_category": "coding",
  "free_text_category_dropped": false,
  "ledger": {
    "attempts_total": 2,
    "unique_events": 2,
    "bricks_total": 1,
    "bricks_by_state": {
      "VERIFYING": 1
    }
  },
  "event_outcomes": {
    "detected": 0,
    "blocked": 0,
    "confirmed": 0,
    "resolved": 0,
    "false_positive": 0,
    "unreviewed": 0
  },
  "snapshot": "best_effort_non_transactional",
  "recovery": {
    "checkpoints": 0,
    "rollbacks": 0
  },
  "verification": {
    "source": "receipts",
    "ledger_runs": 0,
    "cache_hits": 0,
    "blocked_by_gate": {
      "review_gate": 1
    },
    "duration_buckets": {
      "<10ms": 1
    },
    "runs": 1,
    "unknown": 0,
    "passed": 0,
    "failed": 1
  },
  "guard_signals": {},
  "usage_cap_bytes": 2097152,
  "usage_cap_mode": "dynamic_adaptive",
  "mcp_usage": {
    "calls_total": 1,
    "errors_total": 1,
    "unknown_total": 0,
    "unique_tools_used": 1,
    "by_tool": {
      "b2b_verify": {
        "calls": 1,
        "errors": 1,
        "unknown": 0,
        "buckets": {
          "10-100ms": 1
        }
      }
    }
  },
  "missing_data_flags": [],
  "privacy_guarantee": "allowlist_only_no_paths_code_prompts_memory_or_secrets",
  "redaction_hits": 0
}
```
</details>
