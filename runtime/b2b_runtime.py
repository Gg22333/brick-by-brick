import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger_runtime import LedgerRuntime
from verify_gate import verify_brick
from recovery_engine import recover_project, save_brick_checkpoint
from context_gateway import build_handoff_package
from scheduler import (
    audit_goal_horizon,
    build_partial_delivery_report,
    claim_brick,
    delta_replan_on_amend,
    evaluate_meta_lineage,
    extend_horizon,
    merge_wave,
    plan_next,
    project_state_markdown,
    replan_split_brick,
)
from io_chunker import (
    check_budget_admission,
    commit_chunk_output,
    next_chunk,
    reduce_outputs,
    slice_input,
)
from memory_engine import StdlibMemoryBackend
from memory_separation import (
    GlobalMemoryStore,
    MemoryGateway,
    MemoryVerificationAuthority,
    TaskMemoryPolicy,
    TaskWorkspace,
)
from snapshot_backend import get_snapshot_backend
from open_archive import export_open_archive, import_open_archive, inspect_open_archive
from host_adapters import generate_host_adapters, list_supported_hosts
from replay_engine import compare_replay_with_state, export_replay_report, replay_ledger
from recipes import apply_recipe, list_recipes
from profile_config import load_profile_config
from project_init import adopt_project, emit_agents_md, init_project
from dashboard_export import export_dashboard
from field_report import export_field_report
from verify_integrity import register_acceptance_contract, evaluate_verification_integrity
from independent_review import build_review_packet, record_independent_review, record_risk_acceptance, evaluate_review_gate
from update_check import DEFAULT_MANIFEST_URL, _fetch_manifest_url, check_for_updates, is_network_disabled, set_auto_update_enabled
from safe_download import download_verified_artifact
from skill_audit import audit_environment_and_skills
from control_panel import run_control_panel
from charter_bundle import (
    enforce_charter_gates,
    issue_implementation_charter,
    submit_execution_plan,
    submit_project_plan,
)


