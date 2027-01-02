#!/usr/bin/env python3
"""Zero-dependency DAG Scheduler, TTL Lease Claimer, Wave Merge Gate & State Projector.

Provides deterministic scheduling for both single-agent (mode="single") and
optional parallel/swarm execution (mode="wave") using Python 3 stdlib only:
  - Cycle detection (raises ValueError on cyclic deps)
  - Critical Path Length + Unblock Fan-Out + Priority scoring
  - Non-blocking CASCADE_BLOCKED propagation (one blocked brick never stalls unrelated READY bricks)
  - Retry Circuit Breaker -> Auto-Fallback (CIRCUIT_OPEN_BLOCKED when retries >= max_retries)
  - Incremental DAG Cache Pruning (SKIPPED_CACHED when verify_gate input_hash cache hits)
  - Path ownership overlap detection for conflict-free parallel waves
  - Advisory TTL file leases (BRICK_CLAIMED events in .b2b/events.jsonl)
  - Wave-Level Integration Merge Gate (merge_wave -> ckpt_<wave_id>.zip or Fail-Closed rollback)
  - Mechanical B2B_STATE.projected.md generation (eliminates LLM summary drift)
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import subprocess
import sys
import time
from typing import Any

from context_gateway import build_handoff_package
from goal_horizon import (
    detect_no_progress,
    evaluate_fast_slow_and_referee,
    evaluate_goal_coverage,
    parse_origin_goal_weights,
    propose_horizon_extension,
)
from ledger_runtime import LedgerRuntime, win_safe_replace
from recovery_engine import recover_project, save_brick_checkpoint
from routing_advisor import recommend_brick_model_tier
from semantic_contract import detect_semantic_conflicts
from verify_gate import verifier_environment, _compute_input_hash, _matches_owned_path, _safe_resolve

PLAN_FILENAME = "plan.json"
PROJECTED_STATE_FILENAME = "B2B_STATE.projected.md"

_DONE_STATES = {"COMMITTED", "COMPLETED", "SKIPPED_CACHED"}
_BLOCKED_STATES = {"BLOCKED", "PARKED", "FAILED", "CIRCUIT_OPEN_BLOCKED"}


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
    win_safe_replace(tmp_path, plan_path)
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


def _has_valid_verify_cache(root: str, brick: dict[str, Any], plan_obj: dict[str, Any]) -> bool:
    """Check if brick's target_files already have a VERIFIED cache_<hash16>.json hit."""
    target_files = brick.get("target_files") or []
    if not target_files:
        return False

    from gate_state import gate_lock, validate_latest
    # Governance needs a fresh gate decision, never an inferred DAG completion.
    if not os.path.isdir(os.path.join(root, ".b2b", "evidence")):
        return False
    if any(os.path.exists(os.path.join(root, ".b2b", name)) for name in (
            "acceptance_contract.json", "independent_reviews.jsonl", "active_charter_index.json")):
        return False
    if any(brick.get(key) or plan_obj.get(key) for key in (
            "strict_review", "strict_integrity", "external_verifiers", "test_baseline", "doc_rules")):
        return False
    try:
        with gate_lock(root):
            decision = validate_latest(root, brick["id"], required=True)
    except (ValueError, KeyError, OSError, TypeError, AttributeError):
        return False

    owned_paths = brick.get("owned_paths")
    file_hashes: dict[str, str] = {}
    for rel in target_files:
        try:
            resolved = _safe_resolve(root, rel)
        except ValueError:
            return False
        if owned_paths and not _matches_owned_path(rel, owned_paths):
            return False
        if not os.path.isfile(resolved) or os.path.getsize(resolved) <= 0:
            return False
        with open(resolved, "rb") as f:
            file_hashes[rel] = hashlib.sha256(f.read()).hexdigest()

    origin_sha256 = brick.get("origin_sha256") or plan_obj.get("origin_sha256")
    forbid_regex = brick.get("forbid_regex")
    check_cmd = brick.get("check_cmd")
    allow_shell = bool(brick.get("allow_shell", False))
    protected_hashes = brick.get("protected_hashes")

    ev_dir = os.path.join(root, ".b2b", "evidence")
    candidates = [owned_paths] if owned_paths else []
    candidates.append(None)

    for cand_owned in candidates:
        input_hash = _compute_input_hash(
            origin_sha256,
            file_hashes,
            forbid_regex,
            check_cmd,
            allow_shell,
            protected_hashes=protected_hashes,
            owned_paths=cand_owned,
            snapshot_sha256=decision["snapshot"],
        )
        cache_path = os.path.join(ev_dir, f"cache_{input_hash[:16]}.json")
        if not os.path.isfile(cache_path):
            continue
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if (
                cached.get("input_hash") == input_hash == decision["input_hash"]
                and cached.get("verdict") == "VERIFIED"
                and cached.get("commit_allowed") is True
            ):
                return True
        except Exception:
            continue
    return False


