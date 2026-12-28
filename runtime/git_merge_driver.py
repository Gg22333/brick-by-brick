#!/usr/bin/env python3
"""Dedicated Git Merge Driver for `.b2b/events.jsonl` (v4.0.0, Zero-Dependency Lite Core).

Design Invariants:
- `.b2b/events.jsonl` is the SINGLE authoritative source of truth (SQLite `runtime.db` is
  strictly a rebuildable read-only projection cache).
- Three-way merge (`base`, `ours`, `theirs`):
  1. Preserves causal order within each branch while interleaving concurrent branches by
     `(ts, branch_rank, original_seq)`.
  2. Deduplicates by `idempotency_key` (or canonical event content fingerprint when absent).
  3. Re-numbers `seq` (`1..N`) and re-seals the entire SHA-256 hash chain (`prev_hash` ->
     `event_hash`) using `ledger_runtime._canonical_event_dict` so `LedgerRuntime.verify_chain()`
     succeeds immediately after merge.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from typing import Any

_RUNTIME_DIR = os.path.dirname(os.path.abspath(__file__))
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from ledger_runtime import GENESIS_HASH, _canonical_event_dict  # noqa: E402


def _read_jsonl(path: str) -> list[dict[str, Any]]:
    if not path or not os.path.isfile(path):
        return []
    events: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            events.append(json.loads(line))
    return events


def _event_dedup_key(rec: dict[str, Any]) -> str:
    idem = rec.get("idempotency_key")
    if idem:
        return f"idem:{idem}"
    fp_obj = {
        "ts": rec.get("ts"),
        "event_type": rec.get("event_type"),
        "brick_id": rec.get("brick_id"),
        "state_from": rec.get("state_from"),
        "state_to": rec.get("state_to"),
        "payload": rec.get("payload", {}),
    }
    raw = json.dumps(fp_obj, sort_keys=True, ensure_ascii=False)
    return "fp:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def merge_event_streams(
    base_events: list[dict[str, Any]],
    ours_events: list[dict[str, Any]],
    theirs_events: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Merge 3 event streams, deduplicate, sort causally by timestamp, and re-seal hash chain."""
    seen: dict[str, tuple[float, int, int, dict[str, Any]]] = {}
    dedup_dropped = 0

    # Branch rank: base=0, ours=1, theirs=2 (deterministic tie-breaker)
    streams = ((0, base_events), (1, ours_events), (2, theirs_events))
    for branch_rank, stream in streams:
        for idx, rec in enumerate(stream):
            key = _event_dedup_key(rec)
            if key in seen:
                dedup_dropped += 1
                continue
            ts = float(rec.get("ts", 0.0) or 0.0)
            orig_seq = int(rec.get("seq", idx + 1) or (idx + 1))
            seen[key] = (ts, branch_rank, orig_seq, dict(rec))

    ordered = sorted(seen.values(), key=lambda item: (item[0], item[1], item[2]))

    merged: list[dict[str, Any]] = []
    prev_hash = GENESIS_HASH
    for new_seq, (_ts, _rank, _orig_seq, raw_rec) in enumerate(ordered, start=1):
        rec = {
            "seq": new_seq,
            "ts": raw_rec.get("ts", 0.0),
            "event_type": raw_rec.get("event_type", ""),
            "brick_id": raw_rec.get("brick_id"),
            "state_from": raw_rec.get("state_from"),
            "state_to": raw_rec.get("state_to"),
            "prev_hash": prev_hash,
            "payload": raw_rec.get("payload", {}),
        }
        if "idempotency_key" in raw_rec and raw_rec["idempotency_key"] is not None:
            rec["idempotency_key"] = raw_rec["idempotency_key"]
        canonical = json.dumps(_canonical_event_dict(rec), sort_keys=True, ensure_ascii=False)
        ev_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        rec["event_hash"] = ev_hash
        prev_hash = ev_hash
        merged.append(rec)

    stats = {
        "schema_version": "4.0",
        "base_count": len(base_events),
        "ours_count": len(ours_events),
        "theirs_count": len(theirs_events),
        "merged_count": len(merged),
        "deduplicated_count": dedup_dropped,
        "head_hash": prev_hash,
    }
    return merged, stats


def merge_events_files(
    base_path: str,
    ours_path: str,
    theirs_path: str,
    output_path: str | None = None,
) -> dict[str, Any]:
    """Git merge driver entrypoint: merge `%O %A %B` and write re-sealed ledger to `%A` (or output_path)."""
    base_ev = _read_jsonl(base_path)
    ours_ev = _read_jsonl(ours_path)
    theirs_ev = _read_jsonl(theirs_path)
    merged, stats = merge_event_streams(base_ev, ours_ev, theirs_ev)

    dest = os.path.abspath(output_path or ours_path)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = f"{dest}.merge.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        for rec in merged:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(tmp, dest)
    stats["output_path"] = dest
    return stats


def gitattributes_snippet() -> str:
    return ".b2b/events.jsonl merge=b2b-events\n"


def gitconfig_snippet() -> str:
    return (
        '[merge "b2b-events"]\n'
        '    name = brick-by-brick events.jsonl hash-chain merge driver\n'
        '    driver = python3 -m runtime.git_merge_driver %O %A %B\n'
    )


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print("Usage: python3 -m runtime.git_merge_driver <base> <ours> <theirs> [output]", file=sys.stderr)
        sys.exit(2)
    out = sys.argv[4] if len(sys.argv) > 4 else sys.argv[2]
    info = merge_events_files(sys.argv[1], sys.argv[2], sys.argv[3], output_path=out)
    print(json.dumps(info, ensure_ascii=False))
