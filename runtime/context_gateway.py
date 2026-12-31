import hashlib
import json
import os
import re


def _clip(text, limit):
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    marker = "\n...[TRUNCATED_BY_GATEWAY]..."
    return text[:limit-len(marker)] + marker if limit >= len(marker) else text[:limit]


def _extract_md_section(md_text, heading):
    pattern = rf"^##\s+{re.escape(heading)}[^\n]*\n(.*?)(?=^##\s+|\Z)"
    m = re.search(pattern, md_text, flags=re.MULTILINE | re.DOTALL)
    return m.group(1).strip() if m else ""


def build_context_package(core_text, active_brick_text, dep_text="", ephemeral_text="", max_chars=8000):
    core_budget = int(max_chars * 0.20)
    active_budget = int(max_chars * 0.45)
    dep_budget = int(max_chars * 0.20)
    eph_budget = max(0, max_chars - core_budget - active_budget - dep_budget)

    eph_lines = ephemeral_text.splitlines()
    eph_tail = "\n".join(eph_lines[-30:])

    pkg = {
        "CORE": _clip(core_text, core_budget),
        "ACTIVE": _clip(active_brick_text, active_budget),
        "DEPENDENCY": _clip(dep_text, dep_budget),
        "EPHEMERAL": _clip(eph_tail, eph_budget),
    }
    return pkg


def build_handoff_package(
    project_root,
    next_brick_id,
    dep_bricks=None,
    max_chars=4000,
    *,
    memory_root=None,
    task_id=None,
    memory_namespace="global",
    memory_query=None,
    task_token=None,
    require_task_token=False,
):
    root = os.path.abspath(project_root)
    b2b = os.path.join(root, ".b2b")
    origin_path = os.path.join(b2b, "B2B_ORIGIN.md")
    state_path = os.path.join(b2b, "B2B_STATE.md")
    events_path = os.path.join(b2b, "events.jsonl")
    evidence_dir = os.path.join(b2b, "evidence")
    contexts_dir = os.path.join(b2b, "contexts")
    os.makedirs(contexts_dir, exist_ok=True)

    origin_parts = []
    if os.path.isfile(origin_path):
        with open(origin_path, "r", encoding="utf-8") as f:
            origin_txt = f.read()
        for sec in ("IMMUTABLE_ANCHORS", "STOP_CONDITIONS", "GATE_POLICY"):
            body = _extract_md_section(origin_txt, sec)
            if body:
                origin_parts.append(f"## {sec}\n{body}")
    origin_anchors = "\n\n".join(origin_parts)

    dead_ends = ""
    if os.path.isfile(state_path):
        with open(state_path, "r", encoding="utf-8") as f:
            state_txt = f.read()
        dead_ends = _extract_md_section(state_txt, "DEAD_ENDS")

    dep_filter = set(dep_bricks) if dep_bricks else None
    brick_latest = {}
    if os.path.isfile(events_path):
        with open(events_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                bid = rec.get("brick_id", "GLOBAL")
                if dep_filter is not None and bid not in dep_filter:
                    continue
                if dep_filter is None and bid == "GLOBAL":
                    continue
                entry = brick_latest.setdefault(bid, {"brick_id": bid, "state": "", "evidence_id": "", "files": []})
                if rec.get("state_to"):
                    entry["state"] = rec["state_to"]
                ev_id = rec.get("payload", {}).get("evidence_id")
                if ev_id:
                    entry["evidence_id"] = ev_id
                    ev_file = os.path.join(evidence_dir, f"{ev_id}.json")
                    if os.path.isfile(ev_file):
                        try:
                            with open(ev_file, "r", encoding="utf-8") as ef:
                                ev_rec = json.load(ef)
                            entry["files"] = sorted((ev_rec.get("file_hashes") or {}).keys())
                        except Exception:
                            pass

    dep_facts_list = [brick_latest[k] for k in sorted(brick_latest.keys())]
    dep_facts_str = json.dumps(dep_facts_list, ensure_ascii=False, indent=2)

    origin_budget = int(max_chars * 0.35)
    dep_budget = int(max_chars * 0.45)
    dead_budget = max(0, max_chars - origin_budget - dep_budget)

    handoff = {
        "next_brick_id": next_brick_id,
        "dep_bricks": sorted(dep_filter) if dep_filter is not None else sorted(brick_latest.keys()),
        "max_chars": max_chars,
        "ORIGIN_ANCHORS": _clip(origin_anchors, origin_budget),
        "DEP_FACTS": dep_facts_list,
        "DEP_FACTS_SUMMARY": _clip(dep_facts_str, dep_budget),
        "DEAD_ENDS": _clip(dead_ends, dead_budget),
    }
    if memory_root and task_id:
        from memory_separation import GlobalMemoryStore, MemoryGateway
        store = GlobalMemoryStore(memory_root)
        gw = MemoryGateway(store)
        q_msgs = list(memory_query) if memory_query else [str(next_brick_id), origin_anchors[:200] or "handoff"]
        mem_res = gw.read_for_task(
            task_id,
            namespace=memory_namespace,
            recent_messages=q_msgs,
            max_chars=max(0, int(max_chars * 0.25)),
            task_token=task_token,
            require_task_token=require_task_token,
        )
        handoff["SHARED_MEMORY"] = {
            "allowed": mem_res.get("allowed", False),
            "namespace": memory_namespace,
            "reason": mem_res.get("reason", "ok"),
            "items": mem_res.get("items", []),
        }

    safe_name = re.sub(r"[^A-Za-z0-9_-]", "_", str(next_brick_id))[:64] or "next"
    out_path = os.path.join(contexts_dir, f"handoff_{safe_name}.json")
    tmp_path = f"{out_path}.tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(handoff, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, out_path)
    handoff["handoff_path"] = out_path
    return handoff


def _digest_summary(label: str, text: str) -> str:
    h = hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:10]
    first_line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")[:80]
    return f"[COMPRESSED {label} sha256={h}] {first_line}"


