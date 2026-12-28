#!/usr/bin/env python3
"""Verified SFT / Eval Trajectory Exporter (`b2b export-sft`) & TOON Formatter (v4.0.0).

Experience Flywheel:
- Extracts ONLY mechanically verified successful brick trajectories (`COMMITTED` / `VERIFY_PASSED`)
  from `.b2b/events.jsonl`, stripping unverified/failed segments.
- Passes every record through `RedactionEngine` (`runtime/redaction.py`) so exported JSONL
  contains zero secrets or credentials.
- Applies pure-stdlib MinHash near-duplicate deduplication (`runtime/sleep_consolidate.py`).
- Provides `format_toon()` ultra-compact Token-Optimized Output Notation for CLI/MCP.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

_RUNTIME_DIR = os.path.dirname(os.path.abspath(__file__))
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from redaction import redact_obj  # noqa: E402
from sleep_consolidate import minhash_jaccard, minhash_signature  # noqa: E402


VERIFIED_EVENT_TYPES = {"VERIFY_PASSED", "BRICK_COMMITTED", "WAVE_MERGED"}
VERIFIED_STATES = {"COMMITTED", "COMPLETED"}


def format_toon(data: Any) -> str:
    """TOON (Token-Optimized Output Notation) ultra-compact key=val serializer for LLM context."""
    if isinstance(data, dict):
        parts: list[str] = []
        for k, v in data.items():
            if isinstance(v, (dict, list)):
                parts.append(f"{k}:{format_toon(v)}")
            else:
                parts.append(f"{k}={v}")
        return "|".join(parts)
    if isinstance(data, list):
        return "[" + ",".join(format_toon(x) for x in data) + "]"
    return str(data)


def export_sft_jsonl(
    project_root: str,
    output_path: str,
    *,
    dedup_threshold: float = 0.80,
) -> dict[str, Any]:
    """Export verified, redacted, MinHash-deduplicated SFT/eval JSONL trajectories."""
    root = os.path.abspath(project_root)
    events_path = os.path.join(root, ".b2b", "events.jsonl")
    out_abs = os.path.abspath(output_path)

    if not os.path.isfile(events_path):
        os.makedirs(os.path.dirname(out_abs), exist_ok=True)
        with open(out_abs, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("")
        return {
            "schema_version": "4.0",
            "exported_count": 0,
            "skipped_unverified": 0,
            "deduplicated_count": 0,
            "redactions_applied": 0,
            "output_path": out_abs,
        }

    raw_events: list[dict[str, Any]] = []
    with open(events_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                raw_events.append(json.loads(line))

    exported: list[dict[str, Any]] = []
    kept_sigs: list[tuple[int, ...]] = []
    skipped_unverified = 0
    dedup_dropped = 0
    total_redactions = 0

    for ev in raw_events:
        ev_type = str(ev.get("event_type", ""))
        state_to = str(ev.get("state_to", ""))
        is_verified = (ev_type in VERIFIED_EVENT_TYPES) or (state_to in VERIFIED_STATES)
        if not is_verified:
            skipped_unverified += 1
            continue

        sample = {
            "schema_version": "4.0",
            "verified": True,
            "brick_id": ev.get("brick_id") or "GLOBAL",
            "event_type": ev_type,
            "state_to": state_to,
            "messages": [
                {
                    "role": "user",
                    "content": f"Execute and verify brick {ev.get('brick_id') or 'GLOBAL'} ({ev_type})",
                },
                {
                    "role": "assistant",
                    "content": json.dumps(ev.get("payload", {}), sort_keys=True, ensure_ascii=False),
                },
            ],
        }
        redacted_sample, red_count = redact_obj(sample)
        total_redactions += red_count

        sig_text = (
            str(redacted_sample["brick_id"])
            + " "
            + str(redacted_sample["messages"][1]["content"])
        )
        sig = minhash_signature(sig_text)
        if any(minhash_jaccard(sig, prev) >= dedup_threshold for prev in kept_sigs):
            dedup_dropped += 1
            continue

        kept_sigs.append(sig)
        exported.append(redacted_sample)

    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    tmp = f"{out_abs}.sft.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        for rec in exported:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(tmp, out_abs)

    return {
        "schema_version": "4.0",
        "exported_count": len(exported),
        "skipped_unverified": skipped_unverified,
        "deduplicated_count": dedup_dropped,
        "redactions_applied": total_redactions,
        "output_path": out_abs,
    }
