#!/usr/bin/env python3
"""Zero-dependency Offline Single-File HTML Status Dashboard Exporter.

Reads .b2b/events.jsonl, .b2b/plan.json, and .b2b/evidence/ to generate a self-contained
HTML status dashboard (zero external CDNs, dark/light mode toggle, XSS-escaped).
"""

from __future__ import annotations

import html
import json
import os
import time
from typing import Any

from ledger_runtime import LedgerRuntime, win_safe_replace
from redaction import redact_text
from scheduler import evaluate_schedule, load_plan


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


def _collect_evidence_stats(root: str) -> dict[str, int]:
    ev_dir = os.path.join(root, ".b2b", "evidence")
    total = 0
    verified = 0
    cache_files = 0
    if os.path.isdir(ev_dir):
        for fn in os.listdir(ev_dir):
            if not fn.endswith(".json"):
                continue
            if fn.startswith("cache_"):
                cache_files += 1
                continue
            total += 1
            try:
                with open(os.path.join(ev_dir, fn), "r", encoding="utf-8") as f:
                    rec = json.load(f)
                if rec.get("verdict") == "VERIFIED":
                    verified += 1
            except Exception:
                pass
    return {"receipts": total, "verified": verified, "cache_entries": cache_files}


def export_dashboard(
    project_root: str,
    output_path: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """Generate a self-contained offline HTML dashboard from .b2b/ state."""
    root = os.path.abspath(project_root)
    rt = LedgerRuntime(root, auto_reconcile=False)
    chain_ok, chain_count, chain_reason = rt.verify_chain()
    events = _read_events(rt.events_path)
    ev_stats = _collect_evidence_stats(root)

    plan_obj: dict[str, Any] | None = None
    sched: dict[str, Any] | None = None
    try:
        plan_obj = load_plan(root)
        sched = evaluate_schedule(root, plan=plan_obj, prune_cached=True)
    except Exception:
        plan_obj = None
        sched = None

    # Aggregate cost_meta across events
    total_tokens = 0
    total_cost_usd = 0.0
    wave_merges = 0
    human_pauses = 0
    for ev in events:
        et = ev.get("event_type", "")
        if et == "WAVE_MERGED":
            wave_merges += 1
        elif et == "HUMAN_GATE_PAUSED":
            human_pauses += 1
        cm = (ev.get("payload") or {}).get("cost_meta") or {}
        if isinstance(cm, dict):
            total_tokens += int(cm.get("input_tokens", 0) or 0) + int(cm.get("output_tokens", 0) or 0)
            total_cost_usd += float(cm.get("cost_usd", 0.0) or 0.0)

    proj_title = title or (plan_obj.get("project_name") if plan_obj else os.path.basename(root)) or "brick-by-brick"
    safe_title = html.escape(redact_text(str(proj_title))[0])
    eff_states = sched["effective_states"] if sched else {}
    done_count = sum(1 for v in eff_states.values() if v in ("COMMITTED", "COMPLETED", "SKIPPED_CACHED"))
    ready_count = sum(1 for v in eff_states.values() if v == "READY")
    blocked_count = sum(1 for v in eff_states.values() if v in ("BLOCKED", "FAILED", "CASCADE_BLOCKED", "CIRCUIT_OPEN_BLOCKED"))
    cached_count = len(sched["cached_pruned"]) if sched else 0
    active_leases = sched["active_leases"] if sched else {}

    brick_cards_html: list[str] = []
    if plan_obj and plan_obj.get("bricks"):
        for b in plan_obj["bricks"]:
            bid = str(b.get("id", ""))
            st = eff_states.get(bid, "UNKNOWN")
            badge_cls = (
                "ok"
                if st in ("COMMITTED", "COMPLETED", "SKIPPED_CACHED")
                else "warn"
                if st in ("READY", "RUNNING", "WAITING_DEPS", "STANDBY_FALLBACK")
                else "err"
            )
            deps_txt = ", ".join(b.get("deps") or []) or "NONE"
            paths_txt = ", ".join(b.get("owned_paths") or []) or "*"
            brick_cards_html.append(
                f'<div class="card">'
                f'<div class="card-top"><strong>{html.escape(bid)}</strong>'
                f'<span class="badge {badge_cls}">{html.escape(st)}</span></div>'
                f'<div class="muted">{html.escape(redact_text(str(b.get("title", "")))[0])}</div>'
                f'<div class="meta">deps: <code>{html.escape(deps_txt)}</code></div>'
                f'<div class="meta">paths: <code>{html.escape(paths_txt)}</code></div>'
                f"</div>"
            )
    else:
        brick_cards_html.append('<div class="muted">No .b2b/plan.json found — showing ledger events only.</div>')

    lease_rows_html: list[str] = []
    for l_bid, lease in sorted(active_leases.items()):
        lease_rows_html.append(
            f"<tr><td>{html.escape(l_bid)}</td>"
            f"<td>{html.escape(str(lease.get('worker_id', '')))}</td>"
            f"<td><code>{html.escape(', '.join(lease.get('owned_paths') or []))}</code></td>"
            f"<td>{html.escape(str(lease.get('expires_at', '')))}</td></tr>"
        )
    if not lease_rows_html:
        lease_rows_html.append('<tr><td colspan="4" class="muted">No active TTL leases</td></tr>')

    event_rows_html: list[str] = []
    for ev in reversed(events[-40:]):
        st_trans = f"{ev.get('state_from', '')} -> {ev.get('state_to', '')}".strip(" ->")
        event_rows_html.append(
            f"<tr><td>#{int(ev.get('seq', 0))}</td>"
            f"<td><code>{html.escape(str(ev.get('event_type', '')))}</code></td>"
            f"<td>{html.escape(str(ev.get('brick_id', '')))}</td>"
            f"<td>{html.escape(st_trans or '-')}</td>"
            f"<td><code>{html.escape(str(ev.get('event_hash', ''))[:12])}</code></td></tr>"
        )
    if not event_rows_html:
        event_rows_html.append('<tr><td colspan="5" class="muted">No events recorded yet</td></tr>')

    generated_at = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe_title} — brick-by-brick Dashboard</title>