def evaluate_schedule(
    project_root: str,
    plan: dict[str, Any] | None = None,
    now_ts: float | None = None,
    prune_cached: bool = True,
) -> dict[str, Any]:
    """Compute effective states, circuit-breaker fallbacks, cache pruning, and ranked READY bricks."""
    root = os.path.abspath(project_root)
    plan_obj = load_plan(root, plan=plan)
    bricks = plan_obj.get("bricks") or []
    by_id = _validate_dag(bricks)
    cp_scores, unblock_counts = _compute_graph_metrics(by_id)

    events_path = os.path.join(root, ".b2b", "events.jsonl")
    events = _read_events(events_path)
    ledger_states, retries, active_leases = _extract_ledger_brick_states(events, now_ts=now_ts)

    default_max_retries = int(plan_obj.get("default_max_retries", 2))
    circuit_open_bricks: set[str] = set()
    cached_pruned_bricks: set[str] = set()

    for b in bricks:
        bid = b["id"]
        raw_st = ledger_states.get(bid, "")
        if raw_st in _DONE_STATES:
            continue
        if prune_cached and raw_st in ("", "READY") and _has_valid_verify_cache(root, b, plan_obj):
            cached_pruned_bricks.add(bid)
            continue
        max_r = int(b.get("max_retries", default_max_retries))
        if max_r > 0 and retries.get(bid, 0) >= max_r:
            circuit_open_bricks.add(bid)

    # Map primary brick -> list of fallback brick IDs
    fallbacks_for: dict[str, list[str]] = {}
    for b in bricks:
        fb_of = b.get("fallback_of")
        if fb_of:
            fallbacks_for.setdefault(fb_of, []).append(b["id"])

    def is_done_brick(bid: str) -> bool:
        return (ledger_states.get(bid) in _DONE_STATES) or (bid in cached_pruned_bricks)

    # Determine which primary bricks are satisfied (either themselves done/cached or a fallback is done/cached)
    def is_satisfied(bid: str) -> bool:
        if is_done_brick(bid):
            return True
        for fb_id in fallbacks_for.get(bid, []):
            if is_done_brick(fb_id):
                return True
        return False

    # Determine which primary bricks are effectively blocked (blocked/failed/circuit-open and no committed fallback)
    def is_blocked_primary(bid: str) -> bool:
        if is_satisfied(bid):
            return False
        return (ledger_states.get(bid) in _BLOCKED_STATES) or (bid in circuit_open_bricks)

    effective_states: dict[str, str] = {}
    ready_candidates: list[dict[str, Any]] = []

    for idx, b in enumerate(bricks):
        bid = b["id"]
        raw_st = ledger_states.get(bid, "")
        fb_of = b.get("fallback_of")

        if raw_st in _DONE_STATES:
            effective_states[bid] = raw_st
            continue
        if bid in cached_pruned_bricks:
            effective_states[bid] = "SKIPPED_CACHED"
            continue
        if bid in circuit_open_bricks:
            effective_states[bid] = "CIRCUIT_OPEN_BLOCKED"
            continue
        if raw_st == "RUNNING":
            effective_states[bid] = "RUNNING"
            continue
        if raw_st in _BLOCKED_STATES:
            effective_states[bid] = raw_st
            continue

        # Fallback brick stays STANDBY until its primary brick is BLOCKED/FAILED/CIRCUIT_OPEN_BLOCKED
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
            if is_blocked_primary(d):
                has_viable_fb = any(
                    (ledger_states.get(fid) not in _BLOCKED_STATES) and (fid not in circuit_open_bricks)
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
        "circuit_open": sorted(circuit_open_bricks),
        "cached_pruned": sorted(cached_pruned_bricks),
        "event_count": len(events),
    }