def main():
    p = argparse.ArgumentParser(prog="b2b_runtime")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("root")
    p_init.add_argument("--name", default=None)
    p_init.add_argument("--mode", choices=["single", "wave"], default="single")
    p_init.add_argument("--install-hooks", action="store_true")
    p_init.add_argument("--force", action="store_true")
    p_init.add_argument("--profile", choices=["lite", "standard", "pro"], default="lite")
    p_init.add_argument("--emit-agents-md", action="store_true")

    p_adopt = sub.add_parser("adopt", help="Mid-flight takeover for an existing workspace")
    p_adopt.add_argument("--root", required=True)
    p_adopt.add_argument("--name", default=None)
    p_adopt.add_argument("--goal", default="")
    p_adopt.add_argument("--mode", choices=["single", "wave"], default="single")
    p_adopt.add_argument("--profile", choices=["lite", "standard", "pro"], default="lite")
    p_adopt.add_argument("--emit-agents-md", action="store_true")
    p_adopt.add_argument("--force", action="store_true")

    p_delta = sub.add_parser("delta-replan", help="Selective DAG invalidation after ORIGIN amend")
    p_delta.add_argument("--root", required=True)
    p_delta.add_argument("--changed", nargs="+", required=True)
    p_delta.add_argument("--reason", default="")
    p_delta.add_argument("--origin-sha256", default=None)

    p_agents = sub.add_parser("emit-agents-md", help="Generate cross-host AGENTS.md")
    p_agents.add_argument("--root", required=True)
    p_agents.add_argument("--name", default=None)
    p_agents.add_argument("--profile", choices=["lite", "standard", "pro"], default="lite")
    p_agents.add_argument("--force", action="store_true")

    p_prof = sub.add_parser("profile-config", help="Show active Lite/Standard/Pro profile config")
    p_prof.add_argument("--root", required=True)

    p_mw = sub.add_parser("mem-write", help="Mode C: write bi-temporal fact with 3-tier epistemic gate")
    p_mw.add_argument("--root", required=True)
    p_mw.add_argument("--subject", required=True)
    p_mw.add_argument("--predicate", required=True)
    p_mw.add_argument("--value", required=True)
    p_mw.add_argument("--tier", choices=["CONFIRMED", "INFERRED", "HYPOTHETICAL"], default="CONFIRMED")
    p_mw.add_argument("--turn", type=int, default=0)
    p_mw.add_argument("--keywords", nargs="*", default=[])
    p_mw.add_argument("--inclusion-group", default=None)

    p_mc = sub.add_parser("mem-confirm", help="Mode C: promote INFERRED fact to CONFIRMED")
    p_mc.add_argument("--root", required=True)
    p_mc.add_argument("--fact-id", required=True)
    p_mc.add_argument("--turn", type=int, default=0)

    p_mr = sub.add_parser("mem-retrieve", help="Mode C: zero-embedding BM25+alias+1-hop memory retrieval")
    p_mr.add_argument("--root", required=True)
    p_mr.add_argument("--messages", nargs="+", required=True)
    p_mr.add_argument("--scan-depth", type=int, default=3)
    p_mr.add_argument("--max-items", type=int, default=5)
    p_mr.add_argument("--max-chars", type=int, default=1500)

    p_mt = sub.add_parser("mem-thread", help="Mode C: push or pop conversation thread stack")
    p_mt.add_argument("--root", required=True)
    p_mt.add_argument("--action", choices=["push", "pop", "show"], required=True)
    p_mt.add_argument("--topic", default="")
    p_mt.add_argument("--anchor", default="")
    p_mt.add_argument("--turn", type=int, default=0)

    p_ml = sub.add_parser("mem-lesson", help="Mode C: record cross-task lesson to .b2b/lessons.md")
    p_ml.add_argument("--root", required=True)
    p_ml.add_argument("--rule", required=True)
    p_ml.add_argument("--context", default="")
    p_ml.add_argument("--tags", nargs="*", default=[])

    p_ma = sub.add_parser("mem-anchor", help="Mode C: render deterministic near-end re-anchor block")
    p_ma.add_argument("--root", required=True)
    p_ma.add_argument("--messages", nargs="+", required=True)
    p_ma.add_argument("--turn", type=int, default=0)
    p_ma.add_argument("--interval", type=int, default=8)
    p_ma.add_argument("--correction", action="store_true")
    p_ma.add_argument("--post-compaction", action="store_true")

    p_sc = sub.add_parser("snapshot-create", help="Create optimistic rollback snapshot capsule")
    p_sc.add_argument("--root", required=True)
    p_sc.add_argument("--label", default="manual")
    p_sc.add_argument("--heavy", action="store_true")

    p_sr = sub.add_parser("snapshot-restore", help="Restore workspace from rollback snapshot capsule")
    p_sr.add_argument("--root", required=True)
    p_sr.add_argument("--snapshot-id", required=True)

    p_ae = sub.add_parser("archive-export", help="Export portable v3.0 Open Archive (.b2b-archive.zip)")
    p_ae.add_argument("--root", default=".")
    p_ae.add_argument("--output", default=None)
    p_ae.add_argument("--source-host", default="generic")
    p_ae.add_argument("--no-redact", action="store_true")
    p_ae.add_argument("--include-release", action="store_true")

    p_ai = sub.add_parser("archive-import", help="Import & verify portable v3.0 Open Archive")
    p_ai.add_argument("--archive", required=True)
    p_ai.add_argument("--root", default=".")
    p_ai.add_argument("--target-host", default="generic")

    p_eh = sub.add_parser("emit-hosts", help="Generate multi-host adapter configs")
    p_eh.add_argument("--root", default=".")
    p_eh.add_argument("--hosts", default="all")
    p_eh.add_argument("--project-name", default=None)
    p_eh.add_argument("--profile", default="standard")
    p_eh.add_argument("--dry-run", action="store_true")

    p_rp = sub.add_parser("replay", help="Offline deterministic ledger replay")
    p_rp.add_argument("--root", default=".")
    p_rp.add_argument("--up-to-seq", type=int, default=None)
    p_rp.add_argument("--write-report", action="store_true")
    p_rp.add_argument("--compare-live", action="store_true", help="Check existing SQLite projection without repairing it")

    sub.add_parser("recipe-list", help="List available scenario recipes")

    p_ra = sub.add_parser("recipe-apply", help="Apply a scenario recipe to initialize workspace")
    p_ra.add_argument("--root", default=".")
    p_ra.add_argument("--recipe", required=True)
    p_ra.add_argument("--project-name", default=None)
    p_ra.add_argument("--overwrite", action="store_true")

    p_pd = sub.add_parser("partial-delivery", help="Seal graceful degradation partial delivery report")
    p_pd.add_argument("--root", required=True)
    p_pd.add_argument("--reason", default="BUDGET_EXHAUSTED")

    p_ev = sub.add_parser("event")
    p_ev.add_argument("root")
    p_ev.add_argument("--type", required=True)
    p_ev.add_argument("--brick", default="T01")
    p_ev.add_argument("--from-state", default="")
    p_ev.add_argument("--to-state", default="")
    p_ev.add_argument("--idempotency-key", default=None)

    p_tr = sub.add_parser("transition")
    p_tr.add_argument("root")
    p_tr.add_argument("--brick", required=True)
    p_tr.add_argument("--from-state", required=True)
    p_tr.add_argument("--to-state", required=True)
    p_tr.add_argument("--idempotency-key", default=None)
    p_tr.add_argument("--interrupt-before", nargs="*", default=None)
    p_tr.add_argument("--max-lines-changed", type=int, default=None)
    p_tr.add_argument("--block-deletions", action="store_true")
    p_tr.add_argument("--protected-prefixes", nargs="*", default=None)
    p_tr.add_argument("--change-stats-json", default=None)
    p_tr.add_argument("--approved", action="store_true")

    p_rb = sub.add_parser("rebuild")
    p_rb.add_argument("root")

    p_vf = sub.add_parser("verify")
    p_vf.add_argument("root")
    p_vf.add_argument("--brick", required=True)
    p_vf.add_argument("--files", nargs="+", required=True)
    p_vf.add_argument("--forbid-regex", default=None)
    p_vf.add_argument("--check-cmd", default=None)
    p_vf.add_argument("--allow-shell", action="store_true")
    p_vf.add_argument("--origin-sha256", default=None)
    p_vf.add_argument("--no-cache", action="store_true")
    p_vf.add_argument("--strict-review", action="store_true")
    p_vf.add_argument("--strict-integrity", action="store_true")
    p_vf.add_argument("--no-enforce-charter", action="store_true", help="Legacy option. Active charters still require enforcement.")
    p_vf.add_argument("--charter-turn-id", type=int)
    p_vf.add_argument("--no-risk-acceptance", action="store_true")
    p_vf.add_argument("--completed-check", action="append", default=[])
    p_vf.add_argument("--owned-paths", nargs="*", default=None)
    p_vf.add_argument("--protected-hashes-json", default=None)
    p_vf.add_argument("--external-verifiers-json", default=None)

    p_cp = sub.add_parser("checkpoint")
    p_cp.add_argument("root")
    p_cp.add_argument("--brick", required=True)

    p_rc = sub.add_parser("recover")
    p_rc.add_argument("root")
    p_rc.add_argument("--origin-sha256", default=None)
    p_rc.add_argument("--apply-rollback", action="store_true")
    p_rc.add_argument("--target-brick", default=None)

    p_ho = sub.add_parser("handoff")
    p_ho.add_argument("root")
    p_ho.add_argument("--next-brick", required=True)
    p_ho.add_argument("--deps", nargs="*", default=None)
    p_ho.add_argument("--max-chars", type=int, default=4000)
    p_ho.add_argument("--memory-root", default=None)
    p_ho.add_argument("--task-id", default=None)
    p_ho.add_argument("--memory-namespace", default="global")
    p_ho.add_argument("--task-token", default=None)

    p_pn = sub.add_parser("plan-next")
    p_pn.add_argument("root")
    p_pn.add_argument("--mode", choices=["single", "wave"], default=None)
    p_pn.add_argument("--max-parallel", type=int, default=None)
    p_pn.add_argument("--auto-handoff", action="store_true")
    p_pn.add_argument("--no-prune-cached", action="store_true")
    p_pn.add_argument("--no-adaptive", action="store_true", help="Disable adaptive horizon/no-progress checks")
    p_pn.add_argument("--memory-root", default=None)
    p_pn.add_argument("--task-id", default=None)
    p_pn.add_argument("--task-token", default=None)
    p_pn.add_argument("--memory-namespace", default="global")

    p_ga = sub.add_parser("goal-audit", help="v3.1.0: audit GOAL_WEIGHTS coverage & no-progress status")
    p_ga.add_argument("--root", required=True)
    p_ga.add_argument("--threshold", type=float, default=0.80)
    p_ga.add_argument("--core-min-weight", type=float, default=0.20)
    p_ga.add_argument("--count-planned", action="store_true")
    p_ga.add_argument("--max-extensions", type=int, default=2)
    p_ga.add_argument("--no-progress-window", type=int, default=3)
    p_ga.add_argument("--no-record-event", action="store_true")

    p_eh = sub.add_parser("extend-horizon", help="v3.1.0: extend plan horizon under EXTEND_HORIZON_GATE")
    p_eh.add_argument("--root", required=True)
    p_eh.add_argument("--bricks-json", default=None)
    p_eh.add_argument("--approved", action="store_true")
    p_eh.add_argument("--max-extensions", type=int, default=2)
    p_eh.add_argument("--threshold", type=float, default=0.80)

    p_sft = sub.add_parser("export-sft", help="v4.0.0: export verified, redacted, MinHash-deduplicated SFT JSONL")
    p_sft.add_argument("--root", default=".")
    p_sft.add_argument("--out", default="sft_dataset.jsonl", help="Output JSONL path")
    p_sft.add_argument("--format", choices=["json", "toon"], default="json", help="Output format")

    p_otel = sub.add_parser("export-otel", help="v4.0.0: export OpenTelemetry GenAI/MCP JSONL spans")
    p_otel.add_argument("--root", default=".")
    p_otel.add_argument("--out", default="otel_spans.jsonl", help="Output JSONL path")

    p_watch = sub.add_parser("watch", help="v4.0.0: start local read-only SSE observability server")
    p_watch.add_argument("--root", default=".")
    p_watch.add_argument("--host", default="127.0.0.1")
    p_watch.add_argument("--port", type=int, default=8765)

    p_bm = sub.add_parser("benchmark", help="v3.3.0: run 4D reproducible benchmark & ablation suite")
    p_bm.add_argument("--out-dir", default=None)
    p_bm.add_argument("--json", action="store_true", dest="as_json")

    p_cl = sub.add_parser("claim")
    p_cl.add_argument("root")
    p_cl.add_argument("--brick", required=True)
    p_cl.add_argument("--worker", required=True)
    p_cl.add_argument("--ttl-sec", type=int, default=1800)

    p_mw = sub.add_parser("merge-wave")
    p_mw.add_argument("root")
    p_mw.add_argument("--wave-id", required=True)
    p_mw.add_argument("--bricks", nargs="+", required=True)
    p_mw.add_argument("--integration-cmd", default=None)
    p_mw.add_argument("--allow-shell", action="store_true")
    p_mw.add_argument("--origin-sha256", default=None)
    p_mw.add_argument("--rollback-to", default=None)
    p_mw.add_argument("--pre-end-check", action="store_true")

    p_rp = sub.add_parser("replan-split")
    p_rp.add_argument("root")
    p_rp.add_argument("--brick", required=True)
    p_rp.add_argument("--sub-bricks-json", required=True)

    p_ml = sub.add_parser("meta-lineage")
    p_ml.add_argument("root")
    p_ml.add_argument("--upstream-hashes-json", required=True)

    p_ps = sub.add_parser("project-state")
    p_ps.add_argument("root")

    p_db = sub.add_parser("export-dashboard")
    p_db.add_argument("root")
    p_db.add_argument("--output", default=None)
    p_db.add_argument("--title", default=None)

    p_fr = sub.add_parser("export-report", help="Export redacted allowlist-only B2B_FIELD_REPORT.md")
    p_fr.add_argument("root")
    p_fr.add_argument("--output", default=None)
    p_fr.add_argument("--category", default=None)
    p_fr.add_argument("--extended", action="store_true")

    p_lc = sub.add_parser("lock-contract", help="R02: Lock protected test/verification files into acceptance_contract.json")
    p_lc.add_argument("root")
    p_lc.add_argument("--files", nargs="+", required=True)
    p_lc.add_argument("--required-checks", nargs="*", default=[])

    p_vi = sub.add_parser("verify-integrity", help="R02: Evaluate acceptance contract & AST review signals")
    p_vi.add_argument("root")
    p_vi.add_argument("--completed-checks", nargs="*", default=[])
    p_vi.add_argument("--authorized-amendment", action="store_true")
    p_vi.add_argument("--strict", action="store_true")

    p_rr = sub.add_parser("review-record", help="R03: Record an independent review verdict")
    p_rr.add_argument("root")
    p_rr.add_argument("--brick", required=True)
    p_rr.add_argument("--artifact-sha", required=True)
    p_rr.add_argument("--source", required=True)
    p_rr.add_argument("--verdict", required=True)
    p_rr.add_argument("--verified", action="store_true")

    p_rg = sub.add_parser("review-gate", help="R03: Evaluate independent review gate for a brick")
    p_rg.add_argument("root")
    p_rg.add_argument("--brick", required=True)
    p_rg.add_argument("--artifact-sha", required=True)
    p_rg.add_argument("--strict", action="store_true")

    p_cu = sub.add_parser("check-update", help="R04: Check for newer brick-by-brick versions (read-only)")
    p_cu.add_argument("--include-prerelease", action="store_true")
    p_cu.add_argument("--no-cache", action="store_true")
    p_cu.add_argument("--disable", action="store_true", help="Disable automatic passive update checks")
    p_cu.add_argument("--enable", action="store_true", help="Re-enable automatic passive update checks")

    p_du = sub.add_parser("download-update", help="R05: Download and SHA-256 verify a single release artifact (never unpacks or overwrites)")
    p_du.add_argument("--tier", choices=["plugin", "skill", "runtime"], required=True)
    p_du.add_argument("--dest", required=True)
    p_du.add_argument("--version", default=None)
    p_du.add_argument("--manifest-file", default=None)
    p_du.add_argument("--root", default=None)

    p_ae = sub.add_parser("audit-env", help="Read-only environment health & external skill compatibility/security audit")
    p_ae.add_argument("root", nargs="?", default=".")
    p_ae.add_argument("--skills-dir", action="append", default=None, help="Explicit skill directory to scan (repeatable)")

    p_pn = sub.add_parser("panel", help="Launch local-only 127.0.0.1 interactive web control panel")
    p_pn.add_argument("root", nargs="?", default=".")
    p_pn.add_argument("--port", type=int, default=0, help="Local TCP port (default: auto free port)")
    p_pn.add_argument("--skills-dir", action="append", default=None)
    p_pn.add_argument("--no-open", action="store_true", help="Do not auto-open system browser")

    p_cp = sub.add_parser("charter-project-plan", help="Stage 1 (Master): Submit Project Plan")
    p_cp.add_argument("root")
    p_cp.add_argument("--turn-id", type=int)
    p_cp.add_argument("--id", required=True)
    p_cp.add_argument("--orchestration-mode", choices=["multi_agent", "single_agent_multi_turn"], default="multi_agent")
    p_cp.add_argument("--master", required=True)
    p_cp.add_argument("--title", required=True)
    p_cp.add_argument("--objective", action="append", required=True)
    p_cp.add_argument("--non-negotiable", action="append", default=[])
    p_cp.add_argument("--risk", choices=["LOW", "MEDIUM", "HIGH"], default="MEDIUM")

    p_ce = sub.add_parser("charter-exec-plan", help="Stage 2 (Worker): Submit Execution Plan")
    p_ce.add_argument("root")
    p_ce.add_argument("--turn-id", type=int)
    p_ce.add_argument("--id", required=True)
    p_ce.add_argument("--worker", required=True)
    p_ce.add_argument("--step", action="append", required=True)
    p_ce.add_argument("--file", action="append", default=[])
    p_ce.add_argument("--check", action="append", default=[])
    p_ce.add_argument("--assumption", action="append", default=[])

    p_ci = sub.add_parser("charter-issue", help="Stage 3 (Master): Issue Implementation Charter & Seal Index Bundle")
    p_ci.add_argument("root")
    p_ci.add_argument("--turn-id", type=int)
    p_ci.add_argument("--id", required=True)
    p_ci.add_argument("--master", required=True)
    p_ci.add_argument("--step", action="append", required=True)
    p_ci.add_argument("--gates-json", required=True)
    p_ci.add_argument("--no-lock", action="store_true")

    p_cf = sub.add_parser("charter-enforce", help="Stage 4: Mechanically enforce sealed Charter Anti-Cheat Gates")
    p_cf.add_argument("root")
    p_cf.add_argument("--turn-id", type=int)
    p_cf.add_argument("--id", default=None)
    p_cf.add_argument("--changed", action="append", default=[])
    p_cf.add_argument("--check", action="append", default=[])
    p_cf.add_argument("--authorized-amendment", action="store_true")

    p_is = sub.add_parser("io-slice")
    p_is.add_argument("root")
    p_is.add_argument("--source", required=True)
    p_is.add_argument("--manifest", required=True)
    p_is.add_argument("--max-chars", type=int, default=8000)
    p_is.add_argument("--overlap", type=int, default=200)
    p_is.add_argument("--mode", choices=["auto", "text", "jsonl", "csv", "log"], default="auto")

    p_in = sub.add_parser("io-next")
    p_in.add_argument("root")
    p_in.add_argument("--manifest", required=True)

    p_ic = sub.add_parser("io-commit")
    p_ic.add_argument("root")
    p_ic.add_argument("--manifest", required=True)
    p_ic.add_argument("--chunk", required=True)
    p_ic.add_argument("--output-file", default=None)
    p_ic.add_argument("--output-text", default=None)
    p_ic.add_argument("--idempotency-key", default=None)

    p_ir = sub.add_parser("io-reduce")
    p_ir.add_argument("root")
    p_ir.add_argument("--manifest", required=True)
    p_ir.add_argument("--target", required=True)
    p_ir.add_argument("--separator", default="\n\n")

    p_bg = sub.add_parser("budget-check")
    p_bg.add_argument("root")
    p_bg.add_argument("--planned-bytes", type=int, default=0)
    p_bg.add_argument("--planned-retries", type=int, default=0)
    p_bg.add_argument("--max-bytes", type=int, default=200000)
    p_bg.add_argument("--max-retries", type=int, default=5)
    p_bg.add_argument("--planned-tokens", type=int, default=0)
    p_bg.add_argument("--max-tokens", type=int, default=None)
    p_bg.add_argument("--planned-cost-usd", type=float, default=0.0)
    p_bg.add_argument("--max-cost-usd", type=float, default=None)

    p_acl = sub.add_parser("memory-acl-set", help="v5.1.2 (Admin): persist server-side ACL policy in GlobalMemoryStore")
    p_acl.add_argument("--memory-root", required=True)
    p_acl.add_argument("--task-id", required=True)
    p_acl.add_argument("--read-ns", nargs="*", default=[])
    p_acl.add_argument("--write-ns", nargs="*", default=[])
    p_acl.add_argument("--allow-promote", action="store_true")
    p_acl.add_argument("--max-items", type=int, default=8)
    p_acl.add_argument("--max-chars", type=int, default=2400)

    p_ms = sub.add_parser("memory-stage", help="v5.1.2: stage an UNVERIFIED candidate into isolated TaskWorkspace")
    p_ms.add_argument("--tasks-root", required=True)
    p_ms.add_argument("--task-id", required=True)
    p_ms.add_argument("--subject", required=True)
    p_ms.add_argument("--predicate", required=True)
    p_ms.add_argument("--value", required=True)
    p_ms.add_argument("--namespace", default="global")
    p_ms.add_argument("--tier", choices=["CONFIRMED", "INFERRED", "HYPOTHETICAL"], default="INFERRED")
    p_ms.add_argument("--keywords", nargs="*", default=[])
    p_ms.add_argument("--tags", nargs="*", default=[])

    p_mv = sub.add_parser("memory-verify", help="v5.1.2: run independent Verify Gate & sign HMAC-SHA256 verification receipt")
    p_mv.add_argument("--memory-root", required=True)
    p_mv.add_argument("--tasks-root", required=True)
    p_mv.add_argument("--task-id", required=True)
    p_mv.add_argument("--candidate-id", required=True)
    p_mv.add_argument("--evidence-files", nargs="+", required=True)
    p_mv.add_argument("--brick", default="T01")
    p_mv.add_argument("--forbid-regex", default=None)
    p_mv.add_argument("--task-token", default=None)

    p_mp = sub.add_parser("memory-promote", help="v5.1.2: promote authority-verified candidates using server-side ACL")
    p_mp.add_argument("--memory-root", required=True)
    p_mp.add_argument("--tasks-root", required=True)
    p_mp.add_argument("--task-id", required=True)
    p_mp.add_argument("--task-token", default=None)

    p_mrd = sub.add_parser("memory-read", help="v5.1.2: read shared GlobalMemoryStore using server-side ACL")
    p_mrd.add_argument("--memory-root", required=True)
    p_mrd.add_argument("--task-id", required=True)
    p_mrd.add_argument("--namespace", default="global")
    p_mrd.add_argument("--messages", nargs="+", required=True)
    p_mrd.add_argument("--max-items", type=int, default=None)
    p_mrd.add_argument("--max-chars", type=int, default=None)
    p_mrd.add_argument("--task-token", default=None)

    p_mau = sub.add_parser("memory-audit", help="v5.1.2: recover WAL & verify 256-bit SHA-256 promotion audit chain")
    p_mau.add_argument("--memory-root", required=True)

    args = p.parse_args()
    if args.cmd == "init":
        rec = init_project(
            args.root,
            project_name=args.name,
            execution_mode=args.mode,
            install_hooks=args.install_hooks,
            force=args.force,
            profile=args.profile,
            emit_agents_md_flag=args.emit_agents_md,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "adopt":
        rec = adopt_project(
            args.root,
            project_name=args.name,
            goal_summary=args.goal,
            execution_mode=args.mode,
            profile=args.profile,
            emit_agents_md_flag=args.emit_agents_md,
            force=args.force,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "delta-replan":
        rec = delta_replan_on_amend(
            args.root,
            args.changed,
            reason=args.reason,
            new_origin_sha256=args.origin_sha256,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "emit-agents-md":
        rec = emit_agents_md(
            args.root,
            project_name=args.name,
            profile=args.profile,
            force=args.force,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "profile-config":
        rec = load_profile_config(args.root)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "mem-write":
        mem = StdlibMemoryBackend(args.root)
        rec = mem.write_fact(
            args.subject, args.predicate, args.value,
            tier=args.tier, source_turn=args.turn,
            keywords=args.keywords, inclusion_group=args.inclusion_group,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "mem-confirm":
        mem = StdlibMemoryBackend(args.root)
        rec = mem.confirm_fact(args.fact_id, source_turn=args.turn)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "mem-retrieve":
        mem = StdlibMemoryBackend(args.root)
        rec = mem.retrieve(args.messages, scan_depth=args.scan_depth, max_items=args.max_items, max_chars=args.max_chars)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "mem-thread":
        mem = StdlibMemoryBackend(args.root)
        if args.action == "push":
            rec = mem.push_thread(args.topic, anchor_summary=args.anchor, turn_num=args.turn)
        elif args.action == "pop":
            rec = mem.pop_thread()
        else:
            rec = mem.load_session_state()
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "mem-lesson":
        mem = StdlibMemoryBackend(args.root)
        rec = mem.record_lesson(args.rule, context=args.context, tags=args.tags)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "mem-anchor":
        mem = StdlibMemoryBackend(args.root)
        rec = mem.render_near_end_anchor(
            args.messages, turn_num=args.turn, reanchor_interval=args.interval,
            correction_detected=args.correction, post_compaction=args.post_compaction,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "snapshot-create":
        sb = get_snapshot_backend(args.root, prefer_heavy=args.heavy)
        print(json.dumps(sb.create_snapshot(args.label), ensure_ascii=False))
    elif args.cmd == "snapshot-restore":
        sb = get_snapshot_backend(args.root, prefer_heavy=False)
        print(json.dumps(sb.restore_snapshot(args.snapshot_id), ensure_ascii=False))
    elif args.cmd == "archive-export":
        rec = export_open_archive(
            args.root,
            args.output,
            source_host=args.source_host,
            redact=not args.no_redact,
            include_release=args.include_release,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "archive-import":
        rec = import_open_archive(args.archive, args.root, target_host=args.target_host)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "emit-hosts":
        hosts = [h.strip() for h in args.hosts.split(",") if h.strip()]
        rec = generate_host_adapters(
            args.root,
            hosts=hosts,
            project_name=args.project_name,
            profile=args.profile,
            dry_run=args.dry_run,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "replay":
        if args.compare_live and (args.write_report or args.up_to_seq is not None):
            p.error("--compare-live requires full replay without --write-report")
        if args.write_report:
            rec = export_replay_report(args.root, up_to_seq=args.up_to_seq)
        else:
            rec = replay_ledger(args.root, up_to_seq=args.up_to_seq)
        if args.compare_live:
            rec["projection_consistent"] = rec["chain_ok"] and LedgerRuntime(
                args.root, read_only=True).inspect_projection((rec["last_seq"], rec["last_event_hash"]))[0]
        print(json.dumps(rec, ensure_ascii=False))
        if not rec.get("chain_ok", True) or (args.compare_live and not rec["projection_consistent"]):
            sys.exit(2)
    elif args.cmd == "recipe-list":
        print(json.dumps(list_recipes(), ensure_ascii=False))
    elif args.cmd == "recipe-apply":
        rec = apply_recipe(
            args.root,
            args.recipe,
            project_name=args.project_name,
            overwrite=args.overwrite,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "partial-delivery":
        print(json.dumps(build_partial_delivery_report(args.root, reason=args.reason), ensure_ascii=False))
    elif args.cmd == "event":
        rt = LedgerRuntime(args.root)
        rec = rt.append_event(
            args.type,
            brick_id=args.brick,
            state_from=args.from_state,
            state_to=args.to_state,
            idempotency_key=args.idempotency_key,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "transition":
        rt = LedgerRuntime(args.root)
        gate_policy = {}
        if args.interrupt_before:
            gate_policy["interrupt_before"] = args.interrupt_before
        if args.max_lines_changed is not None:
            gate_policy["max_lines_changed"] = args.max_lines_changed
        if args.block_deletions:
            gate_policy["block_deletions"] = True
        if args.protected_prefixes:
            gate_policy["protected_prefixes"] = args.protected_prefixes
        change_stats = json.loads(args.change_stats_json) if args.change_stats_json else None
        rec = rt.transition(
            args.brick,
            args.from_state,
            args.to_state,
            idempotency_key=args.idempotency_key,
            gate_policy=gate_policy or None,
            approved=args.approved,
            change_stats=change_stats,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if rec.get("gate_paused"):
            sys.exit(3)
    elif args.cmd == "rebuild":
        rt = LedgerRuntime(args.root, auto_reconcile=False)
        n = rt.rebuild_projection()
        print(f"REBUILT_EVENTS={n}")
    elif args.cmd == "verify":
        protected = json.loads(args.protected_hashes_json) if args.protected_hashes_json else None
        ext_verifiers = json.loads(args.external_verifiers_json) if args.external_verifiers_json else None
        rec = verify_brick(
            args.root,
            args.brick,
            args.files,
            forbid_regex=args.forbid_regex,
            check_cmd=args.check_cmd,
            allow_shell=args.allow_shell,
            origin_sha256=args.origin_sha256,
            use_cache=not args.no_cache,
            force=args.no_cache,
            protected_hashes=protected,
            owned_paths=args.owned_paths,
            external_verifiers=ext_verifiers,
            completed_checks=args.completed_check or None,
            strict_integrity=args.strict_integrity,
            strict_review=args.strict_review,
            enforce_charter=not args.no_enforce_charter,
            charter_turn_id=args.charter_turn_id,
            allow_risk_acceptance=not args.no_risk_acceptance,
        )
        print(json.dumps(rec, ensure_ascii=False))
        sys.exit(0 if rec["commit_allowed"] else 2)
    elif args.cmd == "checkpoint":
        rec = save_brick_checkpoint(args.root, args.brick)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "recover":
        rec = recover_project(
            args.root,
            expected_origin_sha256=args.origin_sha256,
            apply_rollback=args.apply_rollback,
            target_brick=args.target_brick,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if rec.get("mode") == "FAIL_CLOSED_MANUAL_RECOVERY" or rec.get("rollback_error"):
            sys.exit(2)
    elif args.cmd == "handoff":
        rec = build_handoff_package(
            args.root,
            args.next_brick,
            dep_bricks=args.deps,
            max_chars=args.max_chars,
            memory_root=args.memory_root,
            task_id=args.task_id,
            memory_namespace=args.memory_namespace,
            task_token=args.task_token,
            require_task_token=bool(args.memory_root and args.task_id),
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "plan-next":
        rec = plan_next(
            args.root,
            mode=args.mode,
            max_parallel=args.max_parallel,
            auto_handoff=args.auto_handoff,
            prune_cached=not args.no_prune_cached,
            no_adaptive=args.no_adaptive,
            memory_root=args.memory_root,
            task_id=args.task_id,
            task_token=args.task_token,
            memory_namespace=args.memory_namespace,
            require_task_token=bool(args.memory_root and args.task_id),
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "goal-audit":
        rec = audit_goal_horizon(
            args.root,
            threshold=args.threshold,
            core_dim_min_weight=args.core_min_weight,
            count_planned=args.count_planned,
            max_extensions=args.max_extensions,
            no_progress_window=args.no_progress_window,
            record_event=not args.no_record_event,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if rec["verdict"] in ("HORIZON_INSUFFICIENT", "NO_PROGRESS_HALT"):
            sys.exit(7)
    elif args.cmd == "extend-horizon":
        bricks = json.loads(args.bricks_json) if args.bricks_json else None
        rec = extend_horizon(
            args.root,
            new_bricks=bricks,
            approved=args.approved,
            max_extensions=args.max_extensions,
            threshold=args.threshold,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if not rec["extended"]:
            sys.exit(3)
    elif args.cmd == "export-sft":
        from sft_exporter import export_sft_jsonl, format_toon
        rec = export_sft_jsonl(args.root, args.out)
        print(format_toon(rec) if args.format == "toon" else json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "export-otel":
        from watch_otel import export_otel_spans_jsonl
        rec = export_otel_spans_jsonl(args.root, args.out)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "watch":
        from watch_otel import create_watch_server
        srv = create_watch_server(args.root, host=args.host, port=args.port)
        print(json.dumps({"status": "listening", "url": f"http://{args.host}:{srv.server_address[1]}/events"}, ensure_ascii=False), flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
    elif args.cmd == "benchmark":
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        from benchmarks.run_suite import render_markdown_report, run_all_benchmarks
        rec = run_all_benchmarks(out_dir=args.out_dir)
        if args.as_json:
            print(json.dumps(rec, indent=2, ensure_ascii=False))
        else:
            print(render_markdown_report(rec))
        if not rec["all_passed"]:
            sys.exit(1)
    elif args.cmd == "claim":
        rec = claim_brick(
            args.root,
            args.brick,
            args.worker,
            ttl_sec=args.ttl_sec,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if not rec["granted"]:
            sys.exit(4)
    elif args.cmd == "merge-wave":
        rec = merge_wave(
            args.root,
            args.wave_id,
            args.bricks,
            integration_cmd=args.integration_cmd,
            allow_shell=args.allow_shell,
            origin_sha256=args.origin_sha256,
            rollback_to_brick=args.rollback_to,
            run_pre_end_check=args.pre_end_check,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if not rec["merged"]:
            sys.exit(6)
    elif args.cmd == "replan-split":
        rec = replan_split_brick(
            args.root,
            args.brick,
            json.loads(args.sub_bricks_json),
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "meta-lineage":
        rec = evaluate_meta_lineage(
            args.root,
            json.loads(args.upstream_hashes_json),
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "project-state":
        rec = project_state_markdown(args.root)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "export-dashboard":
        rec = export_dashboard(args.root, output_path=args.output, title=args.title)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "export-report":
        rec = export_field_report(args.root, output_path=args.output, task_category=args.category, extended=getattr(args, "extended", False))
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "lock-contract":
        rec = register_acceptance_contract(args.root, args.files, required_checks=args.required_checks)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "verify-integrity":
        rec = evaluate_verification_integrity(args.root, completed_checks=args.completed_checks, authorized_amendment=args.authorized_amendment, strict=args.strict)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "review-record":
        rec = record_independent_review(args.root, args.brick, args.artifact_sha, args.source, args.verdict, independence_verified=args.verified)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "review-gate":
        rec = evaluate_review_gate(args.root, args.brick, args.artifact_sha, strict=args.strict)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "check-update":
        if args.disable:
            rec = set_auto_update_enabled(False)
        elif args.enable:
            rec = set_auto_update_enabled(True)
        else:
            rec = check_for_updates(use_cache=not args.no_cache, include_prerelease=args.include_prerelease)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "download-update":
        if is_network_disabled():
            print(json.dumps({"ok": False, "error": "NETWORK_DISABLED"}))
            sys.exit(2)
        if args.manifest_file:
            with open(args.manifest_file, "r", encoding="utf-8") as mf:
                manifest = json.load(mf)
        else:
            manifest = _fetch_manifest_url(DEFAULT_MANIFEST_URL)
        rec = download_verified_artifact(
            manifest,
            tier=args.tier,
            dest_dir=args.dest,
            version=args.version,
            project_root=args.root,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "audit-env":
        rec = audit_environment_and_skills(args.root, skills_dirs=args.skills_dir)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "panel":
        sys.exit(run_control_panel(args.root, port=args.port, skills_dirs=args.skills_dir, open_browser=not args.no_open))
    elif args.cmd == "charter-project-plan":
        rec = submit_project_plan(args.root, args.id, args.master, args.title, args.objective, args.non_negotiable, risk_tier=args.risk, orchestration_mode=args.orchestration_mode, turn_id=args.turn_id)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "charter-exec-plan":
        rec = submit_execution_plan(args.root, args.id, args.worker, args.step, args.file, args.check, assumptions=args.assumption, turn_id=args.turn_id)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "charter-issue":
        rec = issue_implementation_charter(args.root, args.id, args.master, args.step, json.loads(args.gates_json), lock_protected_files=not args.no_lock, turn_id=args.turn_id)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "charter-enforce":
        rec = enforce_charter_gates(args.root, args.changed, completed_checks=args.check, charter_id=args.id, authorized_amendment=args.authorized_amendment, turn_id=args.turn_id)
        print(json.dumps(rec, ensure_ascii=False))
        if not rec["commit_allowed"]:
            sys.exit(2)
    elif args.cmd == "io-slice":
        rec = slice_input(
            args.root,
            args.source,
            args.manifest,
            max_chars=args.max_chars,
            overlap_chars=args.overlap,
            mode=args.mode,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "io-next":
        rec = next_chunk(args.root, args.manifest)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "io-commit":
        rec = commit_chunk_output(
            args.root,
            args.manifest,
            args.chunk,
            output_content=args.output_text,
            output_file=args.output_file,
            idempotency_key=args.idempotency_key,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "io-reduce":
        rec = reduce_outputs(
            args.root,
            args.manifest,
            args.target,
            separator=args.separator,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "budget-check":
        rec = check_budget_admission(
            args.root,
            planned_bytes=args.planned_bytes,
            planned_retries=args.planned_retries,
            max_bytes=args.max_bytes,
            max_retries=args.max_retries,
            planned_tokens=args.planned_tokens,
            max_tokens=args.max_tokens,
            planned_cost_usd=args.planned_cost_usd,
            max_cost_usd=args.max_cost_usd,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if not rec["admitted"]:
            sys.exit(5)
    elif args.cmd == "memory-acl-set":
        store = GlobalMemoryStore(args.memory_root)
        pol = TaskMemoryPolicy(
            task_id=args.task_id,
            read_namespaces=tuple(args.read_ns),
            write_namespaces=tuple(args.write_ns),
            can_promote=bool(args.allow_promote),
            max_retrieve_items=args.max_items,
            max_retrieve_chars=args.max_chars,
        )
        rec = store.save_acl_policy(pol)
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "memory-stage":
        tw = TaskWorkspace(args.tasks_root, args.task_id)
        rec = tw.stage_candidate(
            subject=args.subject,
            predicate=args.predicate,
            value=args.value,
            target_namespace=args.namespace,
            tier=args.tier,
            keywords=args.keywords,
            tags=args.tags,
        )
        print(json.dumps(rec, ensure_ascii=False))
    elif args.cmd == "memory-verify":
        store = GlobalMemoryStore(args.memory_root)
        auth = MemoryVerificationAuthority(store)
        tw = TaskWorkspace(args.tasks_root, args.task_id)
        rec = auth.verify_and_attest(
            tw,
            args.candidate_id,
            evidence_files=args.evidence_files,
            brick_id=args.brick,
            forbid_regex=args.forbid_regex,
            task_token=args.task_token,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if not rec.get("attested", False):
            sys.exit(9)
    elif args.cmd == "memory-promote":
        store = GlobalMemoryStore(args.memory_root)
        gw = MemoryGateway(store)
        tw = TaskWorkspace(args.tasks_root, args.task_id)
        rec = gw.promote_verified_candidates(tw, task_token=args.task_token)
        print(json.dumps(rec, ensure_ascii=False))
        if not rec.get("allowed", False):
            sys.exit(7)
    elif args.cmd == "memory-read":
        store = GlobalMemoryStore(args.memory_root)
        gw = MemoryGateway(store)
        rec = gw.read_for_task(
            args.task_id,
            namespace=args.namespace,
            recent_messages=args.messages,
            max_items=args.max_items,
            max_chars=args.max_chars,
        )
        print(json.dumps(rec, ensure_ascii=False))
        if not rec.get("allowed", False):
            sys.exit(7)
    elif args.cmd == "memory-audit":
        store = GlobalMemoryStore(args.memory_root)
        rec = store.audit_status()
        print(json.dumps(rec, ensure_ascii=False))
        if not rec["ok"]:
            sys.exit(8)

if __name__ == "__main__":
    main()
