#!/usr/bin/env python3
"""60-Second End-to-End Quickstart Showcase for brick-by-brick v3.0.0.

Zero external dependencies, zero LLM calls, runs in < 2 seconds on POSIX/Windows.
Demonstrates the full v3.0.0 loop:
  1. Apply a scenario recipe (`fullstack_webapp_release`)
  2. Generate multi-host adapter configs (`AGENTS.md`, `CLAUDE.md`, Cursor, Gemini CLI)
  3. Plan next brick with `routing_hint` + create optimistic snapshot -> simulate drift -> rollback
  4. Record Mode C bi-temporal memory fact & render near-end re-anchor
  5. Run offline deterministic replay & verify 100% live-projection parity
  6. Export portable Open Archive (`.b2b-archive.zip`) with redaction -> import into Host B
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
if RUNTIME_DIR not in sys.path:
    sys.path.insert(0, RUNTIME_DIR)

from host_adapters import generate_host_adapters
from ledger_runtime import LedgerRuntime
from memory_engine import StdlibMemoryBackend
from open_archive import export_open_archive, import_open_archive, inspect_open_archive
from recipes import apply_recipe
from replay_engine import compare_replay_with_state, export_replay_report, replay_ledger
from scheduler import plan_next
from snapshot_backend import evaluate_optimistic_policy, get_snapshot_backend


def run_quickstart() -> dict:
    with tempfile.TemporaryDirectory(prefix="b2b_v300_qs_") as tmp:
        host_a = os.path.join(tmp, "host_a_claude_code")
        host_b = os.path.join(tmp, "host_b_gemini_cli")
        os.makedirs(host_a, exist_ok=True)
        os.makedirs(host_b, exist_ok=True)

        # 1. Apply scenario recipe
        rec = apply_recipe(host_a, "fullstack_webapp_release", project_name="QuickstartApp")

        # 2. Emit multi-host adapter configs
        hosts_res = generate_host_adapters(
            host_a,
            hosts=("agents_md", "claude_code", "cursor", "gemini_cli"),
            project_name="QuickstartApp",
            profile="pro",
        )

        # 3. Plan next brick + optimistic snapshot + simulated drift & rollback
        plan_res = plan_next(host_a, mode="single")
        policy = evaluate_optimistic_policy("local_edit", changed_lines=10, irreversible=False)
        snap_backend = get_snapshot_backend(host_a, prefer_heavy=False)

        index_path = os.path.join(host_a, "release", "index.html")
        os.makedirs(os.path.dirname(index_path), exist_ok=True)
        with open(index_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("<!doctype html><html><body><h1>QuickstartApp v1</h1></body></html>\n")

        snap = snap_backend.create_snapshot("T01_clean", ["release/index.html"])
        # Simulate corrupted write
        with open(index_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("CORRUPTED_DRIFT_OUTPUT\n")
        snap_backend.restore_snapshot(snap["snapshot_id"])
        with open(index_path, "r", encoding="utf-8") as f:
            restored_html = f.read().strip()

        rt = LedgerRuntime(host_a, auto_reconcile=True)
        rt.append_event("BRICK_STARTED", brick_id="T01", state_from="READY", state_to="RUNNING")
        rt.transition("T01", "RUNNING", "VERIFYING")
        rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED")
        rt.append_event(
            "BRICK_COMMITTED",
            brick_id="T01",
            state_from="COMMIT_ALLOWED",
            state_to="COMMITTED",
            payload={"artifact": "release/index.html"},
        )

        # 4. Mode C bi-temporal memory + near-end re-anchor
        mem = StdlibMemoryBackend(host_a)
        mem.write_fact(
            subject="QuickstartApp",
            predicate="deploy_target",
            value="offline-static-bundle",
            tier="CONFIRMED",
            source_turn=1,
            tags=["deploy", "architecture"],
        )
        anchor_res = mem.render_near_end_anchor(
            ["Check QuickstartApp deploy_target before shipping"],
            turn_num=8,
            reanchor_interval=8,
        )
        anchor_text = anchor_res.get("anchor_markdown", "")

        # 5. Offline deterministic replay + parity check
        rep = replay_ledger(host_a)
        parity = compare_replay_with_state(host_a)
        rep_report = export_replay_report(host_a)

        # 6. Export portable Open Archive -> import on Host B
        archive_zip = os.path.join(tmp, "handoff.b2b-archive.zip")
        exp = export_open_archive(
            host_a,
            archive_zip,
            source_host="claude_code",
            redact=True,
            include_release=True,
        )
        inspected = inspect_open_archive(archive_zip)
        imp = import_open_archive(archive_zip, host_b, target_host="gemini_cli")

        selected = plan_res.get("selected") or []
        routing_tier = (selected[0].get("routing_hint") or {}).get("tier") if selected else None

        summary = {
            "recipe_applied": rec["recipe"],
            "host_adapters_emitted": len(hosts_res["files"]),
            "routing_hint": routing_tier,
            "optimistic_auto_proceed": bool(policy.get("allow_optimistic")),
            "snapshot_rollback_ok": "QuickstartApp v1" in restored_html,
            "mode_c_anchor_present": "QuickstartApp" in anchor_text or bool(anchor_res.get("triggered")),
            "replay_chain_ok": rep["chain_ok"],
            "replay_live_parity": parity["matches"],
            "replay_report_written": os.path.isfile(rep_report["report_path"]),
            "archive_schema": inspected["schema_version"],
            "archive_files": exp["file_count"],
            "host_b_chain_ok": imp["ledger_chain_ok"],
            "host_b_origin_matches": imp["origin_sha256"] == rec["origin_sha256"],
            "all_passed": False,
        }
        summary["all_passed"] = all(
            [
                summary["recipe_applied"] == "fullstack_webapp_release",
                summary["host_adapters_emitted"] >= 4,
                summary["routing_hint"] in ("fast", "standard", "reasoning"),
                summary["optimistic_auto_proceed"] is True,
                summary["snapshot_rollback_ok"] is True,
                summary["mode_c_anchor_present"] is True,
                summary["replay_chain_ok"] is True,
                summary["replay_live_parity"] is True,
                summary["replay_report_written"] is True,
                summary["archive_schema"] == "b2b-open-archive-3.0",
                summary["host_b_chain_ok"] is True,
                summary["host_b_origin_matches"] is True,
            ]
        )
        return summary


if __name__ == "__main__":
    print("=== BRICK-BY-BRICK v3.0.0 60-SECOND QUICKSTART ===")
    res = run_quickstart()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not res["all_passed"]:
        sys.exit(1)
