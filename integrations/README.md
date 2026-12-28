# Integrations (Zero-Dependency MCP Server & Agent Hooks)

This directory turns `brick-by-brick` Track B from a manual CLI sidecar into a native tool/hook layer for modern AI coding agents — still using **Python 3 standard library only** (zero `pip install`, zero background daemons).

## 1. Stdlib MCP Server (`integrations/mcp_server.py`)

`mcp_server.py` speaks JSON-RPC 2.0 over stdio (`initialize`, `tools/list`, `tools/call`, `ping`) and exposes **19 tools** directly backed by `runtime/`:

| MCP Tool | Backed By | Purpose |
|---|---|---|
| `b2b_status` | `LedgerRuntime` | Check `.b2b/events.jsonl` hash-chain integrity, projection consistency & latest brick |
| `b2b_event` | `LedgerRuntime.append_event` | Append audited event with optional `idempotency_key` |
| `b2b_transition` | `LedgerRuntime.transition` | Guarded state transition + risk-tiered `GATE_POLICY` (`interrupt_before`, `max_lines_changed`, `block_deletions`, `protected_prefixes`) |
| `b2b_verify` | `verify_brick` | Path-bounded verification + anti-tamper `protected_hashes` + `input_hash` cache |
| `b2b_checkpoint` | `save_brick_checkpoint` | Save named per-brick snapshot for Time-Travel rollback |
| `b2b_recover` | `recover_project` | Fail-Closed audit & atomic rollback (latest or `target_brick`) |
| `b2b_handoff` | `build_handoff_package` | Generate budget-capped downstream context handoff JSON |
| `b2b_plan_next` | `scheduler.plan_next` | DAG critical-path + unblock scheduler (`single` or `wave`), circuit-breaker auto-fallback & incremental `SKIPPED_CACHED` pruning |
| `b2b_claim` | `scheduler.claim_brick` | Advisory TTL lease claim on `owned_paths` |
| `b2b_merge_wave` | `scheduler.merge_wave` | Wave-level integration merge gate (`ckpt_<wave_id>.zip` on PASS, optional Time-Travel rollback on FAIL) |
| `b2b_project_state` | `scheduler.project_state_markdown` | Mechanical `B2B_STATE.projected.md` projection |
| `b2b_io_slice` | `io_chunker.slice_input` | Slice large input into resumable `io_manifest.json` chunks |
| `b2b_io_next` | `io_chunker.next_chunk` | Fetch next PENDING chunk pointer via resumable cursor |
| `b2b_io_commit` | `io_chunker.commit_chunk_output` | Persist verified chunk output & advance cursor watermark |
| `b2b_io_reduce` | `io_chunker.reduce_outputs` | Fail-Closed Map-Reduce assembly into final artifact |
| `b2b_budget_check` | `io_chunker.check_budget_admission` | In-flight byte/retry budget & backpressure admission gate |

### Client Config Snippet (Claude Desktop / Claude Code / Cursor / Codex)

```json
{
  "mcpServers": {
    "brick-by-brick": {
      "command": "python3",
      "args": ["/absolute/path/to/brick-by-brick/integrations/mcp_server.py"]
    }
  }
}
```

## 2. Fail-Closed Agent Hook Guard (`integrations/hooks/b2b_hook_guard.py`)

Wire `b2b_hook_guard.py` into `PreToolUse` / `Stop` hooks to automatically block unsafe file writes:
- **No `.b2b/` directory**: Exits `0` (`allow`) immediately — zero overhead on regular repos.
- **Corrupted hash chain or live foreign lock**: Exits `2` (`block`) with a Fail-Closed JSON message.
- **Real-Time `owned_paths` & TTL Lease Enforcement**: Inspects active unexpired `BRICK_CLAIMED` leases in `.b2b/events.jsonl` against `--target-file` or stdin hook JSON (`tool_input.file_path` / `path`), immediately blocking out-of-scope edits (`OWNED_PATH_VIOLATION`) or foreign lease collisions (`LEASE_CONFLICT`) with exit code `2`.

See:
- `integrations/hooks/claude_code_settings.example.json`
- `integrations/hooks/cursor_rules.example.mdc`
