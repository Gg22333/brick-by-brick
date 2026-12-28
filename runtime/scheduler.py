#!/usr/bin/env python3
"""Zero-dependency DAG Scheduler, TTL Lease Claimer & Mechanical State Projector.

Provides deterministic scheduling for both single-agent (mode="single") and
optional parallel/swarm execution (mode="wave") using Python 3 stdlib only:
  - Cycle detection (raises ValueError on cyclic deps)
  - Critical Path Length + Unblock Fan-Out + Priority scoring
  - Non-blocking CASCADE_BLOCKED propagation (one blocked brick never stalls unrelated READY bricks)
  - Fallback brick rerouting (fallback_of)
  - Path ownership overlap detection for conflict-free parallel waves
  - Advisory TTL file leases (BRICK_CLAIMED events in .b2b/events.jsonl)
  - Mechanical B2B_STATE.projected.md generation (eliminates LLM summary drift)
"""

from __future__ import annotations

import fnmatch
import json
import os
import posixpath
import time
from typing import Any

from context_gateway import build_handoff_package
from ledger_runtime import LedgerRuntime

PLAN_FILENAME = "plan.json"
PROJECTED_STATE_FILENAME = "B2B_STATE.projected.md"

_DONE_STATES = {"COMMITTED", "COMPLETED", "SKIPPED_CACHED"}
_BLOCKED_STATES = {"BLOCKED", "PARKED", "FAILED"}


def _norm_pattern(pat: str) -> str:
    p = str(pat or "").replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p.rstrip("/")


def path_matches_pattern(rel_path: str, pattern: str) -> bool:
    """Return True if a relative file path falls within an owned_paths pattern."""
    rp = _norm_pattern(rel_path)
    pat = _norm_pattern(pattern)
    if not pat:
        return False
    if pat.endswith("/**"):
        prefix = pat[:-3].rstrip("/")
        return rp == prefix or rp.startswith(prefix + "/")
    if "*" in pat or "?" in pat or "[" in pat:
        return fnmatch.fnmatch(rp, pat)
    return rp == pat or rp.startswith(pat + "/")


def patterns_overlap(pat_a: str, pat_b: str) -> bool:
    """Conservative overlap check between two glob/prefix path patterns."""
    a = _norm_pattern(pat_a)
    b = _norm_pattern(pat_b)
    if not a or not b:
        return False
    if a == b:
        return True
    if path_matches_pattern(a.rstrip("/*"), b) or path_matches_pattern(b.rstrip("/*"), a):
        return True
    base_a = a.split("*", 1)[0].rstrip("/")
    base_b = b.split("*", 1)[0].rstrip("/")
    if not base_a or not base_b:
        return True
    return base_a == base_b or base_a.startswith(base_b + "/") or base_b.startswith(base_a + "/")


def brick_paths_conflict(brick_a: dict[str, Any], brick_b: dict[str, Any]) -> bool:
    """Return True if two bricks cannot safely run in parallel."""
    if brick_a.get("access", "rw") == "ro" or brick_b.get("access", "rw") == "ro":
        return False
    paths_a = brick_a.get("owned_paths") or []
    paths_b = brick_b.get("owned_paths") or []
    # Conservative default: if an rw brick declares no owned_paths, treat it as global write
    if not paths_a or not paths_b:
        return True
    for pa in paths_a:
        for pb in paths_b:
            if patterns_overlap(pa, pb):
                return True
    return False