def plan_next(
    project_root: str,
    mode: str | None = None,
    max_parallel: int | None = None,
    auto_handoff: bool = False,
    plan: dict[str, Any] | None = None,
    now_ts: float | None = None,
    prune_cached: bool = True,
    check_horizon: bool = True,
    no_adaptive: bool = False,
    memory_root: str | None = None,
    task_id: str | None = None,
    task_token: str | None = None,
    memory_namespace: str = "global",
    require_task_token: bool = False,
) -> dict[str, Any]:
    """Select the next brick (mode='single') or conflict-free parallel wave (mode='wave')."""
    root = os.path.abspath(project_root)
    sched = evaluate_schedule(root, plan=plan, now_ts=now_ts, prune_cached=prune_cached)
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
        entry["routing_hint"] = recommend_brick_model_tier(
            cand,
            retry_count=int(cand.get("retries", 0) or 0),
            is_merge_wave=(eff_mode == "wave" and limit > 1),
        )
        if auto_handoff:
            ho = build_handoff_package(
                root,
                cand["id"],
                dep_bricks=cand.get("deps") or None,
                memory_root=memory_root,
                task_id=task_id,
                memory_namespace=memory_namespace,
                task_token=task_token,
                require_task_token=require_task_token,
            )
            entry["handoff_path"] = ho["handoff_path"]
        selected.append(entry)

    result: dict[str, Any] = {
        "mode": eff_mode,
        "max_parallel": limit,
        "selected": selected,
        "deferred_conflicts": deferred_conflicts,
        "ready_count": len(sched["ready_ranked"]),
        "effective_states": sched["effective_states"],
        "active_leases": active_leases,
        "circuit_open": sched["circuit_open"],
        "cached_pruned": sched["cached_pruned"],
    }
    if check_horizon and not no_adaptive:
        plan_obj = load_plan(root, plan=plan)
        origin_path = os.path.join(root, ".b2b", "B2B_ORIGIN.md")
        origin_w = parse_origin_goal_weights(origin_path)
        cov = evaluate_goal_coverage(
            plan_obj,
            sched["effective_states"],
            threshold=float(plan_obj.get("goal_threshold", 0.80)),
            origin_weights=origin_w,
        )
        events = _read_events(os.path.join(root, ".b2b", "events.jsonl"))
        np_rep = detect_no_progress(events, window=int(plan_obj.get("no_progress_window", 3)))
        eff_vals = set(sched["effective_states"].values())
        all_done = bool(sched["effective_states"]) and eff_vals.issubset(_DONE_STATES | {"SKIPPED_NOT_NEEDED"})
        premature_blocked = all_done and cov["status"] == "HORIZON_INSUFFICIENT"
        result["no_progress"] = np_rep
        result["goal_horizon"] = {
            "status": "NO_PROGRESS_HALT" if np_rep["stalled"] else cov["status"],
            "weighted_coverage": cov["weighted_coverage"],
            "sufficient": cov["sufficient"],
            "premature_victory_blocked": premature_blocked,
            "zero_coverage_core_dims": cov["zero_coverage_core_dims"],
            "top_gap": cov["gaps"][0] if cov["gaps"] else None,
        }
    return result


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
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("A worker ID is required")
    rt = LedgerRuntime(root, auto_reconcile=False)
    with rt._lock():
        now = time.time() if now_ts is None else now_ts
        plan_obj = load_plan(root, plan=plan)
        by_id = _validate_dag(plan_obj.get("bricks") or [])
        if brick_id not in by_id:
            raise ValueError(f"Unknown brick_id: {brick_id}")
        brick = by_id[brick_id]

        events = _read_events(rt.events_path)
        _states, _retries, active_leases = _extract_ledger_brick_states(events, now_ts=now)
        if _states.get(brick_id) in _DONE_STATES | _BLOCKED_STATES:
            return {"granted": False, "brick_id": brick_id, "worker_id": worker_id,
                    "reason": "BRICK_NOT_CLAIMABLE", "state": _states[brick_id]}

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
        rec = rt._append_locked(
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


def merge_wave(
    project_root: str,
    wave_id: str,
    brick_ids: list[str],
    integration_cmd: list[str] | str | None = None,
    allow_shell: bool = False,
    origin_sha256: str | None = None,
    rollback_to_brick: str | None = None,
    run_pre_end_check: bool = False,
    contract_baseline: dict[str, dict[str, Any]] | None = None,
    contract_files: list[str] | None = None,
) -> dict[str, Any]:
    """Wave-Level Integration Merge Gate: verify wave bricks + integration tests -> ckpt_<wave_id>.zip or rollback."""
    root = os.path.abspath(project_root)
    wid = str(wave_id or "").strip()
    if not wid:
        raise ValueError("wave_id must be non-empty")
    if not brick_ids:
        raise ValueError("brick_ids must be non-empty")

    rt = LedgerRuntime(root, auto_reconcile=False)
    chain_ok, chain_count, chain_reason = rt.verify_chain()
    checks: dict[str, Any] = {
        "ledger_chain": {"ok": chain_ok, "events": chain_count, "reason": chain_reason}
    }
    if not chain_ok:
        return {
            "merged": False,
            "verdict": "WAVE_MERGE_FAILED",
            "wave_id": wid,
            "brick_ids": list(brick_ids),
            "incomplete_bricks": list(brick_ids),
            "checks": checks,
            "checkpoint_path": None,
            "rolled_back": False,
            "rollback_result": None,
        }

    all_ok = True

    # Cross-file semantic contract conflict gate (catches breaking API changes across disjoint owned_paths)
    if contract_baseline is not None:
        sem_res = detect_semantic_conflicts(root, contract_baseline, rel_files=contract_files)
        checks["semantic_contracts"] = sem_res
        if not sem_res["ok"]:
            all_ok = False

    # Optional ORIGIN_SHA256 verification
    if origin_sha256:
        origin_path = os.path.join(root, ".b2b", "B2B_ORIGIN.md")
        if not os.path.isfile(origin_path):
            checks["origin_sha256"] = {"ok": False, "exists": False}
            all_ok = False
        else:
            with open(origin_path, "rb") as f:
                actual_origin = hashlib.sha256(f.read()).hexdigest()[:12]
            ok_orig = actual_origin == origin_sha256
            checks["origin_sha256"] = {"ok": ok_orig, "expected": origin_sha256, "actual": actual_origin}
            if not ok_orig:
                all_ok = False

    # Verify all bricks in the wave are completed (either in ledger or via valid plan fallback/cache)
    events = _read_events(rt.events_path)
    ledger_states, _retries, _leases = _extract_ledger_brick_states(events)
    effective_states: dict[str, str] = {}
    plan_path = os.path.join(root, ".b2b", PLAN_FILENAME)
    if os.path.isfile(plan_path):
        try:
            sched = evaluate_schedule(root, prune_cached=True)
            effective_states = sched["effective_states"]
        except Exception:
            effective_states = {}

    incomplete_bricks: list[str] = []
    for bid in brick_ids:
        st = effective_states.get(bid) or ledger_states.get(bid, "MISSING")
        if st not in _DONE_STATES:
            incomplete_bricks.append(bid)
    checks["wave_bricks"] = {
        "ok": len(incomplete_bricks) == 0,
        "required": list(brick_ids),
        "incomplete": incomplete_bricks,
    }
    if incomplete_bricks:
        all_ok = False

    # Optional cross-brick integration command (safe allow_shell=False default)
    if integration_cmd:
        if isinstance(integration_cmd, (list, tuple)):
            argv: Any = list(integration_cmd)
            use_shell = False
        else:
            if not allow_shell:
                checks["integration_cmd"] = {
                    "ok": False,
                    "returncode": -1,
                    "output": "shell execution requires allow_shell=True",
                }
                all_ok = False
                argv = None
                use_shell = False
            else:
                argv = integration_cmd
                use_shell = True
        if argv is not None:
            try:
                proc = subprocess.run(argv, shell=use_shell, cwd=root, env=verifier_environment(),
                                      capture_output=True, text=True, timeout=120)
            except (OSError, subprocess.TimeoutExpired) as exc:
                proc = subprocess.CompletedProcess(argv, -1, "", type(exc).__name__)
            out = (proc.stdout + proc.stderr).strip()[-1000:]
            ok_cmd = proc.returncode == 0
            checks["integration_cmd"] = {"ok": ok_cmd, "returncode": proc.returncode, "output": out}
            if not ok_cmd:
                all_ok = False

    # Optional pre_end_check cleanliness gate
    if run_pre_end_check:
        pre_end_script = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "pre_end_check.py"
        )
        if os.path.isfile(pre_end_script):
            rel_dir = os.path.join(root, "release")
            scan_target = rel_dir if os.path.isdir(rel_dir) else root
            proc = subprocess.run(
                [sys.executable, "-B", pre_end_script, scan_target],
                cwd=root,
                env=verifier_environment(),
                capture_output=True,
                text=True,
                timeout=60,
            )
            ok_pre = proc.returncode == 0
            checks["pre_end_check"] = {
                "ok": ok_pre,
                "returncode": proc.returncode,
                "output": (proc.stdout + proc.stderr).strip()[-1000:],
            }
            if not ok_pre:
                all_ok = False

    if all_ok:
        cp = save_brick_checkpoint(root, wid)
        ev = rt.append_event(
            "WAVE_MERGED",
            brick_id=wid,
            payload={
                "wave_id": wid,
                "brick_ids": list(brick_ids),
                "checkpoint_path": cp["checkpoint_path"],
                "checks": checks,
            },
        )
        return {
            "merged": True,
            "verdict": "WAVE_MERGED",
            "wave_id": wid,
            "brick_ids": list(brick_ids),
            "incomplete_bricks": [],
            "checks": checks,
            "checkpoint_path": cp["checkpoint_path"],
            "event_seq": ev["seq"],
            "rolled_back": False,
            "rollback_result": None,
        }

    ev = rt.append_event(
        "WAVE_MERGE_FAILED",
        brick_id=wid,
        payload={
            "wave_id": wid,
            "brick_ids": list(brick_ids),
            "incomplete_bricks": incomplete_bricks,
            "checks": checks,
            "rollback_to_brick": rollback_to_brick or "",
        },
    )
    rollback_res = None
    rolled_back = False
    if rollback_to_brick:
        rollback_res = recover_project(
            root,
            expected_origin_sha256=origin_sha256,
            apply_rollback=True,
            target_brick=rollback_to_brick,
        )
        rolled_back = bool(rollback_res.get("rolled_back"))

    return {
        "merged": False,
        "verdict": "WAVE_MERGE_FAILED",
        "wave_id": wid,
        "brick_ids": list(brick_ids),
        "incomplete_bricks": incomplete_bricks,
        "checks": checks,
        "checkpoint_path": None,
        "event_seq": ev["seq"],
        "rolled_back": rolled_back,
        "rollback_result": rollback_res,
    }


