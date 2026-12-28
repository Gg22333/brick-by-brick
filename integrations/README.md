# Integrations (Zero-Dependency MCP Server & Agent Hooks)

This directory turns `brick-by-brick` Track B from a manual CLI sidecar into a native tool and hook layer for AI coding agents, still using **Python 3 standard library only** (no `pip install`, no background daemon).

## 1. Stdlib MCP Server (`integrations/mcp_server.py`)

`mcp_server.py` speaks JSON-RPC 2.0 over stdio (`initialize`, `tools/list`, `tools/call`, `ping`) and exposes exactly **7 tools** backed by `runtime/`:

| MCP Tool | Backed By | Purpose |
| --- | --- | --- |
| `b2b_status` | `LedgerRuntime` | Check `.b2b/events.jsonl` hash-chain integrity, projection consistency, event count, and latest event |
| `b2b_event` | `LedgerRuntime.append_event` | Append an audited event with optional `idempotency_key` |
| `b2b_transition` | `LedgerRuntime.transition` | Guarded state transition with optional `GATE_POLICY` (`interrupt_before` / `approved`) |
| `b2b_verify` | `verify_brick` | Path-bounded verification with `input_hash` content-addressed caching |
| `b2b_checkpoint` | `save_brick_checkpoint` | Save a per-brick snapshot for Time-Travel rollback |
| `b2b_recover` | `recover_project` | Fail-Closed audit and atomic rollback (latest or `target_brick`) |
| `b2b_handoff` | `build_handoff_package` | Generate a budget-capped downstream handoff JSON |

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

