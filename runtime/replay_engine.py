"""Offline Deterministic Replay Engine for brick-by-brick v3.0.0.

Replays `.b2b/events.jsonl` purely offline (zero LLM calls, zero external
dependencies) to reconstruct brick states at any sequence number `up_to_seq`,
verify hash-chain integrity, compare against live projections, and emit a
portable audit report for post-mortem debugging or CI regression checks.
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from ledger_runtime import GENESIS_HASH, LedgerRuntime, win_safe_replace


def _compute_event_hash(ev: dict[str, Any]) -> str:
    """Recompute the canonical SHA-256 event hash matching LedgerRuntime."""
    # Support both v2.x payloads that hash canonical fields
    canonical = {
        "seq": ev.get("seq"),
        "ts": ev.get("ts"),
        "event_type": ev.get("event_type"),
        "brick_id": ev.get("brick_id"),
        "state_from": ev.get("state_from"),
        "state_to": ev.get("state_to"),
        "prev_hash": ev.get("prev_hash"),
        "payload": ev.get("payload", {}),
        "idempotency_key": ev.get("idempotency_key", ""),
    }
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _load_events_raw(events_path: str) -> list[dict[str, Any]]:
    if not os.path.isfile(events_path):
        return []
    events: list[dict[str, Any]] = []
    with open(events_path, "r", encoding="utf-8") as f:
        for line_no, raw in enumerate(f, start=1):
            s = raw.strip()
            if not s:
                continue
            try:
                events.append(json.loads(s))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Corrupt JSON at line {line_no} in {events_path}: {exc}") from exc
    return events


def replay_ledger(
    project_root: str,
    *,
    up_to_seq: int | None = None,
) -> dict[str, Any]:
    """Deterministically replay `.b2b/events.jsonl` offline up to `up_to_seq`."""
    root = os.path.abspath(project_root)
    rt = LedgerRuntime(root, auto_reconcile=False)
    chain_ok, total_verified, chain_reason = rt.verify_chain()
    events = _load_events_raw(rt.events_path)

    brick_states: dict[str, str] = {}
    timeline: list[dict[str, Any]] = []
    event_counts: dict[str, int] = {}
    human_gates: list[dict[str, Any]] = []
    rollbacks: list[dict[str, Any]] = []
    circuit_breakers: list[dict[str, Any]] = []

    replayed = 0
    last_seq = 0
    last_hash = GENESIS_HASH

    for ev in events:
        seq = int(ev.get("seq", 0))
        if up_to_seq is not None and seq > int(up_to_seq):
            break
        replayed += 1
        last_seq = seq
        last_hash = str(ev.get("event_hash", ""))
        etype = str(ev.get("event_type", ""))
        bid = str(ev.get("brick_id", "GLOBAL"))
        st_to = ev.get("state_to")
        event_counts[etype] = event_counts.get(etype, 0) + 1

        if st_to:
            brick_states[bid] = str(st_to)

        if etype in ("HUMAN_GATE_PAUSED", "HUMAN_GATE_APPROVED"):
            human_gates.append({"seq": seq, "brick_id": bid, "event_type": etype})
        elif "ROLLBACK" in etype or "RECOVERY" in etype:
            rollbacks.append({"seq": seq, "brick_id": bid, "event_type": etype})
        elif "CIRCUIT_BREAKER" in etype:
            circuit_breakers.append({"seq": seq, "brick_id": bid, "event_type": etype})

        timeline.append(
            {
                "seq": seq,
                "event_type": etype,
                "brick_id": bid,
                "state_from": ev.get("state_from"),
                "state_to": st_to,
            }
        )

    return {
        "project_root": root,
        "chain_ok": chain_ok,
        "chain_reason": chain_reason,
        "total_events": len(events),
        "verified_events": total_verified,
        "replayed_events": replayed,
        "up_to_seq": up_to_seq,
        "last_seq": last_seq,
        "last_event_hash": last_hash,
        "brick_states": brick_states,
        "event_counts": event_counts,
        "human_gates": human_gates,
        "rollbacks": rollbacks,
        "circuit_breakers": circuit_breakers,
        "timeline": timeline,
    }


def compare_replay_with_state(project_root: str) -> dict[str, Any]:
    """Compare full offline replay against LedgerRuntime's live SQLite projection."""
    root = os.path.abspath(project_root)
    rep = replay_ledger(root)
    rt = LedgerRuntime(root, auto_reconcile=True)
    live_states = rt.get_brick_states() if hasattr(rt, "get_brick_states") else {}

    # Fallback: query SQLite directly if helper name differs
    if not live_states and os.path.isfile(rt.db_path):
        con = rt._connect_db()
        try:
            rows = con.execute(
                "SELECT brick_id, state_to FROM events WHERE state_to IS NOT NULL AND state_to != '' ORDER BY seq ASC"
            ).fetchall()
            live_states = {}
            for bid, st_to in rows:
                live_states[str(bid)] = str(st_to)
        finally:
            con.close()

    mismatches: list[dict[str, Any]] = []
    all_keys = sorted(set(rep["brick_states"].keys()) | set(live_states.keys()))
    for k in all_keys:
        r_val = rep["brick_states"].get(k)
        l_val = live_states.get(k)
        if r_val != l_val:
            mismatches.append({"brick_id": k, "replayed": r_val, "live": l_val})

    return {
        "matches": rep["chain_ok"] and len(mismatches) == 0,
        "chain_ok": rep["chain_ok"],
        "replayed_events": rep["replayed_events"],
        "brick_count": len(all_keys),
        "mismatches": mismatches,
    }


