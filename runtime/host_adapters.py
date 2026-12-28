"""Multi-Host Adapter Generator for brick-by-brick v3.0.0.

Generates thin, idiomatic configuration & instruction files for major coding
agent hosts from a single zero-dependency core using idempotent marker blocks
so existing user customizations are always preserved.
"""

from __future__ import annotations

import json
import os
from typing import Any, Iterable

from ledger_runtime import win_safe_replace

MARKER_START = "<!-- B2B:HOST_ADAPTER:START -->"
MARKER_END = "<!-- B2B:HOST_ADAPTER:END -->"

SUPPORTED_HOSTS = (
    "agents_md",
    "claude_code",
    "cursor",
    "gemini_cli",
    "codex_cli",
    "copilot",
)


def list_supported_hosts() -> list[str]:
    return list(SUPPORTED_HOSTS)


def _core_rules_block(project_name: str, profile: str = "standard") -> str:
    return "\n".join(
        [
            MARKER_START,
            f"## brick-by-brick v3.0.0 Execution Kernel (`{project_name}` · profile=`{profile}`)",
            "",
            "1. **Read-Only Origin**: Never edit `B2B_ORIGIN.md` unless the user explicitly issues `[B2B:ORIGIN:AMEND]`.",
            "2. **Bounded Bricks**: Execute one scheduled brick at a time (`python3 runtime/b2b_runtime.py plan-next --root .`). Respect `routing_hint` (`fast` / `standard` / `reasoning`).",
            "3. **Snapshot & Verify**: Low/Medium local edits use optimistic snapshots (`snapshot-create` / `snapshot-restore`); High/Critical or external side effects require human gate approval.",
            "4. **Anti-Tamper & Semantic Contracts**: Never weaken existing tests or break shared interface contracts verified by `verify_gate.py` and `merge_wave`.",
            "5. **Cross-Host Handoff**: Use `archive-export` / `archive-import` for portable `.b2b-archive.zip` handoffs and `replay` for offline deterministic verification.",
            MARKER_END,
        ]
    )


def _upsert_marked_markdown(existing: str, block: str, header: str) -> str:
    if MARKER_START in existing and MARKER_END in existing:
        pre = existing.split(MARKER_START, 1)[0]
        post = existing.split(MARKER_END, 1)[1]
        merged = f"{pre}{block}{post}"
        return merged if merged.endswith("\n") else merged + "\n"
    if existing.strip():
        sep = "\n\n" if not existing.endswith("\n\n") else ""
        return f"{existing.rstrip()}{sep}{block}\n"
    return f"{header}\n\n{block}\n"


def _write_text_atomic(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    win_safe_replace(tmp, path)


def _merge_claude_settings(path: str) -> str:
    data: dict[str, Any] = {}
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                parsed = json.load(f)
            if isinstance(parsed, dict):
                data = parsed
        except Exception:
            data = {}
    hooks = data.setdefault("hooks", {})
    pre_tool = hooks.setdefault("PreToolUse", [])
    hook_cmd = "python3 integrations/claude_hook_guard.py"
    already = any(
        isinstance(item, dict) and hook_cmd in json.dumps(item, ensure_ascii=False)
        for item in pre_tool
    )
    if not already:
        pre_tool.append(
            {
                "matcher": "Write|Edit|MultiEdit",
                "hooks": [{"type": "command", "command": hook_cmd}],
            }
        )
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def generate_host_adapters(
    project_root: str,
    hosts: Iterable[str] = ("all",),
    *,
    project_name: str | None = None,
    profile: str = "standard",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Generate or idempotently update multi-host adapter files."""
    root = os.path.abspath(project_root)
    proj = project_name or os.path.basename(root)
    req = [str(h).strip().lower() for h in hosts if str(h).strip()]
    if not req or "all" in req:
        target_hosts = list(SUPPORTED_HOSTS)
    else:
        invalid = [h for h in req if h not in SUPPORTED_HOSTS]
        if invalid:
            raise ValueError(
                f"Unsupported host(s): {invalid}. Supported: {list(SUPPORTED_HOSTS)}"
            )
        target_hosts = sorted(set(req), key=lambda x: SUPPORTED_HOSTS.index(x))

    block = _core_rules_block(proj, profile=profile)
    planned_writes: list[tuple[str, str]] = []

    def _plan_md(rel_path: str, title: str) -> None:
        full = os.path.join(root, rel_path)
        existing = ""
        if os.path.isfile(full):
            with open(full, "r", encoding="utf-8") as f:
                existing = f.read()
        planned_writes.append((rel_path, _upsert_marked_markdown(existing, block, title)))

    for host in target_hosts:
        if host == "agents_md":
            _plan_md("AGENTS.md", f"# AGENTS.md — {proj}")
        elif host == "claude_code":
            _plan_md("CLAUDE.md", f"# CLAUDE.md — {proj}")
            settings_rel = ".claude/settings.json"
            planned_writes.append(
                (settings_rel, _merge_claude_settings(os.path.join(root, settings_rel)))
            )
        elif host == "cursor":
            cursor_rel = ".cursor/rules/brick-by-brick.mdc"
            cursor_header = (
                "---\n"
                "description: brick-by-brick v3.0.0 execution invariants\n"
                "alwaysApply: true\n"
                "---"
            )
            _plan_md(cursor_rel, cursor_header)
        elif host == "gemini_cli":
            _plan_md("GEMINI.md", f"# GEMINI.md — {proj}")
        elif host == "codex_cli":
            _plan_md("CODEX.md", f"# CODEX.md — {proj}")
        elif host == "copilot":
            _plan_md(".github/copilot-instructions.md", f"# Copilot Instructions — {proj}")

    written: list[str] = []
    for rel, content in planned_writes:
        if not dry_run:
            _write_text_atomic(os.path.join(root, rel), content)
        written.append(rel)

    return {
        "project_root": root,
        "hosts": target_hosts,
        "dry_run": bool(dry_run),
        "files": written,
    }