def _read_events(events_path: str) -> list[dict[str, Any]]:
    if not os.path.isfile(events_path):
        return []
    out: list[dict[str, Any]] = []
    with open(events_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def load_plan(project_root: str, plan: dict[str, Any] | None = None) -> dict[str, Any]:
    if plan is not None:
        return plan
    plan_path = os.path.join(os.path.abspath(project_root), ".b2b", PLAN_FILENAME)
    if not os.path.isfile(plan_path):
        raise FileNotFoundError(f"Plan file not found: {plan_path}")
    with open(plan_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_plan(project_root: str, plan: dict[str, Any]) -> str:
    b2b_dir = os.path.join(os.path.abspath(project_root), ".b2b")
    os.makedirs(b2b_dir, exist_ok=True)
    plan_path = os.path.join(b2b_dir, PLAN_FILENAME)
    tmp_path = f"{plan_path}.tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(plan, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, plan_path)
    return plan_path


def _validate_dag(bricks: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for b in bricks:
        bid = str(b.get("id", "")).strip()
        if not bid:
            raise ValueError("Every brick in plan must have a non-empty 'id'")
        if bid in by_id:
            raise ValueError(f"Duplicate brick id in plan: {bid}")
        by_id[bid] = b

    for bid, b in by_id.items():
        for dep in b.get("deps") or []:
            if dep not in by_id:
                raise ValueError(f"Brick {bid} depends on unknown brick: {dep}")
        fb = b.get("fallback_of")
        if fb is not None and fb not in by_id:
            raise ValueError(f"Brick {bid} declares fallback_of unknown brick: {fb}")

    # Cycle detection (0=unvisited, 1=visiting, 2=visited)
    color: dict[str, int] = {bid: 0 for bid in by_id}

    def dfs(u: str, trail: list[str]) -> None:
        color[u] = 1
        for dep in by_id[u].get("deps") or []:
            if color[dep] == 1:
                cycle = " -> ".join(trail + [u, dep])
                raise ValueError(f"Dependency cycle detected: {cycle}")
            if color[dep] == 0:
                dfs(dep, trail + [u])
        color[u] = 2

    for bid in by_id:
        if color[bid] == 0:
            dfs(bid, [])
    return by_id


def _compute_graph_metrics(by_id: dict[str, dict[str, Any]]) -> tuple[dict[str, int], dict[str, int]]:
    children: dict[str, list[str]] = {bid: [] for bid in by_id}
    for bid, b in by_id.items():
        for dep in b.get("deps") or []:
            children[dep].append(bid)

    cp_memo: dict[str, int] = {}

    def critical_path_len(u: str) -> int:
        if u in cp_memo:
            return cp_memo[u]
        if not children[u]:
            cp_memo[u] = 1
        else:
            cp_memo[u] = 1 + max(critical_path_len(c) for c in children[u])
        return cp_memo[u]

    desc_memo: dict[str, set[str]] = {}

    def descendants(u: str) -> set[str]:
        if u in desc_memo:
            return desc_memo[u]
        res: set[str] = set()
        for c in children[u]:
            res.add(c)
            res.update(descendants(c))
        desc_memo[u] = res
        return res

    cp_scores = {bid: critical_path_len(bid) for bid in by_id}
    unblock_counts = {bid: len(descendants(bid)) for bid in by_id}
    return cp_scores, unblock_counts


def _extract_ledger_brick_states(
    events: list[dict[str, Any]], now_ts: float | None = None
) -> tuple[dict[str, str], dict[str, int], dict[str, dict[str, Any]]]:
    now = time.time() if now_ts is None else now_ts
    states: dict[str, str] = {}
    retries: dict[str, int] = {}
    active_leases: dict[str, dict[str, Any]] = {}

    for ev in events:
        bid = ev.get("brick_id")
        if not bid:
            continue
        et = ev.get("event_type", "")
        st_to = ev.get("state_to") or ""
        payload = ev.get("payload") or {}

        if st_to:
            states[bid] = st_to
            if st_to in ("FAILED", "RECOVERY"):
                retries[bid] = retries.get(bid, 0) + 1
            if st_to in _DONE_STATES or st_to in _BLOCKED_STATES:
                active_leases.pop(bid, None)

        if et == "BRICK_CLAIMED":
            exp = float(payload.get("expires_at", 0))
            if exp > now:
                active_leases[bid] = {
                    "brick_id": bid,
                    "worker_id": payload.get("worker_id", ""),
                    "owned_paths": payload.get("owned_paths") or [],
                    "access": payload.get("access", "rw"),
                    "expires_at": exp,
                }
            else:
                active_leases.pop(bid, None)
        elif et == "BRICK_LEASE_RELEASED":
            active_leases.pop(bid, None)

    return states, retries, active_leases


def evaluate_schedule(
    project_root: str,
    plan: dict[str, Any] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Compute effective states, cascade blocks, fallback activations, and ranked READY bricks."""
    root = os.path.abspath(project_root)
    plan_obj = load_plan(root, plan=plan)
    bricks = plan_obj.get("bricks") or []
    by_id = _validate_dag(bricks)
    cp_scores, unblock_counts = _compute_graph_metrics(by_id)

    events_path = os.path.join(root, ".b2b", "events.jsonl")
    events = _read_events(events_path)
    ledger_states, retries, active_leases = _extract_ledger_brick_states(events, now_ts=now_ts)

    # Map primary brick -> list of fallback brick IDs
    fallbacks_for: dict[str, list[str]] = {}
    for b in bricks:
        fb_of = b.get("fallback_of")
        if fb_of:
            fallbacks_for.setdefault(fb_of, []).append(b["id"])

    # Determine which primary bricks are satisfied (either themselves done or a fallback is done)
    def is_satisfied(bid: str) -> bool:
        if ledger_states.get(bid) in _DONE_STATES:
            return True
        for fb_id in fallbacks_for.get(bid, []):
            if ledger_states.get(fb_id) in _DONE_STATES:
                return True
        return False

    # Determine which primary bricks are effectively blocked (blocked/failed and no committed fallback)
    def is_blocked_primary(bid: str) -> bool:
        if is_satisfied(bid):
            return False
        return ledger_states.get(bid) in _BLOCKED_STATES

    effective_states: dict[str, str] = {}
    ready_candidates: list[dict[str, Any]] = []

    for idx, b in enumerate(bricks):
        bid = b["id"]
        raw_st = ledger_states.get(bid, "")
        fb_of = b.get("fallback_of")

        if raw_st in _DONE_STATES:
            effective_states[bid] = raw_st
            continue
        if raw_st == "RUNNING":
            effective_states[bid] = "RUNNING"
            continue
        if raw_st in _BLOCKED_STATES:
            effective_states[bid] = raw_st
            continue

        # Fallback brick stays STANDBY until its primary brick is BLOCKED/FAILED
        if fb_of:
            if is_satisfied(fb_of):
                effective_states[bid] = "SKIPPED_NOT_NEEDED"
                continue
            if not is_blocked_primary(fb_of):
                effective_states[bid] = "STANDBY_FALLBACK"
                continue

        # Check dependencies (with transitive cascade-block propagation)
        deps = b.get("deps") or []
        dep_blocked = False
        dep_pending = False
        for d in deps:
            if is_satisfied(d):
                continue
            # Check if d is directly blocked (and has no ready/running fallback) or transitively blocked
            if is_blocked_primary(d):
                # If d has an active/ready fallback that hasn't failed, d is pending fallback rather than dead-blocked
                has_viable_fb = any(
                    ledger_states.get(fid) not in _BLOCKED_STATES
                    for fid in fallbacks_for.get(d, [])
                )
                if has_viable_fb:
                    dep_pending = True
                else:
                    dep_blocked = True
            else:
                dep_pending = True

        if dep_blocked:
            effective_states[bid] = "CASCADE_BLOCKED"
        elif dep_pending:
            effective_states[bid] = "WAITING_DEPS"
        else:
            effective_states[bid] = "READY"
            priority = int(b.get("priority", 1))
            score = priority * 100 + cp_scores[bid] * 10 + unblock_counts[bid]
            ready_candidates.append(
                {
                    "id": bid,
                    "title": b.get("title", ""),
                    "priority": priority,
                    "critical_path_len": cp_scores[bid],
                    "unblock_count": unblock_counts[bid],
                    "score": score,
                    "owned_paths": b.get("owned_paths") or [],
                    "access": b.get("access", "rw"),
                    "deps": deps,
                    "fallback_of": fb_of,
                    "retries": retries.get(bid, 0),
                    "_order": idx,
                }
            )

    # Propagate CASCADE_BLOCKED transitively across multi-hop chains
    changed = True
    while changed:
        changed = False
        for b in bricks:
            bid = b["id"]
            if effective_states.get(bid) == "WAITING_DEPS":
                if any(effective_states.get(d) == "CASCADE_BLOCKED" for d in (b.get("deps") or [])):
                    effective_states[bid] = "CASCADE_BLOCKED"
                    changed = True

    ready_candidates.sort(
        key=lambda x: (-x["priority"], -x["critical_path_len"], -x["unblock_count"], x["_order"], x["id"])
    )
    for item in ready_candidates:
        item.pop("_order", None)

    return {
        "execution_mode": plan_obj.get("execution_mode", "single"),
        "max_parallel": int(plan_obj.get("max_parallel", 3)),
        "effective_states": effective_states,
        "ready_ranked": ready_candidates,
        "active_leases": active_leases,
        "retries": retries,
        "event_count": len(events),
    }


def plan_next(
    project_root: str,
    mode: str | None = None,
    max_parallel: int | None = None,
    auto_handoff: bool = False,
    plan: dict[str, Any] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Select the next brick (mode='single') or conflict-free parallel wave (mode='wave')."""
    root = os.path.abspath(project_root)
    sched = evaluate_schedule(root, plan=plan, now_ts=now_ts)
    eff_mode = (mode or sched["execution_mode"] or "single").lower()
    if eff_mode not in ("single", "wave"):
        raise ValueError(f"Unsupported scheduling mode: {eff_mode}")

    limit = 1 if eff_mode == "single" else max(1, int(max_parallel or sched["max_parallel"] or 3))
    selected: list[dict[str, Any]] = []
    deferred_conflicts: list[dict[str, Any]] = []
    active_leases = sched["active_leases"]

    for cand in sched["ready_ranked"]:
        if len(selected) >= limit:
            break
        # Check conflict against active leases from other bricks
        lease_conflict = None
        for l_bid, lease in active_leases.items():
            if l_bid != cand["id"] and brick_paths_conflict(cand, lease):
                lease_conflict = l_bid
                break
        if lease_conflict:
            deferred_conflicts.append({"brick_id": cand["id"], "conflict_with": f"lease:{lease_conflict}"})
            continue

        # Check conflict against already-selected bricks in this wave
        wave_conflict = None
        for chosen in selected:
            if brick_paths_conflict(cand, chosen):
                wave_conflict = chosen["id"]
                break
        if wave_conflict:
            deferred_conflicts.append({"brick_id": cand["id"], "conflict_with": wave_conflict})
            continue

        entry = dict(cand)
        if auto_handoff:
            ho = build_handoff_package(root, cand["id"], dep_bricks=cand.get("deps") or None)
            entry["handoff_path"] = ho["handoff_path"]
        selected.append(entry)

    return {
        "mode": eff_mode,
        "max_parallel": limit,
        "selected": selected,
        "deferred_conflicts": deferred_conflicts,
        "ready_count": len(sched["ready_ranked"]),
        "effective_states": sched["effective_states"],
        "active_leases": active_leases,
    }


def claim_brick(
    project_root: str,
    brick_id: str,
    worker_id: str,
    ttl_sec: int = 1800,
    plan: dict[str, Any] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Claim an advisory TTL lease on a brick's owned_paths in the ledger."""
    if ttl_sec <= 0:
        raise ValueError("ttl_sec must be positive")
    root = os.path.abspath(project_root)
    now = time.time() if now_ts is None else now_ts
    plan_obj = load_plan(root, plan=plan)
    by_id = _validate_dag(plan_obj.get("bricks") or [])
    if brick_id not in by_id:
        raise ValueError(f"Unknown brick_id: {brick_id}")
    brick = by_id[brick_id]

    rt = LedgerRuntime(root)
    events = _read_events(rt.events_path)
    _states, _retries, active_leases = _extract_ledger_brick_states(events, now_ts=now)

    # Check existing active lease on same brick or overlapping owned_paths
    for l_bid, lease in active_leases.items():
        if lease["worker_id"] == worker_id and l_bid == brick_id:
            continue  # renewal by same worker is allowed
        if l_bid == brick_id or brick_paths_conflict(brick, lease):
            return {
                "granted": False,
                "brick_id": brick_id,
                "worker_id": worker_id,
                "conflict_brick": l_bid,
                "held_by": lease["worker_id"],
                "held_paths": lease["owned_paths"],
                "expires_at": lease["expires_at"],
            }

    expires_at = round(now + ttl_sec, 3)
    rec = rt.append_event(
        "BRICK_CLAIMED",
        brick_id=brick_id,
        payload={
            "worker_id": worker_id,
            "owned_paths": brick.get("owned_paths") or [],
            "access": brick.get("access", "rw"),
            "ttl_sec": ttl_sec,
            "expires_at": expires_at,
        },
    )
    return {
        "granted": True,
        "brick_id": brick_id,
        "worker_id": worker_id,
        "owned_paths": brick.get("owned_paths") or [],
        "expires_at": expires_at,
        "event_seq": rec["seq"],
    }


def project_state_markdown(
    project_root: str,
    plan: dict[str, Any] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Mechanically project B2B_STATE.projected.md from ledger + plan (zero LLM rewriting)."""
    root = os.path.abspath(project_root)
    rt = LedgerRuntime(root, auto_reconcile=False)
    chain_ok, chain_count, chain_reason = rt.verify_chain()
    sched = evaluate_schedule(root, plan=plan, now_ts=now_ts)
    eff = sched["effective_states"]

    committed = sorted(k for k, v in eff.items() if v in _DONE_STATES)
    running = sorted(k for k, v in eff.items() if v == "RUNNING")
    ready = [c["id"] for c in sched["ready_ranked"]]
    blocked = sorted(k for k, v in eff.items() if v in _BLOCKED_STATES)
    cascade = sorted(k for k, v in eff.items() if v == "CASCADE_BLOCKED")
    next_rec = ready[0] if ready else "NONE"

    lines = [
        "# B2B_STATE (Mechanical Projection — Do Not Hand-Edit)",
        "",
        "## POINTERS",
        f"- CHAIN_INTEGRITY: {'OK' if chain_ok else 'CORRUPTED'} (events={chain_count}, reason={chain_reason})",
        f"- EXECUTION_MODE: {sched['execution_mode']} (max_parallel={sched['max_parallel']})",
        f"- COMMITTED: {', '.join(committed) if committed else 'NONE'}",
        f"- RUNNING: {', '.join(running) if running else 'NONE'}",
        f"- NEXT_RECOMMENDED: {next_rec}",
        f"- READY_RANKED: {', '.join(ready) if ready else 'NONE'}",
        f"- BLOCKED: {', '.join(blocked) if blocked else 'NONE'}",
        f"- CASCADE_BLOCKED: {', '.join(cascade) if cascade else 'NONE'}",
        "",
        "## ACTIVE_LEASES",
    ]
    if sched["active_leases"]:
        for l_bid, lease in sorted(sched["active_leases"].items()):
            lines.append(
                f"- {l_bid}: worker={lease['worker_id']} paths={lease['owned_paths']} expires_at={lease['expires_at']}"
            )
    else:
        lines.append("- NONE")

    content = "\n".join(lines) + "\n"
    out_path = os.path.join(root, ".b2b", PROJECTED_STATE_FILENAME)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp_path = f"{out_path}.tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    os.replace(tmp_path, out_path)

    return {
        "projected_path": out_path,
        "chain_ok": chain_ok,
        "next_recommended": next_rec,
        "ready_ranked": ready,
        "blocked": blocked,
        "cascade_blocked": cascade,
        "markdown": content,
    }