def export_replay_report(
    project_root: str,
    output_path: str | None = None,
    *,
    up_to_seq: int | None = None,
) -> dict[str, Any]:
    """Write a human-readable deterministic replay audit report (`.b2b/REPLAY_REPORT.md`)."""
    root = os.path.abspath(project_root)
    rep = replay_ledger(root, up_to_seq=up_to_seq)
    cmp_res = compare_replay_with_state(root) if up_to_seq is None else None
    out = (
        os.path.abspath(output_path)
        if output_path
        else os.path.join(root, ".b2b", "REPLAY_REPORT.md")
    )
    os.makedirs(os.path.dirname(out), exist_ok=True)

    lines = [
        "# B2B Offline Deterministic Replay Report",
        "",
        f"- **Ledger Chain Integrity**: `chain_ok={rep['chain_ok']}` ({rep['replayed_events']}/{rep['total_events']} events replayed)",
        f"- **Last Seq / Hash**: `seq={rep['last_seq']}` · `{rep['last_event_hash'][:16]}`",
        f"- **Human Gates**: {len(rep['human_gates'])} · **Rollbacks**: {len(rep['rollbacks'])} · **Circuit Breakers**: {len(rep['circuit_breakers'])}",
    ]
    if cmp_res is not None:
        lines.append(
            f"- **Live Projection Parity**: `matches={cmp_res['matches']}` (mismatches={len(cmp_res['mismatches'])})"
        )
    lines.append("")
    lines.append("## Reconstructed Brick States")
    if rep["brick_states"]:
        for bid, st in sorted(rep["brick_states"].items()):
            lines.append(f"- `{bid}`: `{st}`")
    else:
        lines.append("- *(no brick state transitions recorded)*")

    lines.append("")
    lines.append("## Timeline Summary")
    for item in rep["timeline"][-30:]:
        lines.append(
            f"- `seq={item['seq']}` `{item['event_type']}` ({item['brick_id']}): {item['state_from']} -> {item['state_to']}"
        )

    tmp = f"{out}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    win_safe_replace(tmp, out)

    return {
        "report_path": out,
        "chain_ok": rep["chain_ok"],
        "replayed_events": rep["replayed_events"],
        "matches_live": cmp_res["matches"] if cmp_res is not None else None,
    }
