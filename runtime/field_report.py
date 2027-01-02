#!/usr/bin/env python3
"""
brick-by-brick Field-Test Report Exporter & Ledger-Isolated MCP Usage Logger (R01).
Zero external dependencies (Python 3.10+ stdlib only).

Design invariants:
- Strictly read-only on .b2b/events.jsonl and never touches GlobalMemoryStore.
- Allowlist-first schema: never emits file paths, project names, source code, diffs,
  command args, prompts, memory text, secrets, device IDs, or exact timestamps.
- Defense-in-depth second pass through runtime/redaction.py (redact_obj / redact_text).
- MCP usage logging (.b2b/mcp_usage.jsonl) is isolated from the authoritative ledger,
  uses a bounded rolling window, and fails silently so telemetry never alters task outcomes.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import gate_state
from ledger_runtime import FileLock
from collections import Counter
from pathlib import Path
from typing import Any

from redaction import redact_obj, redact_text

REPORT_SCHEMA_VERSION = "b2b-field-report-1.0"
B2B_VERSION = "5.3.0"
USAGE_MIN_BYTES = 256 * 1024          # 256 KiB lower bound
USAGE_MAX_BYTES = 2 * 1024 * 1024     # 2 MiB default baseline
USAGE_DYNAMIC_CEILING = 8 * 1024 * 1024  # 8 MiB adaptive upper bound
USAGE_ENV_CEILING = 50 * 1024 * 1024     # 50 MiB hard ceiling for env override


ALLOWED_TASK_CATEGORIES = frozenset({
    "unspecified",
    "coding",
    "refactor",
    "bugfix",
    "docs",
    "data_pipeline",
    "ocr",
    "research",
    "release",
    "audit",
    "other",
})


def resolve_dynamic_usage_cap_bytes(project_root: str | Path | None = None) -> tuple[int, str]:
    """Resolve byte cap for .b2b/mcp_usage.jsonl with strict priority:
    1. B2B_USAGE_MAX_BYTES env override
    2. .b2b/config.json custom usage_max_bytes
    3. Dynamic disk/ledger adaptive heuristic
    """
    env_val = os.environ.get("B2B_USAGE_MAX_BYTES", "").strip()
    if env_val:
        try:
            parsed = int(env_val)
            if parsed > 0:
                return max(USAGE_MIN_BYTES, min(USAGE_ENV_CEILING, parsed)), "env_override"
        except ValueError:
            pass
    target = Path(project_root) if project_root else Path(".")
    try:
        cfg_path = target / ".b2b" / "config.json"
        if cfg_path.is_file():
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and str(cfg.get("usage_cap_mode", "")).strip().lower() == "custom":
                cfg_val = int(cfg.get("usage_max_bytes", 0))
                if cfg_val > 0:
                    return max(USAGE_MIN_BYTES, min(USAGE_ENV_CEILING, cfg_val)), "config_custom"
    except Exception:
        pass
    try:
        probe = target if target.exists() else Path(".")
        free_bytes = shutil.disk_usage(probe).free
        if free_bytes < 200 * 1024 * 1024:
            return 512 * 1024, "dynamic_low_disk"
        if free_bytes >= 2 * 1024 * 1024 * 1024:
            events_path = target / ".b2b" / "events.jsonl"
            events_size = events_path.stat().st_size if events_path.is_file() else 0
            adaptive = max(USAGE_MAX_BYTES, min(USAGE_DYNAMIC_CEILING, events_size * 2))
            return adaptive, "dynamic_adaptive"
    except Exception:
        pass
    return USAGE_MAX_BYTES, "dynamic_default"

# Fixed allowlist of event types tracked as guard/verification signals
GUARD_EVENT_TYPES = frozenset({
    "DRIFT_DETECTED",
    "ORIGIN_AMENDED",
    "VERIFY_PASSED",
    "VERIFY_FAILED",
    "ROLLBACK_APPLIED",
    "CHECKPOINT_SAVED",
    "ANTIBODY_BLOCKED",
    "SECURITY_BLOCKED",
    "GATE_PAUSED",
    "HUMAN_GATE_PAUSED",
    "TIME_TRAVEL_ROLLBACK",
    "GOAL_EXTENDED",
})


ALLOWED_TOOL_IDS = frozenset(('b2b_adopt', 'b2b_archive_export', 'b2b_archive_import', 'b2b_audit_env', 'b2b_budget_check', 'b2b_charter_enforce', 'b2b_charter_exec_plan', 'b2b_charter_issue', 'b2b_charter_project_plan', 'b2b_check_update', 'b2b_checkpoint', 'b2b_claim', 'b2b_delta_replan', 'b2b_emit_agents_md', 'b2b_emit_hosts', 'b2b_event', 'b2b_export_dashboard', 'b2b_export_report', 'b2b_extend_horizon', 'b2b_get_profile_config', 'b2b_goal_audit', 'b2b_handoff', 'b2b_init', 'b2b_io_commit', 'b2b_io_next', 'b2b_io_reduce', 'b2b_io_slice', 'b2b_lock_contract', 'b2b_mem_reanchor', 'b2b_mem_record_lesson', 'b2b_mem_retrieve', 'b2b_mem_thread', 'b2b_mem_write_fact', 'b2b_memory_audit', 'b2b_memory_gateway_read', 'b2b_memory_promote', 'b2b_memory_stage', 'b2b_memory_verify_candidate', 'b2b_merge_wave', 'b2b_partial_delivery', 'b2b_plan_next', 'b2b_project_state', 'b2b_recipe', 'b2b_recover', 'b2b_replan_split', 'b2b_replay', 'b2b_review_gate', 'b2b_review_record', 'b2b_route_brick', 'b2b_semantic_check', 'b2b_snapshot', 'b2b_status', 'b2b_transition', 'b2b_verify', 'b2b_verify_integrity'))
ALLOWED_BRICK_STATES = frozenset("PROJECT_CREATED PLANNING ORIGIN_FROZEN READY RUNNING VERIFYING COMMIT_ALLOWED COMMITTED NEXT_BRICK COMPLETED FAILED RECOVERY BLOCKED".split())


def _coarse_os() -> str:
    sys_name = platform.system().lower()
    if "windows" in sys_name:
        return "windows"
    if "darwin" in sys_name or "mac" in sys_name:
        return "macos"
    if "linux" in sys_name:
        return "linux"
    return "other"


def _duration_bucket(elapsed_ms: float) -> str:
    if elapsed_ms < 10.0:
        return "<10ms"
    if elapsed_ms < 100.0:
        return "10-100ms"
    if elapsed_ms < 1000.0:
        return "100ms-1s"
    return ">1s"


def record_mcp_usage(
    project_root: str | None,
    tool_name: str,
    ok: bool,
    elapsed_ms: float,
) -> None:
    """Append a single allowlisted MCP tool usage record to .b2b/mcp_usage.jsonl.

    Isolated from .b2b/events.jsonl; silently ignores all I/O errors and never prints
    to stdout/stderr so MCP stdio framing and task outcomes are never affected.
    """
    if not project_root or not isinstance(project_root, str):
        return
    try:
        b2b_dir = Path(project_root) / ".b2b"
        if not b2b_dir.is_dir():
            return
        usage_path = b2b_dir / "mcp_usage.jsonl"
        cap_bytes, _ = resolve_dynamic_usage_cap_bytes(project_root)
        if b2b_dir.is_symlink() or usage_path.is_symlink():
            return
        entry = {
            "tool": tool_name if tool_name in ALLOWED_TOOL_IDS else "unknown",
            "ok": ok if isinstance(ok, bool) else None,
            "ms_bucket": _duration_bucket(float(elapsed_ms)),
        }
        raw = (json.dumps(entry) + "\n").encode()
        with FileLock(b2b_dir / ".usage.lock", owner_id="usage", timeout_sec=0.25):
            if usage_path.exists() and usage_path.stat().st_size + len(raw) > cap_bytes:
                # Keep a bounded suffix of complete records. The new
                # record marks this log as a window, even after later appends.
                with usage_path.open("rb") as src:
                    src.seek(max(0, usage_path.stat().st_size - cap_bytes // 2))
                    tail = src.read(cap_bytes // 2).partition(b"\n")[2]
                entry["windowed"] = True
                gate_state.atomic_bytes(usage_path, tail + (json.dumps(entry) + "\n").encode())
            else:
                with usage_path.open("ab") as fh:
                    fh.write(raw)
    except Exception:
        return


def _read_jsonl_safe(path: Path) -> tuple[list[dict[str, Any]], bool, int]:
    """Read JSONL strictly read-only. Returns (records, exists, corrupt_lines)."""
    if path.is_symlink() or not path.is_file():
        return [], False, 0
    records = []
    corrupt = 0
    try:
        with path.open("rb") as fh:
            for raw in fh:
                if not raw.strip():
                    continue
                try:
                    obj = json.loads(raw.decode())
                    if not isinstance(obj, dict):
                        raise ValueError
                    records.append(obj)
                    if not raw.endswith(b"\n"):
                        corrupt += 1
                except (ValueError, RecursionError):
                    corrupt += 1
    except OSError:
        corrupt += 1
    return records, True, corrupt


def _stamp(paths):
    result = []
    for path in paths:
        try:
            info = path.lstat()
            result.append((info.st_ino, info.st_size, info.st_mtime_ns))
        except OSError:
            result.append(None)
    return result


def _receipts(directory, missing):
    counts = Counter()
    reasons = Counter()
    times = Counter()
    if directory.is_symlink():
        missing.append("evidence_unavailable")
        return counts, reasons, times
    for path in directory.glob("EV-*.json"):
        try:
            if path.is_symlink() or not path.is_file():
                raise ValueError
            record = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(record, dict) or record.get("evidence_id") != path.stem:
                raise ValueError
            decision = record.get("commit_allowed")
            verdict = record.get("verdict")
            if decision is True and verdict == "VERIFIED":
                counts["passed"] += 1
            elif decision is False and verdict == "REJECTED":
                counts["failed"] += 1
                checks = record.get("checks")
                if isinstance(checks, dict):
                    for label in ("integrity_guard", "review_gate", "charter_gate", "input_snapshot"):
                        gate = checks.get(label)
                        if isinstance(gate, dict) and (gate.get("ok") is False or gate.get("commit_allowed") is False):
                            reasons[label] += 1
            else:
                counts["unknown"] += 1
            if record.get("cache_hit") is True:
                counts["cached"] += 1
            elapsed = record.get("elapsed_sec")
            if type(elapsed) in (float, int) and 0 <= elapsed < 1e9:
                times[_duration_bucket(elapsed * 1000)] += 1
        except (OSError, ValueError, RecursionError):
            counts["unknown"] += 1
    if counts["unknown"]:
        missing.append("verification_receipts_incomplete")
    return counts, reasons, times


def build_field_report_data(
    project_root: str,
    task_category: str | None = None,
    extended: bool = False,
) -> dict[str, Any]:
    """Collect strictly allowlisted, redacted aggregate statistics from project_root."""
    root = Path(project_root)
    b2b_dir = root / ".b2b"
    if b2b_dir.is_symlink():
        raise ValueError("Report requires a local .b2b directory")
    missing_flags: list[str] = []
    monitored = [b2b_dir / n for n in ("events.jsonl", "mcp_usage.jsonl", "evidence", "config.json")]
    before = _stamp(monitored)

    events, events_exists, events_corrupt = _read_jsonl_safe(b2b_dir / "events.jsonl")
    if not events_exists:
        missing_flags.append("events_jsonl_missing")
    if events_corrupt > 0:
        missing_flags.append(f"events_jsonl_corrupt_lines:{events_corrupt}")

    usage_rows, usage_exists, usage_corrupt = _read_jsonl_safe(b2b_dir / "mcp_usage.jsonl")
    if not usage_exists:
        missing_flags.append("mcp_usage_jsonl_missing")
    if usage_corrupt > 0:
        missing_flags.append(f"mcp_usage_jsonl_corrupt_lines:{usage_corrupt}")

    if any(r.get("windowed") is True for r in usage_rows):
        missing_flags.append("mcp_usage_rotated")
    if events_exists and not events:
        missing_flags.append("empty_ledger")
    if any(type(e.get("seq")) is int and e["seq"] != n for n, e in enumerate(events, 1)):
        missing_flags.append("ledger_sequence_gap")
    # Aggregate bricks & transitions strictly by ID/state enums (no payloads/paths)
    brick_states: dict[str, str] = {}
    guard_counts: Counter[str] = Counter()
    verify_passed = 0
    verify_failed = 0
    verify_unknown = 0
    seen_event_ids: set[str] = set()
    attempts_total = 0
    unique_events = 0
    outcome_counts: dict[str, int] = {
        "detected": 0,
        "blocked": 0,
        "confirmed": 0,
        "resolved": 0,
        "false_positive": 0,
        "unreviewed": 0,
    }
    extended_events: list[dict[str, Any]] = []

    for idx, ev in enumerate(events):
        attempts_total += 1
        ev_id = str(ev.get("event_id") or ev.get("idempotency_key") or f"seq-{ev.get('seq', idx)}")
        if ev_id in seen_event_ids:
            continue
        seen_event_ids.add(ev_id)
        unique_events += 1

        ev_type = str(ev.get("event_type") or ev.get("type") or "").upper()
        brick_id = ev.get("brick_id") or ev.get("brick")
        to_state = ev.get("state_to", ev.get("to_state"))
        if brick_id in ("GLOBAL", "T00_BASELINE"):
            brick_id = None
        if brick_id and isinstance(brick_id, str):
            safe_bid = brick_id
            if to_state and isinstance(to_state, str):
                brick_states[safe_bid] = to_state.upper() if to_state.upper() in ALLOWED_BRICK_STATES else "UNKNOWN"
            elif safe_bid not in brick_states:
                brick_states[safe_bid] = "OBSERVED"

        if ev_type in GUARD_EVENT_TYPES:
            guard_counts[ev_type] += 1
            payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            if payload.get("false_positive") is True:
                outcome_state = "false_positive"
            elif payload.get("resolved") is True or ev_type in ("VERIFY_PASSED", "ROLLBACK_APPLIED", "TIME_TRAVEL_ROLLBACK", "ORIGIN_AMENDED"):
                outcome_state = "resolved"
            elif payload.get("confirmed") is True:
                outcome_state = "confirmed"
            elif ev_type in ("VERIFY_FAILED", "ANTIBODY_BLOCKED", "SECURITY_BLOCKED", "GATE_PAUSED", "HUMAN_GATE_PAUSED"):
                outcome_state = "blocked"
            elif ev_type == "DRIFT_DETECTED":
                outcome_state = "detected"
            else:
                outcome_state = "unreviewed"
            outcome_counts[outcome_state] += 1
            if extended:
                extended_events.append({
                    "report_event_id": f"RPT-{len(extended_events) + 1:03d}",
                    "relative_seq": idx,
                    "event_type": ev_type,
                    "outcome": outcome_state,
                    "false_positive": bool(payload.get("false_positive") is True),
                })
        if ev_type == "VERIFY_PASSED":
            verify_passed += 1
        elif ev_type == "VERIFY_FAILED":
            verify_failed += 1
        elif ev_type == "BRICK_VERIFIED":
            payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            if payload.get("passed") is False or payload.get("ok") is False:
                verify_failed += 1
            elif payload.get("passed") is True or payload.get("ok") is True:
                verify_passed += 1
            else:
                verify_unknown += 1

    state_dist = dict(sorted(Counter(brick_states.values()).items()))

    # Aggregate MCP tool usage strictly by tool name + outcome + duration bucket
    tool_stats: dict[str, dict[str, Any]] = {}
    mcp_calls_total = 0
    mcp_errors_total = 0
    mcp_unknown_total = 0
    for row in usage_rows:
        raw_tool = row.get("tool")
        tname = raw_tool if isinstance(raw_tool, str) and raw_tool in ALLOWED_TOOL_IDS else "unknown"
        ok_flag = row.get("ok")
        bucket = str(row.get("ms_bucket") or "unknown")
        if bucket not in ("<10ms", "10-100ms", "100ms-1s", ">1s"):
            bucket = "unknown"
        mcp_calls_total += 1
        if ok_flag is False:
            mcp_errors_total += 1
        if not isinstance(ok_flag, bool):
            mcp_unknown_total += 1
        slot = tool_stats.setdefault(tname, {"calls": 0, "errors": 0, "unknown": 0, "buckets": {}})
        if not isinstance(ok_flag, bool):
            slot["unknown"] += 1
        slot["calls"] += 1
        if ok_flag is False:
            slot["errors"] += 1
        slot["buckets"][bucket] = slot["buckets"].get(bucket, 0) + 1

    # Strict fixed-enum allowlist for task_category (never pass arbitrary free text)
    safe_category = "unspecified"
    free_text_category_dropped = False
    if task_category and isinstance(task_category, str):
        norm_cat = task_category.strip().lower().replace("-", "_").replace(" ", "_")
        if norm_cat in ALLOWED_TASK_CATEGORIES:
            safe_category = norm_cat
        else:
            free_text_category_dropped = True

    receipt, reasons, times = _receipts(b2b_dir / "evidence", missing_flags)
    ledger_runs = verify_passed + verify_failed + verify_unknown
    # Some importers mirror checks into the ledger. Without a common ID we
    # cannot add the two populations or infer a deduplicated total.
    source = "ledger" if ledger_runs else "unobserved"
    if receipt:
        if ledger_runs:
            missing_flags.append("mixed_verification_sources_not_summed")
        source = "receipts"
        verify_passed, verify_failed, verify_unknown = (receipt[k] for k in ("passed", "failed", "unknown"))
    elif not ledger_runs:
        missing_flags.append("verification_unobserved")
    cap, cap_mode = resolve_dynamic_usage_cap_bytes(root)
    if before != _stamp(monitored):
        missing_flags.append("sources_changed_during_read")
    evidence_level = "partial_or_missing" if missing_flags else "runtime_ledger"

    raw_report: dict[str, Any] = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "b2b_version": B2B_VERSION,
        "mode": "Mode A (Runtime)",
        "evidence_level": evidence_level,
        "os_family": _coarse_os(),
        "task_category": safe_category,
        "free_text_category_dropped": free_text_category_dropped,
        "ledger": {
            "attempts_total": attempts_total,
            "unique_events": unique_events,
            "bricks_total": len(brick_states),
            "bricks_by_state": state_dist,
        },
        "event_outcomes": outcome_counts,
        "snapshot": "best_effort_non_transactional",
        "recovery": {"checkpoints": guard_counts["CHECKPOINT_SAVED"],
                     "rollbacks": guard_counts["TIME_TRAVEL_ROLLBACK"] + guard_counts["ROLLBACK_APPLIED"]},
        "verification": {
            "source": source,
            "ledger_runs": ledger_runs,
            "cache_hits": receipt["cached"],
            "blocked_by_gate": dict(reasons),
            "duration_buckets": dict(times),
            "runs": verify_passed + verify_failed + verify_unknown,
            "unknown": verify_unknown,
            "passed": verify_passed,
            "failed": verify_failed,
        },
        "guard_signals": dict(sorted(guard_counts.items())),
        "usage_cap_bytes": cap,
        "usage_cap_mode": cap_mode,
        "mcp_usage": {
            "calls_total": mcp_calls_total,
            "errors_total": mcp_errors_total,
            "unknown_total": mcp_unknown_total,
            "unique_tools_used": len(tool_stats),
            "by_tool": dict(sorted(tool_stats.items(), key=lambda kv: (-kv[1]["calls"], kv[0]))),
        },
        "missing_data_flags": missing_flags,
        "privacy_guarantee": "allowlist_only_no_paths_code_prompts_memory_or_secrets",
    }

    if extended:
        raw_report["extended_events"] = extended_events

    # Defense-in-depth second pass through RedactionHook
    redacted_report, redactions = redact_obj(raw_report)
    redacted_report["redaction_hits"] = redactions
    return redacted_report


def render_field_report_markdown(report: dict[str, Any]) -> str:
    """Render concise, share-safe Markdown report for user preview & optional GitHub Issue submission."""
    led = report["ledger"]
    ver = report["verification"]
    mcp = report["mcp_usage"]
    guards = report["guard_signals"]
    missing = report["missing_data_flags"]

    lines = [
        f"# Brick-by-Brick Field Report (`{report['b2b_version']}`)",
        "",
        "> **Privacy Notice**: Allowlist-only aggregate metrics (zero source code, file paths, prompts, memory text, or credentials). Please review before sharing.",
        "",
        "## 1. Environment & Summary",
        f"- **Schema / Version**: `{report['report_schema_version']}` · `v{report['b2b_version']}`",
        f"- **Mode / Evidence**: `{report['mode']}` · `{report['evidence_level']}`",
        f"- **OS / Category**: `{report['os_family']}` · `{report['task_category']}`",
        f"- **Bricks / Unique Events**: `{led['bricks_total']}` bricks · `{led['unique_events']}` ledger events",
        f"- **Verifications**: `{ver['runs']}` total (`{ver['passed']}` passed / `{ver['failed']}` failed / `{ver['unknown']}` unknown)",
        f"- **Rollbacks** {report['recovery']['rollbacks']} · **Cached checks** {ver['cache_hits']} · **Verification source** {ver['source']}",
        "- **Snapshot** Best effort across local files. Counts describe observed records only.",
        f"- **MCP Tool Usage**: `{mcp['calls_total']}` calls across `{mcp['unique_tools_used']}` unique tools (`{mcp['errors_total']}` errors / `{mcp['unknown_total']}` unknown)",
    ]
    if missing:
        lines.append(f"- **Missing / Partial Data**: `{', '.join(missing)}`")

    if ver["blocked_by_gate"]:
        lines.extend(["", "### Rejected checks by gate (one run can trigger several gates)"])
        for name, count in sorted(ver["blocked_by_gate"].items()):
            lines.append(f"- {name} · {count}")

    if guards:
        lines.append("")
        lines.append("## 2. Guard & Integrity Signals")
        for k, v in guards.items():
            lines.append(f"- `{k}`: `{v}`")

    if mcp["by_tool"]:
        lines.append("")
        lines.append("## 3. Top MCP Tools Used")
        for tname, st in list(mcp["by_tool"].items())[:15]:
            lines.append(f"- `{tname}`: `{st['calls']}` calls (`{st['errors']}` errors)")

    lines.extend([
        "",
        "## 4. Optional User Notes (Fill Before Sharing)",
        "- **What helped most?**: ",
        "- **Any friction, false positives, or bypasses noticed?**: ",
        "",
        "<details>",
        "<summary>Structured JSON (b2b-field-report-1.0)</summary>",
        "",
        "```json",
        json.dumps(report, ensure_ascii=False, indent=2),
        "```",
        "</details>",
        "",
    ])
    md_text, _ = redact_text("\n".join(lines))
    return md_text


def export_field_report(
    project_root: str,
    output_path: str | None = None,
    task_category: str | None = None,
    extended: bool = False,
) -> dict[str, Any]:
    """Build and write B2B_FIELD_REPORT.md inside project_root without modifying ledger or memory."""
    root = Path(project_root).resolve()
    default = root / ".b2b" / "B2B_FIELD_REPORT.md"
    out = root / output_path if output_path else default
    if out.is_symlink() or out.resolve() != out or not out.is_relative_to(root):
        raise ValueError("Use a local report path inside project_root")
    if out.suffix.lower() != ".md" or (out.is_relative_to(root / ".b2b") and out != default):
        raise ValueError("Use the default report location or a dedicated Markdown file")
    if out.exists():
        if not out.is_file():
            raise ValueError("Invalid report target")
        with out.open("rb") as old:
            if not old.read(64).startswith(b"# Brick-by-Brick Field Report ("):
                raise ValueError("Existing file is not a generated report")
    out.parent.mkdir(parents=True, exist_ok=True)
    report = build_field_report_data(str(root), task_category=task_category, extended=extended)
    md = render_field_report_markdown(report)
    gate_state.atomic_bytes(out, md.encode())
    return {
        "ok": True,
        "output_path": str(out),
        "bytes": len(md.encode("utf-8")),
        "report_schema_version": report["report_schema_version"],
        "evidence_level": report["evidence_level"],
        "missing_data_flags": report["missing_data_flags"],
        "summary": {
            "bricks_total": report["ledger"]["bricks_total"],
            "unique_events": report["ledger"]["unique_events"],
            "mcp_calls_total": report["mcp_usage"]["calls_total"],
            "unique_tools_used": report["mcp_usage"]["unique_tools_used"],
        },
    }


def build_protocol_only_report_template(task_category: str | None = None) -> dict[str, Any]:
    """Return a structured Mode B (Skill-only / Protocol-Only) self-report template.

    Clearly marks evidence_level='protocol_self_report' so Mode B reports are never
    conflated with Mode A runtime ledger telemetry.
    """
    safe_cat = "unspecified"
    dropped = False
    if task_category and isinstance(task_category, str):
        norm = task_category.strip().lower().replace("-", "_").replace(" ", "_")
        if norm in ALLOWED_TASK_CATEGORIES:
            safe_cat = norm
        else:
            dropped = True
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "b2b_version": B2B_VERSION,
        "mode": "Mode B (Protocol-Only)",
        "evidence_level": "protocol_self_report",
        "os_family": "unknown",
        "task_category": safe_cat,
        "free_text_category_dropped": dropped,
        "allowed_task_categories": sorted(ALLOWED_TASK_CATEGORIES),
        "self_reported_metrics": {
            "bricks_planned": "unknown",
            "bricks_completed": "unknown",
            "compaction_recoveries": "unknown",
            "gate_pauses_respected": "unknown",
            "origin_drift_caught": "unknown",
        },
        "privacy_guarantee": "allowlist_only_no_paths_code_prompts_memory_or_secrets",
    }
