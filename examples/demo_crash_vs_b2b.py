#!/usr/bin/env python3
"""Runnable side-by-side case study: Unprotected AI edits vs. brick-by-brick v2.2.0.

Executes inside an isolated TemporaryDirectory and leaves zero files behind.
Demonstrates:
  A) Without brick-by-brick: silent drift (CDN leak) + broken overwrite + no rollback.
  B) With brick-by-brick: frozen ORIGIN_SHA256, T01 checkpoint, T02 drift caught by
     verify_gate, atomic Time-Travel rollback to T01, fixed T02 cached via input_hash,
     scoped handoff_T03.json, and GATE_POLICY human approval pause before T03.
"""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from context_gateway import build_handoff_package  # noqa: E402
from ledger_runtime import LedgerRuntime  # noqa: E402
from recovery_engine import recover_project, save_brick_checkpoint  # noqa: E402
from verify_gate import verify_brick  # noqa: E402

FORBID_CDN = r"fetch\(|https://cdn\."


def run_demo() -> dict:
    with tempfile.TemporaryDirectory(prefix="b2b_case_study_") as tmp:
        # ------------------------------------------------------------------
        # Scenario A: Unprotected multi-turn edit (no ledger, no gate, no ckpt)
        # ------------------------------------------------------------------
        raw_dir = os.path.join(tmp, "without_b2b")
        os.makedirs(raw_dir, exist_ok=True)
        raw_html = os.path.join(raw_dir, "index.html")
        with open(raw_html, "w", encoding="utf-8") as f:
            f.write("<html><body><h1>Offline App v1</h1></body></html>\n")

        # Turn 4 after compaction: model forgets "offline-only" rule and injects CDN + truncated tag
        with open(raw_html, "w", encoding="utf-8") as f:
            f.write('<html><body><script src="https://cdn.example.com/lib.js"></script><h1>Broken\n')
        with open(raw_html, "r", encoding="utf-8") as f:
            raw_after = f.read()

        # ------------------------------------------------------------------
        # Scenario B: Protected by brick-by-brick Track B runtime
        # ------------------------------------------------------------------
        proj = os.path.join(tmp, "with_b2b")
        rel = os.path.join(proj, "release")
        os.makedirs(rel, exist_ok=True)

        origin_text = (
            "# B2B_ORIGIN\n"
            "IMMUTABLE_ANCHORS:\n"
            "- Offline-only HTML app\n"
            f"- FORBID_REGEX: {FORBID_CDN}\n"
        )
        os.makedirs(os.path.join(proj, ".b2b"), exist_ok=True)
        origin_path = os.path.join(proj, ".b2b", "B2B_ORIGIN.md")
        # Keep origin bytes identical across platforms; Windows text mode
        # would otherwise translate LF to CRLF and break origin_sha256.
        with open(origin_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(origin_text)
        origin_sha = hashlib.sha256(origin_text.encode("utf-8")).hexdigest()[:12]

        rt = LedgerRuntime(proj)

        # Brick T01: clean initial build -> verify -> checkpoint
        rt.transition("T01", "READY", "RUNNING", idempotency_key="T01:start")
        idx_path = os.path.join(rel, "index.html")
        with open(idx_path, "w", encoding="utf-8") as f:
            f.write("<!doctype html><html><body><h1>Offline App v1</h1></body></html>\n")

        v_t01 = verify_brick(
            proj, "T01", ["release/index.html"], forbid_regex=FORBID_CDN, origin_sha256=origin_sha
        )
        assert v_t01["commit_allowed"] is True
        cp_t01 = save_brick_checkpoint(proj, "T01")
        rt.transition("T01", "RUNNING", "VERIFYING", idempotency_key="T01:verifying")
        rt.transition("T01", "VERIFYING", "COMMIT_ALLOWED", idempotency_key="T01:allow")
        rt.transition("T01", "COMMIT_ALLOWED", "COMMITTED", idempotency_key="T01:committed")

        # Brick T02 (drifted attempt): injects forbidden CDN link
        rt.transition("T02", "READY", "RUNNING", idempotency_key="T02:start")
        with open(idx_path, "w", encoding="utf-8") as f:
            f.write('<!doctype html><html><body><script src="https://cdn.example.com/lib.js"></script></body></html>\n')

        v_t02_bad = verify_brick(
            proj, "T02", ["release/index.html"], forbid_regex=FORBID_CDN, origin_sha256=origin_sha
        )
        assert v_t02_bad["commit_allowed"] is False

        # Atomic Time-Travel rollback to T01
        rec_rb = recover_project(
            proj,
            expected_origin_sha256=origin_sha,
            apply_rollback=True,
            target_brick="T01",
        )
        assert rec_rb["mode"] == "TIME_TRAVEL_RECOVERY" and rec_rb["rolled_back"] is True, rec_rb
        with open(idx_path, "r", encoding="utf-8") as f:
            restored_html = f.read().strip()

        # Brick T02 (clean retry): offline script + verify + second call hits input_hash cache
        with open(idx_path, "w", encoding="utf-8") as f:
            f.write("<!doctype html><html><body><h1>Offline App v2</h1><script>console.log('local');</script></body></html>\n")
        v_t02_ok = verify_brick(
            proj, "T02", ["release/index.html"], forbid_regex=FORBID_CDN, origin_sha256=origin_sha
        )
        v_t02_cached = verify_brick(
            proj, "T02", ["release/index.html"], forbid_regex=FORBID_CDN, origin_sha256=origin_sha
        )
        assert v_t02_ok["commit_allowed"] is True and v_t02_ok["cache_hit"] is False
        assert v_t02_cached["commit_allowed"] is True and v_t02_cached["cache_hit"] is True
        cp_t02 = save_brick_checkpoint(proj, "T02")

        # Scoped downstream handoff for T03 + GATE_POLICY pause before risky T03
        handoff = build_handoff_package(proj, "T03", dep_bricks=["T01", "T02"], max_chars=2000)
        gate_pause = rt.transition(
            "T03",
            "READY",
            "RUNNING",
            gate_policy={"interrupt_before": ["T03"]},
            approved=False,
        )
        assert gate_pause["gate_paused"] is True

        chain_ok, _verified_count, _chain_status = rt.verify_chain()
        assert chain_ok is True

        return {
            "without_b2b": {
                "cdn_leaked": "https://cdn." in raw_after,
                "rollback_available": False,
                "final_snippet": raw_after.strip(),
            },
            "with_b2b": {
                "origin_sha256": origin_sha,
                "t01_checkpoint": os.path.basename(cp_t01["checkpoint_path"]),
                "t02_drift_blocked": not v_t02_bad["commit_allowed"],
                "t02_drift_reason": f"{v_t02_bad['verdict']} (forbid_regex matched)",
                "rollback_status": rec_rb["mode"],
                "restored_html": restored_html,
                "t02_fixed_cache_hit_on_rerun": v_t02_cached["cache_hit"],
                "t02_checkpoint": os.path.basename(cp_t02["checkpoint_path"]),
                "handoff_file": os.path.basename(handoff["handoff_path"]),
                "t03_gate_paused": gate_pause["gate_paused"],
                "ledger_chain_ok": chain_ok,
                "total_events": _verified_count,
            },
        }


if __name__ == "__main__":
    summary = run_demo()
    print("=== CASE STUDY: WITHOUT BRICK-BY-BRICK ===")
    print(f"  CDN leak undetected : {summary['without_b2b']['cdn_leaked']}")
    print(f"  Rollback available  : {summary['without_b2b']['rollback_available']}")
    print(f"  Corrupted file left : {summary['without_b2b']['final_snippet']}")
    print("\n=== CASE STUDY: WITH BRICK-BY-BRICK v2.2.0 ===")
    b = summary["with_b2b"]
    print(f"  ORIGIN_SHA256       : {b['origin_sha256']}")
    print(f"  T01 checkpoint      : {b['t01_checkpoint']}")
    print(f"  T02 drift blocked   : {b['t02_drift_blocked']} ({b['t02_drift_reason']})")
    print(f"  Time-Travel rollback: {b['rollback_status']} -> {b['restored_html']}")
    print(f"  T02 rerun cache hit : {b['t02_fixed_cache_hit_on_rerun']}")
    print(f"  Scoped handoff      : {b['handoff_file']}")
    print(f"  T03 GATE_POLICY     : paused={b['t03_gate_paused']}")
    print(f"  Ledger integrity    : chain_ok={b['ledger_chain_ok']} (events={b['total_events']})")
