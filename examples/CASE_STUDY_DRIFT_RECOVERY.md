# Case Study: Unprotected Multi-Turn AI Edits vs. `brick-by-brick` (v2.4.0)

> **Reproduce locally in 1 second (zero dependencies, zero repo clutter):**
> ```bash
> python3 examples/demo_crash_vs_b2b.py
> ```

## The Scenario

You ask an AI coding agent to build an **offline-only HTML application** across multiple turns with one non-negotiable invariant:

```text
FORBID_REGEX: fetch\(|https://cdn\.
```

By Turn 4 (after chat compaction or a long refactor), the model forgets the offline rule, injects an external `<script src="https://cdn.example.com/lib.js">` tag, and truncates the HTML mid-write.

---

## Side-by-Side Comparison

| Dimension | Without `brick-by-brick` | With `brick-by-brick` (`v2.4.0`) |
|---|---|---|
| **Original rule enforcement** | Lives only in chat history; lost after compaction | Frozen in `.b2b/B2B_ORIGIN.md` (`ORIGIN_SHA256=212801375df4`) |
| **Forbidden CDN injection (`T02`)** | Written silently to disk; undetected | Blocked by `verify_gate.py` (`REJECTED (forbid_regex matched)`) |
| **Recovery from dirty write** | No snapshot; broken file overwrites working `v1` | Atomic Time-Travel rollback (`TIME_TRAVEL_RECOVERY`) restores `ckpt_T01.zip` |
| **Re-running verification on unchanged `T02`** | Re-executes full checks every time | Content-addressed `input_hash` cache hit (`cache_hit=True`) |
| **Downstream context (`T03`)** | Dumps whole chat/repo into prompt | Scoped, budget-capped `handoff_T03.json` |
| **Risky next brick (`T03`)** | Executes immediately without asking | Paused automatically by `GATE_POLICY` (`paused=True`) |
| **Auditability** | None | Tamper-evident hash chain (`chain_ok=True`, 9 events) |

---

## Verified Execution Output (`python3 examples/demo_crash_vs_b2b.py`)

```text
=== CASE STUDY: WITHOUT BRICK-BY-BRICK ===
  CDN leak undetected : True
  Rollback available  : False
  Corrupted file left : <html><body><script src="https://cdn.example.com/lib.js"></script><h1>Broken

=== CASE STUDY: WITH BRICK-BY-BRICK v2.4.0 ===
  ORIGIN_SHA256       : 212801375df4
  T01 checkpoint      : ckpt_T01.zip
  T02 drift blocked   : True (REJECTED (forbid_regex matched))
  Time-Travel rollback: TIME_TRAVEL_RECOVERY -> <!doctype html><html><body><h1>Offline App v1</h1></body></html>
  T02 rerun cache hit : True
  Scoped handoff      : handoff_T03.json
  T03 GATE_POLICY     : paused=True
  Ledger integrity    : chain_ok=True (events=9)
```

## How to Wire This Automatically into Your Agent

Instead of calling `runtime/b2b_runtime.py` manually, connect the zero-dependency thin wrappers in [`integrations/`](../integrations/README.md):
- **MCP Server**: `python3 integrations/mcp_server.py` (Claude Desktop / Claude Code / Cursor / Codex)
- **Fail-Closed Hook Guard**: `python3 integrations/hooks/b2b_hook_guard.py --mode pre-tool` (blocks edits automatically if `.b2b/events.jsonl` is corrupted or a foreign `.b2b.lock` is active)
