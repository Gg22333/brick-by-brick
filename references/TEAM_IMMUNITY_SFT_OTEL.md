# Team Collaboration, Adaptive Immunity, SFT Flywheel & OTel Observability (`v4.0.0`)

All `v4.0.0` modules remain **100% pure Python 3 standard library** (`dependencies = []`).

## 1. `.b2b/events.jsonl` Git Merge Driver (`runtime/git_merge_driver.py`)
- Preserves `.b2b/events.jsonl` as the single authoritative source of truth (SQLite `runtime.db` is strictly a rebuildable read-only cache).
- Three-way merge (`%O %A %B`): deduplicates `idempotency_key` (or canonical fingerprint), sorts events causally by `(ts, branch_rank, seq)`, re-numbers `seq`, and re-seals the SHA-256 hash chain so `LedgerRuntime.verify_chain()` passes immediately.

## 2. Adaptive Immune Antibody Library (`runtime/antibodies.py`)
- Persists compiled regex & Python AST-call rules in `.b2b/antibodies.json` (`schema_version: "4.0"`).
- Screens text and Python AST in $O(1)$ / sub-millisecond zero-Token time (`BLOCKED_BY_ANTIBODY`), with automatic TTL time-decay pruning.

## 3. MinHash Deduplication, Sleep Consolidation & `export-sft` (`runtime/sleep_consolidate.py`, `runtime/sft_exporter.py`)
- Pure-stdlib 64-hash N-gram MinHash deduplication filters near-duplicate OCR/doc chunks and consolidates redundant `lessons.md` bullets.
- `b2b export-sft`: extracts only mechanically verified (`COMMITTED` / `VERIFY_PASSED`) trajectories, applies `RedactionEngine` for zero secret leakage, deduplicates via MinHash, and outputs clean JSONL.
- `format_toon()`: ultra-compact Token-Optimized Output Notation (`--format toon`).

## 4. OpenTelemetry GenAI/MCP Spans & Pure-Stdlib SSE `b2b watch` (`runtime/watch_otel.py`)
- Exports OTel GenAI & MCP semantic-convention JSONL spans (`gen_ai.operation.name`, `gen_ai.usage.input_tokens`, `mcp.tool.name`, `mcp.server.operation.duration`, W3C `_meta.traceparent`) compatible with Langfuse v3 / Dash0 / Grafana.
- `b2b watch`: local read-only `127.0.0.1` `ThreadingHTTPServer` serving `/health`, `/snapshot`, and `/events` (`text/event-stream` SSE).
