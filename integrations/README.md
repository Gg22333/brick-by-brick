# Integrations (Zero-Dependency MCP Server & Agent Hooks)

This directory turns `brick-by-brick` v2.4.0 Track B from a manual CLI sidecar into a native tool and hook layer for AI coding agents, still using **Python 3 standard library only** (no `pip install`, no background daemon).

## 1. Stdlib MCP Server (`integrations/mcp_server.py`)

`mcp_server.py` speaks JSON-RPC 2.0 over stdio (`initialize`, `tools/list`, `tools/call`, `ping`) and exposes exactly **15 tools** backed by `runtime/`.

### Core (7)

| MCP Tool | Backed By | Purpose |
| --- | --- | --- |
| `b2b_status` | `LedgerRuntime` | Check `.b2b/events.jsonl` hash-chain integrity, projection consistency, event count, and latest event |
| `b2b_event` | `LedgerRuntime.append_event` | Append an audited event with optional `idempotency_key` |
| `b2b_transition` | `LedgerRuntime.transition` | Guarded state transition with optional `GATE_POLICY` (`interrupt_before` / `approved`) |
| `b2b_verify` | `verify_brick` | Path-bounded verification, `protected_hashes`, `owned_paths`, and `input_hash` cache |
| `b2b_checkpoint` | `save_brick_checkpoint` | Save a per-brick snapshot for Time-Travel rollback |
| `b2b_recover` | `recover_project` | Fail-Closed audit and atomic rollback (latest or `target_brick`) |
| `b2b_handoff` | `build_handoff_package` | Generate a budget-capped downstream handoff JSON |

### Scheduler (3)

| MCP Tool | Backed By | Purpose |
| --- | --- | --- |
| `b2b_plan_next` | `scheduler.plan_next` | DAG Critical Path + Unblock scoring, `CASCADE_BLOCKED`, `fallback_of`, optional `mode="wave"` |
| `b2b_claim` | `scheduler.claim_brick` | Advisory TTL file lease (`BRICK_CLAIMED`) for a brick |
| `b2b_project_state` | `scheduler.project_state_markdown` | Mechanical `.b2b/B2B_STATE.projected.md` projection |

### Large-I/O (5)

| MCP Tool | Backed By | Purpose |
| --- | --- | --- |
| `b2b_io_slice` | `io_chunker.slice_input` | Slice large input into resumable `io_manifest.json` chunks |
| `b2b_io_next` | `io_chunker.next_chunk` | Fetch the next PENDING chunk pointer through the resumable cursor |
| `b2b_io_commit` | `io_chunker.commit_chunk_output` | Persist verified chunk output and advance the cursor watermark |
| `b2b_io_reduce` | `io_chunker.reduce_outputs` | Fail-Closed Map-Reduce assembly of the final artifact |
| `b2b_budget_check` | `io_chunker.check_budget_admission` | In-flight byte/retry budget and backpressure admission gate |

### Client Config (Claude Desktop / Claude Code / Cursor-compatible stdio JSON)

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

Use `python` on Windows if `python3` is not on `PATH`. Codex and other stdio MCP hosts register the same command and argument list in their own MCP config. For Codex (`config.toml`):

```toml
[mcp_servers.brick-by-brick]
command = "python3"
args = ["/absolute/path/to/brick-by-brick/integrations/mcp_server.py"]
```

## 2. Fail-Closed Agent Hook Guard (`integrations/hooks/b2b_hook_guard.py`)

Wire `b2b_hook_guard.py` into `PreToolUse` / `Stop` hooks to block writes when the runtime cannot prove a clean state:

- **No `.b2b/` directory**: exits `0` (`allow`) immediately, with zero runtime overhead.
- **Corrupted `.b2b/events.jsonl` hash chain**: exits `2` (`block`) with a Fail-Closed JSON message in both `pre-tool` and `stop` modes.
- **`pre-tool` lock checks**: a live foreign lock exits `2` (`ACTIVE_LOCK`); an unreadable lock file exits `2` (`DIRTY_LOCK`).
- **`stop` mode**: checks the hash chain only.

Run it directly:

```bash
python3 integrations/hooks/b2b_hook_guard.py --mode pre-tool --project-root .
python3 integrations/hooks/b2b_hook_guard.py --mode stop --project-root .
```

See the copy-ready templates:

- [`integrations/hooks/claude_code_settings.example.json`](hooks/claude_code_settings.example.json)
- [`integrations/hooks/cursor_rules.example.mdc`](hooks/cursor_rules.example.mdc)