<style>
:root {{
  --bg: #f6f8fa; --fg: #1f2328; --card: #ffffff; --border: #d0d7de;
  --muted: #57606a; --ok: #1a7f37; --ok-bg: #dafbe1;
  --warn: #9a6700; --warn-bg: #fff8c5; --err: #cf222e; --err-bg: #ffebe9;
  --accent: #0969da;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --bg: #0d1117; --fg: #e6edf3; --card: #161b22; --border: #30363d;
    --muted: #8b949e; --ok: #3fb950; --ok-bg: #12261e;
    --warn: #d29922; --warn-bg: #272115; --err: #f85149; --err-bg: #2c1619;
    --accent: #58a6ff;
  }}
}}
:root[data-theme="dark"] {{
  --bg: #0d1117; --fg: #e6edf3; --card: #161b22; --border: #30363d;
  --muted: #8b949e; --ok: #3fb950; --ok-bg: #12261e;
  --warn: #d29922; --warn-bg: #272115; --err: #f85149; --err-bg: #2c1619;
  --accent: #58a6ff;
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--fg); line-height: 1.5; }}
.wrap {{ max-width: 1100px; margin: 0 auto; padding: 24px 16px 48px; }}
header {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 20px; }}
h1 {{ margin: 0; font-size: 1.4rem; }}
h2 {{ margin: 28px 0 12px; font-size: 1.05rem; border-bottom: 1px solid var(--border); padding-bottom: 6px; }}
.btn {{ border: 1px solid var(--border); background: var(--card); color: var(--fg); padding: 6px 12px; border-radius: 6px; cursor: pointer; font-size: 0.85rem; }}
.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }}
.kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; }}
.kpi .label {{ font-size: 0.78rem; color: var(--muted); }}
.kpi .val {{ font-size: 1.35rem; font-weight: 700; margin-top: 4px; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; }}
.card {{ background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; }}
.card-top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; }}
.badge {{ font-size: 0.72rem; font-weight: 600; padding: 2px 8px; border-radius: 999px; }}
.badge.ok {{ color: var(--ok); background: var(--ok-bg); }}
.badge.warn {{ color: var(--warn); background: var(--warn-bg); }}
.badge.err {{ color: var(--err); background: var(--err-bg); }}
.muted {{ color: var(--muted); font-size: 0.85rem; }}
.meta {{ font-size: 0.8rem; margin-top: 4px; word-break: break-word; }}
table {{ width: 100%; border-collapse: collapse; background: var(--card); border: 1px solid var(--border); border-radius: 8px; overflow: hidden; font-size: 0.85rem; }}
th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); }}
th {{ color: var(--muted); font-weight: 600; }}
code {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.82em; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{safe_title} <span class="badge {'ok' if chain_ok else 'err'}">{'CHAIN OK' if chain_ok else 'CHAIN CORRUPTED'}</span></h1>
      <div class="muted">brick-by-brick v2.6.0 Offline Dashboard · Generated {html.escape(generated_at)}</div>
    </div>
    <button class="btn" id="themeBtn" type="button">Toggle Theme</button>
  </header>

  <section class="kpis">
    <div class="kpi"><div class="label">Ledger Events</div><div class="val">{chain_count}</div></div>
    <div class="kpi"><div class="label">Bricks Done / Ready</div><div class="val">{done_count} / {ready_count}</div></div>
    <div class="kpi"><div class="label">Blocked / Cached</div><div class="val">{blocked_count} / {cached_count}</div></div>
    <div class="kpi"><div class="label">Wave Merges / Gates</div><div class="val">{wave_merges} / {human_pauses}</div></div>
    <div class="kpi"><div class="label">Cache Entries</div><div class="val">{ev_stats['cache_entries']}</div></div>
    <div class="kpi"><div class="label">Tokens / Cost (USD)</div><div class="val">{total_tokens} / ${total_cost_usd:.4f}</div></div>
  </section>

  <h2>DAG Bricks</h2>
  <section class="grid">{''.join(brick_cards_html)}</section>

  <h2>Active TTL Leases</h2>
  <table>
    <thead><tr><th>Brick</th><th>Worker</th><th>Owned Paths</th><th>Expires At</th></tr></thead>
    <tbody>{''.join(lease_rows_html)}</tbody>
  </table>

  <h2>Recent Ledger Events (Latest 40)</h2>
  <table>
    <thead><tr><th>Seq</th><th>Event</th><th>Brick</th><th>Transition</th><th>Hash</th></tr></thead>
    <tbody>{''.join(event_rows_html)}</tbody>
  </table>
</div>
<script>
(function () {{
  var root = document.documentElement;
  var btn = document.getElementById("themeBtn");
  btn.addEventListener("click", function () {{
    var cur = root.getAttribute("data-theme");
    if (!cur) {{
      cur = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }}
    root.setAttribute("data-theme", cur === "dark" ? "light" : "dark");
  }});
}})();
</script>
</body>
</html>
"""
    target = os.path.abspath(output_path) if output_path else os.path.join(root, ".b2b", "dashboard.html")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = f"{target}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    win_safe_replace(tmp, target)

    return {
        "dashboard_path": target,
        "chain_ok": chain_ok,
        "chain_reason": chain_reason,
        "event_count": chain_count,
        "done_count": done_count,
        "ready_count": ready_count,
        "blocked_count": blocked_count,
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost_usd, 6),
    }