def project_state_markdown(
    project_root: str,
    plan: dict[str, Any] | None = None,
    now_ts: float | None = None,
    prune_cached: bool = True,
) -> dict[str, Any]:
    """Mechanically project B2B_STATE.projected.md from ledger + plan (zero LLM rewriting)."""
    root = os.path.abspath(project_root)
    rt = LedgerRuntime(root, auto_reconcile=False)
    chain_ok, chain_count, chain_reason = rt.verify_chain()
    sched = evaluate_schedule(root, plan=plan, now_ts=now_ts, prune_cached=prune_cached)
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
        f"- CIRCUIT_OPEN: {', '.join(sched['circuit_open']) if sched['circuit_open'] else 'NONE'}",
        f"- CACHED_PRUNED: {', '.join(sched['cached_pruned']) if sched['cached_pruned'] else 'NONE'}",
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
    win_safe_replace(tmp_path, out_path)

    return {
        "projected_path": out_path,
        "chain_ok": chain_ok,
        "next_recommended": next_rec,
        "ready_ranked": ready,
        "blocked": blocked,
        "cascade_blocked": cascade,
        "circuit_open": sched["circuit_open"],
        "cached_pruned": sched["cached_pruned"],
        "markdown": content,
    }


def replan_split_brick(
    project_root: str,
    brick_id: str,
    sub_bricks: list[dict[str, Any]],
    plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dynamic Replan: split an oversized/over-budget brick into sub-bricks preserving deps & owned_paths."""
    if not sub_bricks or len(sub_bricks) < 2:
        raise ValueError("sub_bricks must contain at least 2 sub-brick definitions")
    root = os.path.abspath(project_root)
    plan_obj = load_plan(root, plan=plan)
    bricks = list(plan_obj.get("bricks") or [])
    by_id = _validate_dag(bricks)
    if brick_id not in by_id:
        raise ValueError(f"Unknown brick_id to split: {brick_id}")

    orig = by_id[brick_id]
    orig_deps = list(orig.get("deps") or [])
    orig_paths = list(orig.get("owned_paths") or [])
    orig_priority = int(orig.get("priority", 1))
    orig_access = orig.get("access", "rw")

    new_subs: list[dict[str, Any]] = []
    sub_ids: list[str] = []
    for idx, raw_sub in enumerate(sub_bricks):
        sub = dict(raw_sub)
        sid = str(sub.get("id", "")).strip()
        if not sid:
            raise ValueError("Each sub-brick must define a non-empty 'id'")
        sub_ids.append(sid)
        if "owned_paths" not in sub or not sub["owned_paths"]:
            sub["owned_paths"] = list(orig_paths)
        if "priority" not in sub:
            sub["priority"] = orig_priority
        if "access" not in sub:
            sub["access"] = orig_access
        if "deps" not in sub:
            sub["deps"] = list(orig_deps) if idx == 0 else [sub_ids[idx - 1]]
        new_subs.append(sub)

    tail_id = sub_ids[-1]
    updated_bricks: list[dict[str, Any]] = []
    for b in bricks:
        if b["id"] == brick_id:
            updated_bricks.extend(new_subs)
            continue
        nb = dict(b)
        if brick_id in (nb.get("deps") or []):
            nb["deps"] = [tail_id if d == brick_id else d for d in nb["deps"]]
        if nb.get("fallback_of") == brick_id:
            nb["fallback_of"] = tail_id
        updated_bricks.append(nb)

    # Validate DAG integrity before persisting
    _validate_dag(updated_bricks)
    new_plan = dict(plan_obj)
    new_plan["bricks"] = updated_bricks
    plan_path = save_plan(root, new_plan)

    rt = LedgerRuntime(root)
    ev = rt.append_event(
        "BRICK_REPLANNED",
        brick_id=brick_id,
        payload={
            "replaced_brick": brick_id,
            "sub_brick_ids": sub_ids,
            "tail_brick_id": tail_id,
        },
    )
    return {
        "replanned": True,
        "replaced_brick": brick_id,
        "sub_brick_ids": sub_ids,
        "tail_brick_id": tail_id,
        "plan_path": plan_path,
        "event_seq": ev["seq"],
    }


def evaluate_meta_lineage(
    project_root: str,
    upstream_hashes: dict[str, str],
    plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Cross-Repo Asset Lineage: detect bricks invalidated by upstream contract/artifact hash changes."""
    root = os.path.abspath(project_root)
    plan_obj = load_plan(root, plan=plan)
    bricks = plan_obj.get("bricks") or []
    by_id = _validate_dag(bricks)

    children: dict[str, list[str]] = {bid: [] for bid in by_id}
    for bid, b in by_id.items():
        for dep in b.get("deps") or []:
            children[dep].append(bid)

    directly_stale: list[dict[str, Any]] = []
    stale_set: set[str] = set()
    for b in bricks:
        bid = b["id"]
        up_deps = b.get("upstream_deps") or {}
        if not isinstance(up_deps, dict):
            continue
        mismatches = []
        for up_name, expected_sha in sorted(up_deps.items()):
            actual_sha = str(upstream_hashes.get(up_name, "")).strip()
            exp_clean = str(expected_sha).strip()
            if not actual_sha or not actual_sha.startswith(exp_clean):
                mismatches.append({"upstream": up_name, "expected": exp_clean, "actual": actual_sha})
        if mismatches:
            stale_set.add(bid)
            directly_stale.append({"brick_id": bid, "mismatches": mismatches})

    # Propagate invalidation transitively downstream
    invalidated: set[str] = set(stale_set)
    queue = list(stale_set)
    while queue:
        cur = queue.pop(0)
        for ch in children.get(cur, []):
            if ch not in invalidated:
                invalidated.add(ch)
                queue.append(ch)

    return {
        "in_sync": len(stale_set) == 0,
        "directly_stale": directly_stale,
        "invalidated_bricks": sorted(invalidated),
    }


def delta_replan_on_amend(
    project_root: str,
    changed_brick_ids: list[str],
    reason: str = "",
    new_origin_sha256: str | None = None,
) -> dict[str, Any]:
    """Incremental impact analysis after [B2B:ORIGIN:AMEND].

    Computes the transitive downstream closure of `changed_brick_ids` in the DAG,
    invalidates only affected bricks back to READY, and preserves all unaffected
    COMMITTED/COMPLETED bricks untouched.
    """
    root = os.path.abspath(project_root)
    plan = load_plan(root)
    bricks = plan.get("bricks") or []
    brick_map = {str(b["id"]): b for b in bricks if b.get("id")}

    seeds = [str(bid) for bid in changed_brick_ids if str(bid) in brick_map]
    unknown = [str(bid) for bid in changed_brick_ids if str(bid) not in brick_map]
    if unknown:
        raise ValueError(f"Unknown brick_id(s) for delta_replan: {unknown}")

    # Build parent -> children adjacency list
    children: dict[str, list[str]] = {bid: [] for bid in brick_map}
    for bid, b in brick_map.items():
        for dep in b.get("deps") or []:
            dep_s = str(dep)
            if dep_s in children:
                children[dep_s].append(bid)

    affected: set[str] = set()
    queue = list(seeds)
    while queue:
        cur = queue.pop(0)
        if cur in affected:
            continue
        affected.add(cur)
        for nxt in children.get(cur, []):
            if nxt not in affected:
                queue.append(nxt)

    rt = LedgerRuntime(root)
    cur_states: dict[str, str] = {}
    if os.path.isfile(rt.events_path):
        with open(rt.events_path, "r", encoding="utf-8") as _ef:
            for _ln in _ef:
                _ln = _ln.strip()
                if not _ln:
                    continue
                _rec = json.loads(_ln)
                if _rec.get("state_to") and _rec.get("brick_id"):
                    cur_states[str(_rec["brick_id"])] = str(_rec["state_to"])

    invalidated: list[str] = []
    preserved: list[str] = []
    for bid in brick_map:
        st = cur_states.get(bid, "READY")
        if bid in affected:
            if st != "READY":
                rt._append_record(
                    "STATE_TRANSITION",
                    brick_id=bid,
                    state_from=st,
                    state_to="READY",
                    management="replan",
                    payload={"delta_replan_invalidated": True, "reason": reason or "ORIGIN_AMEND"},
                )
            invalidated.append(bid)
        elif st in ("COMMITTED", "COMPLETED"):
            preserved.append(bid)

    if new_origin_sha256:
        plan["origin_sha256"] = str(new_origin_sha256).strip()[:12]
        save_plan(root, plan)

    ev = rt.append_event(
        "ORIGIN_AMENDED_DELTA_REPLAN",
        brick_id="GLOBAL",
        payload={
            "changed_bricks": sorted(seeds),
            "invalidated_bricks": sorted(invalidated),
            "preserved_bricks": sorted(preserved),
            "reason": reason,
            "new_origin_sha256": plan.get("origin_sha256", ""),
        },
    )
    return {
        "changed_bricks": sorted(seeds),
        "invalidated_bricks": sorted(invalidated),
        "preserved_bricks": sorted(preserved),
        "origin_sha256": plan.get("origin_sha256", ""),
        "event_seq": ev["seq"],
    }


def build_partial_delivery_report(
    project_root: str,
    reason: str = "BUDGET_EXHAUSTED",
    plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Graceful degradation: seal a clean partial delivery separating verified bricks from blocked ones."""
    root = os.path.abspath(project_root)
    rt = LedgerRuntime(root, auto_reconcile=False)
    chain_ok, chain_count, chain_reason = rt.verify_chain()
    plan_obj = plan or load_plan(root)
    sched = evaluate_schedule(root, plan=plan_obj, prune_cached=True)
    eff = sched["effective_states"]

    verified_deliverable: list[str] = []
    isolated_incomplete: list[str] = []
    for b in plan_obj.get("bricks") or []:
        bid = str(b.get("id", ""))
        st = eff.get(bid, "READY")
        if st in ("COMMITTED", "COMPLETED", "SKIPPED_CACHED"):
            verified_deliverable.append(bid)
        else:
            isolated_incomplete.append(bid)

    report_path = os.path.join(root, ".b2b", "PARTIAL_DELIVERY.md")
    lines = [
        f"# B2B Partial Delivery Report ({plan_obj.get('project_name', os.path.basename(root))})",
        "",
        f"- **Reason**: `{reason}`",
        f"- **Ledger Integrity**: `chain_ok={chain_ok}` ({chain_count} events)",
        f"- **Verified & Shippable Bricks ({len(verified_deliverable)})**: {', '.join(verified_deliverable) or 'NONE'}",
        f"- **Isolated Incomplete / Blocked Bricks ({len(isolated_incomplete)})**: {', '.join(isolated_incomplete) or 'NONE'}",
        "",
        "## Resume Command",
        "```bash",
        "python3 runtime/b2b_runtime.py plan-next --root .",
        "```",
    ]
    tmp = f"{report_path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    win_safe_replace(tmp, report_path)

    ev = rt.append_event(
        "PARTIAL_DELIVERY_SEALED",
        brick_id="GLOBAL",
        payload={
            "reason": reason,
            "verified_deliverable_bricks": verified_deliverable,
            "isolated_incomplete_bricks": isolated_incomplete,
            "chain_ok": chain_ok,
        },
    )
    return {
        "reason": reason,
        "chain_ok": chain_ok,
        "chain_reason": chain_reason,
        "verified_deliverable_bricks": verified_deliverable,
        "isolated_incomplete_bricks": isolated_incomplete,
        "report_path": report_path,
        "event_seq": ev["seq"],
    }


def audit_goal_horizon(
    project_root: str,
    *,
    plan: dict[str, Any] | None = None,
    threshold: float = 0.80,
    core_dim_min_weight: float = 0.20,
    count_planned: bool = False,
    max_extensions: int = 2,
    no_progress_window: int = 3,
    record_event: bool = True,
) -> dict[str, Any]:
    """Audit weighted goal coverage, detect premature victory & no-progress stalls, and propose extensions."""
    root = os.path.abspath(project_root)
    plan_obj = load_plan(root, plan=plan)
    sched = evaluate_schedule(root, plan=plan_obj, prune_cached=True)
    origin_w = parse_origin_goal_weights(os.path.join(root, ".b2b", "B2B_ORIGIN.md"))

    cov = evaluate_goal_coverage(
        plan_obj,
        sched["effective_states"],
        threshold=threshold,
        core_dim_min_weight=core_dim_min_weight,
        origin_weights=origin_w,
        count_planned=count_planned,
    )
    proposal = propose_horizon_extension(
        plan_obj,
        cov,
        max_extensions=max_extensions,
    )
    events = _read_events(os.path.join(root, ".b2b", "events.jsonl"))
    np_rep = detect_no_progress(events, window=no_progress_window)

    eff_vals = set(sched["effective_states"].values())
    all_done = bool(sched["effective_states"]) and eff_vals.issubset(_DONE_STATES | {"SKIPPED_NOT_NEEDED"})
    premature_blocked = all_done and cov["status"] == "HORIZON_INSUFFICIENT"

    if np_rep["stalled"]:
        verdict = "NO_PROGRESS_HALT"
    else:
        verdict = cov["status"]

    event_seq = None
    if record_event:
        rt = LedgerRuntime(root)
        ev = rt.append_event(
            "GOAL_COVERAGE_AUDITED",
            brick_id="GLOBAL",
            payload={
                "verdict": verdict,
                "weighted_coverage": cov["weighted_coverage"],
                "sufficient": cov["sufficient"],
                "premature_victory_blocked": premature_blocked,
                "zero_coverage_core_dims": cov["zero_coverage_core_dims"],
                "stalled": np_rep["stalled"],
            },
        )
        event_seq = ev["seq"]

    return {
        "schema_version": "3.1",
        "verdict": verdict,
        "all_bricks_done": all_done,
        "premature_victory_blocked": premature_blocked,
        "coverage": cov,
        "extension_proposal": proposal,
        "no_progress": np_rep,
        "event_seq": event_seq,
    }


def extend_horizon(
    project_root: str,
    *,
    new_bricks: list[dict[str, Any]] | None = None,
    approved: bool = False,
    max_extensions: int = 2,
    threshold: float = 0.80,
    core_dim_min_weight: float = 0.20,
    plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extend plan.json horizon under EXTEND_HORIZON_GATE human approval and anti-scope-creep checks."""
    root = os.path.abspath(project_root)
    plan_obj = load_plan(root, plan=plan)
    audit = audit_goal_horizon(
        root,
        plan=plan_obj,
        threshold=threshold,
        core_dim_min_weight=core_dim_min_weight,
        max_extensions=max_extensions,
        record_event=False,
    )
    proposal = audit["extension_proposal"]
    ext_used = int(plan_obj.get("horizon_extensions_used", 0) or 0)

    if ext_used >= int(max_extensions):
        return {
            "schema_version": "3.1",
            "extended": False,
            "gate_status": "EXTEND_HORIZON_GATE_EXHAUSTED",
            "requires_human_approval": True,
            "extensions_used": ext_used,
            "max_extensions": int(max_extensions),
            "added_brick_ids": [],
            "reason": proposal.get("reason") or "max_extensions limit reached",
        }

    candidates = list(new_bricks) if new_bricks is not None else list(proposal.get("proposed_bricks") or [])
    if not candidates:
        return {
            "schema_version": "3.1",
            "extended": False,
            "gate_status": "NOT_NEEDED",
            "requires_human_approval": False,
            "extensions_used": ext_used,
            "max_extensions": int(max_extensions),
            "added_brick_ids": [],
        }

    # Anti-scope-creep validation: every added brick must hit an existing GOAL_WEIGHTS dimension
    allowed_dims = set((audit["coverage"].get("goal_weights") or {}).keys())
    if allowed_dims:
        for b in candidates:
            raw_d = b.get("goal_dims")
            dims = list(raw_d.keys()) if isinstance(raw_d, dict) else list(raw_d or [])
            if not dims:
                raise ValueError(f"Extension brick '{b.get('id')}' must declare goal_dims targeting GOAL_WEIGHTS")
            unknown_dims = [d for d in dims if d not in allowed_dims]
            if unknown_dims:
                raise ValueError(
                    f"Anti-scope-creep violation on brick '{b.get('id')}': unknown goal_dims {unknown_dims}"
                )

    if not approved:
        return {
            "schema_version": "3.1",
            "extended": False,
            "gate_status": "EXTEND_HORIZON_GATE_REQUIRED",
            "requires_human_approval": True,
            "extensions_used": ext_used,
            "max_extensions": int(max_extensions),
            "proposed_bricks": candidates,
            "added_brick_ids": [],
        }

    updated_bricks = list(plan_obj.get("bricks") or []) + candidates
    _validate_dag(updated_bricks)
    new_plan = dict(plan_obj)
    new_plan["bricks"] = updated_bricks
    new_plan["horizon_extensions_used"] = ext_used + 1
    plan_path = save_plan(root, new_plan)

    added_ids = [str(b["id"]) for b in candidates]
    rt = LedgerRuntime(root)
    ev = rt.append_event(
        "HORIZON_EXTENDED",
        brick_id="GLOBAL",
        payload={
            "added_brick_ids": added_ids,
            "extensions_used": new_plan["horizon_extensions_used"],
            "max_extensions": int(max_extensions),
        },
    )
    return {
        "schema_version": "3.1",
        "extended": True,
        "gate_status": "EXTENDED",
        "requires_human_approval": False,
        "extensions_used": new_plan["horizon_extensions_used"],
        "max_extensions": int(max_extensions),
        "added_brick_ids": added_ids,
        "plan_path": plan_path,
        "event_seq": ev["seq"],
    }


def verify_with_referee(
    project_root: str,
    brick_id: str,
    *,
    generator_id: str = "",
    evaluator_id: str = "",
    mechanical_receipt: dict[str, Any] | None = None,
    red_findings: list[dict[str, Any]] | None = None,
    slow_loop_target: str | None = None,
    slow_loop_approved: bool = False,
    record_event: bool = True,
) -> dict[str, Any]:
    """Run Blue-Red-Mechanical Referee + Fast/Slow Dual-Loop gate and audit to ledger."""
    res = evaluate_fast_slow_and_referee(
        brick_id,
        generator_id=generator_id,
        evaluator_id=evaluator_id,
        mechanical_receipt=mechanical_receipt,
        red_findings=red_findings,
        slow_loop_target=slow_loop_target,
        slow_loop_approved=slow_loop_approved,
    )
    if record_event:
        rt = LedgerRuntime(os.path.abspath(project_root))
        ev = rt.append_event(
            "REFEREE_EVALUATED",
            brick_id=brick_id,
            payload={
                "verdict": res["verdict"],
                "approved": res["approved"],
                "reasons": res["reasons"],
                "red_team_score": res["red_team_score"],
                "slow_loop_target": res["slow_loop_target"],
            },
        )
        res["event_seq"] = ev["seq"]
    return res