def build_elastic_prefix_package(
    sink_origin_text: str,
    active_window_items: list[dict[str, str]] | None = None,
    heavy_hitters: list[dict[str, str]] | None = None,
    old_brick_summaries: list[dict[str, str]] | None = None,
    *,
    max_chars: int = 4000,
    sliding_window: int = 4,
    raw_context: bool = False,
) -> dict:
    """v3.4.0 Attention Sink + Sliding Window + Matryoshka Prefix-Nested Handoff.

    - `sink_origin_text` is ALWAYS anchored at prefix index 0 and never evicted.
    - `heavy_hitters` (core errors/contracts) receive priority over low-density logs.
    - `old_brick_summaries` compress to 1-line hash digests when budget is tight.
    - `raw_context=True` bypasses compression (Appendix B kill-switch).
    """
    active = list(active_window_items or [])
    hitters = list(heavy_hitters or [])
    older = list(old_brick_summaries or [])

    if raw_context:
        sections = [f"### [SINK:ORIGIN]\n{sink_origin_text}"]
        for it in hitters:
            sections.append(f"### [HEAVY:{it.get('id', 'H')}]\n{it.get('text', '')}")
        for it in active:
            sections.append(f"### [ACTIVE:{it.get('id', 'A')}]\n{it.get('text', '')}")
        for it in older:
            sections.append(f"### [OLD:{it.get('id', 'O')}]\n{it.get('text', '')}")
        raw_payload = "\n\n".join(sections)
        return {
            "schema_version": "3.4",
            "mode": "raw_bypass",
            "sink_preserved": True,
            "max_chars": max_chars,
            "total_chars": len(raw_payload),
            "compressed_count": 0,
            "nested_prefix_text": raw_payload,
        }

    # Attention Sink is immutable at prefix index 0
    sink_block = f"### [SINK:ORIGIN]\n{sink_origin_text}"
    parts = [sink_block]
    remaining = max(0, int(max_chars) - len(sink_block))
    compressed_count = 0

    # Priority 1: Heavy Hitters (high information density: active errors, semantic contracts)
    for it in hitters:
        block = f"### [HEAVY:{it.get('id', 'H')}]\n{it.get('text', '')}"
        if len(block) + 2 <= remaining:
            parts.append(block)
            remaining -= len(block) + 2
        else:
            comp = _digest_summary(f"HEAVY:{it.get('id', 'H')}", it.get("text", ""))
            if len(comp) + 2 <= remaining:
                parts.append(comp)
                remaining -= len(comp) + 2
                compressed_count += 1

    # Priority 2: Recent Sliding Window (last N active turns/bricks)
    recent = active[-max(1, int(sliding_window)) :] if active else []
    evicted_active = active[: max(0, len(active) - len(recent))]
    for it in recent:
        block = f"### [ACTIVE:{it.get('id', 'A')}]\n{it.get('text', '')}"
        if len(block) + 2 <= remaining:
            parts.append(block)
            remaining -= len(block) + 2
        else:
            comp = _digest_summary(f"ACTIVE:{it.get('id', 'A')}", it.get("text", ""))
            if len(comp) + 2 <= remaining:
                parts.append(comp)
                remaining -= len(comp) + 2
                compressed_count += 1

    # Priority 3: Older / evicted bricks compressed into 1-line hash digests
    for it in evicted_active + older:
        comp = _digest_summary(f"ARCHIVE:{it.get('id', 'O')}", it.get("text", ""))
        if len(comp) + 2 <= remaining:
            parts.append(comp)
            remaining -= len(comp) + 2
            compressed_count += 1

    nested_text = "\n\n".join(parts)
    return {
        "schema_version": "3.4",
        "mode": "elastic_prefix",
        "sink_preserved": nested_text.startswith(sink_block),
        "max_chars": int(max_chars),
        "total_chars": len(nested_text),
        "compressed_count": compressed_count,
        "nested_prefix_text": nested_text,
    }
