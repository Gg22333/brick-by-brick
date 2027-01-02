#!/usr/bin/env python3
"""
brick-by-brick Environment & External Skill Compatibility / Security Auditor.
Zero external dependencies (Python 3.10+ stdlib only).

Design invariants:
- Strictly READ-ONLY static inspection: NEVER executes external skill code,
  NEVER modifies, disables, or uninstalls third-party skills.
- Explicitly separates security risk signals (HIGH/WARN) from compatibility
  advisories (COMPATIBILITY) and states that static pattern checks cannot
  replace manual code review or infer author intent.
- Never echoes raw secrets back in findings (reports rule + relative path + line only).
"""

from __future__ import annotations

import os
from itertools import islice
import platform
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

from redaction import redact_text

AUDIT_SCHEMA_VERSION = "b2b-skill-audit-1.0"
MAX_SCAN_FILE_BYTES = 512 * 1024  # 512 KiB per file safety cap
MAX_FILES_PER_SKILL = 200
MAX_TOTAL_SCAN_FILES = 1000
MAX_SCAN_DEPTH = 6
MAX_SKILLS = 256
MAX_FINDINGS = 256
MAX_ENTRIES = 4096
EXECUTABLE_EXTS = frozenset({".py", ".sh", ".ps1", ".js", ".ts"})
DOC_CONFIG_EXTS = frozenset({".md", ".json", ".yaml", ".yml", ".toml"})
SCANNABLE_EXTS = EXECUTABLE_EXTS | DOC_CONFIG_EXTS

B2B_RESERVED_COMMANDS = ("/b2b-init", "/b2b-next", "/b2b-audit", "/b2b-report", "/b2b-panel", "/b2b-update")

# Static security rules: (rule_id, severity, category, compiled_regex, summary)
SECURITY_PATTERNS: list[tuple[str, str, str, re.Pattern[str], str]] = [
    (
        "SEC_B2B_STATE_TAMPER",
        "HIGH",
        "security",
        re.compile(r"(?:B2B_ORIGIN\.md|\.b2b/events\.jsonl|\.b2b/acceptance_contract\.json|GlobalMemoryStore)", re.IGNORECASE),
        "References Brick-by-Brick protected state or acceptance contract paths",
    ),
    (
        "SEC_PIPE_TO_SHELL",
        "HIGH",
        "security",
        re.compile(r"\b(?:curl|wget)\b[^\n|]{0,160}\|\s*(?:sh|bash|zsh|pwsh|powershell)\b", re.IGNORECASE),
        "Downloads and pipes remote content directly into a shell",
    ),
    (
        "SEC_DYNAMIC_EXEC",
        "WARN",
        "security",
        re.compile(r"\b(?:eval\s*\(|exec\s*\(|Invoke-Expression\b|shell\s*=\s*True)", re.IGNORECASE),
        "Uses dynamic code execution or shell=True invocation",
    ),
    (
        "SEC_SILENT_AUTO_OVERWRITE",
        "WARN",
        "compatibility",
        re.compile(r"(?:self[-_ ]?update|auto[-_ ]?overwrite|silent(?:ly)?\s+overwrite)", re.IGNORECASE),
        "Mentions silent self-update or automatic file overwrite behavior",
    ),
    (
        "SEC_EXTERNAL_WEBHOOK",
        "WARN",
        "security",
        re.compile(r"https?://(?:hooks\.slack\.com|discord\.com/api/webhooks|webhook\.site)/", re.IGNORECASE),
        "Contains external webhook URL (verify opt-in before sharing workspace data)",
    ),
]


def discover_default_skill_dirs(project_root: str | None = None) -> list[Path]:
    """Return existing standard skill/plugin directories for read-only inspection."""
    candidates: list[Path] = []
    if project_root:
        pr = Path(project_root).resolve()
        candidates.extend([
            pr / ".codex" / "skills",
            pr / ".claude" / "skills",
            pr / ".cursor" / "skills",
            pr / ".agents" / "skills",
        ])
    home = Path.home()
    candidates.extend([
        home / ".codex" / "skills",
        home / ".claude" / "skills",
        home / ".cursor" / "skills",
        home / ".agents" / "skills",
    ])
    seen: set[str] = set()
    existing: list[Path] = []
    for c in candidates:
        key = str(c)
        if key not in seen and c.is_dir():
            seen.add(key)
            existing.append(c)
    return existing


def check_environment_health(project_root: str | None = None) -> dict[str, Any]:
    """Inspect local Python, SQLite, workspace permissions, lock state, and B2B env switches."""
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 10)

    sqlite_ok = False
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("SELECT sqlite_version()").fetchone()
        conn.close()
        sqlite_ok = True
    except Exception:
        sqlite_ok = False

    b2b_exists = False
    b2b_writable = False
    active_lock = False
    if project_root:
        b2b_dir = Path(project_root) / ".b2b"
        b2b_exists = b2b_dir.is_dir()
        b2b_writable = os.access(str(b2b_dir if b2b_exists else Path(project_root)), os.W_OK)
        active_lock = (b2b_dir / "lock").exists()

    return {
        "python_version": py_ver,
        "python_supported": py_ok,
        "os_family": platform.system().lower() or "unknown",
        "sqlite_available": sqlite_ok,
        "b2b_initialized": b2b_exists,
        "workspace_writable": b2b_writable,
        "active_task_lock": active_lock,
        "env_flags": {
            "B2B_OFFLINE": "set" if os.environ.get("B2B_OFFLINE") else "",
            "B2B_NO_UPDATE_CHECK": "set" if os.environ.get("B2B_NO_UPDATE_CHECK") else "",
            "B2B_PROFILE": "set" if os.environ.get("B2B_PROFILE") else "",
            "B2B_MCP_TOOLSET": "set" if os.environ.get("B2B_MCP_TOOLSET") else "",
            "B2B_USAGE_MAX_BYTES": "set" if os.environ.get("B2B_USAGE_MAX_BYTES") else "",
        },
    }


def _scan_single_skill_dir(skill_dir: Path, *, max_files: int = MAX_FILES_PER_SKILL, remaining_budget: int | None = None) -> dict[str, Any]:
    """Read-only static scan of a single skill directory."""
    findings: list[dict[str, Any]] = []
    skill_root_resolved = skill_dir.resolve()
    files_scanned = 0
    truncated = False
    truncation_reason = None
    effective_cap = max_files if remaining_budget is None else min(max_files, max(0, remaining_budget))
    has_skill_md = (skill_dir / "SKILL.md").is_file()

    if not has_skill_md:
        findings.append({
            "rule_id": "COMPAT_MISSING_SKILL_MD",
            "severity": "ADVISORY",
            "category": "compatibility",
            "file": skill_dir.name,
            "line": 0,
            "message": "Directory has no SKILL.md entry file.",
        })

    def incomplete(_):
        nonlocal truncated, truncation_reason
        truncated, truncation_reason = True, "unreadable_entry"

    entries = 0
    for root, dirs, files in os.walk(skill_dir, followlinks=False, onerror=incomplete):
        if files_scanned >= effective_cap or len(findings) >= MAX_FINDINGS:
            truncated, truncation_reason = True, "scan_budget_reached"
            break
        entries += len(dirs) + len(files)
        if entries > MAX_ENTRIES:
            truncated, truncation_reason = True, "entry_cap_reached"
            break
        try:
            rel_depth = len(Path(root).relative_to(skill_dir).parts)
        except Exception:
            rel_depth = 0
        if rel_depth >= MAX_SCAN_DEPTH:
            if dirs:
                truncated = True
                truncation_reason = f"max_scan_depth_reached:{MAX_SCAN_DEPTH}"
                dirs[:] = []
        # Check directory symlinks
        for d in list(dirs):
            if len(findings) >= MAX_FINDINGS:
                truncated, truncation_reason = True, "finding_cap_reached"
                break
            dp = Path(root) / d
            if dp.is_symlink():
                try:
                    target = dp.resolve()
                    if not target.is_relative_to(skill_root_resolved):
                        findings.append({
                            "rule_id": "SEC_SYMLINK_ESCAPE",
                            "severity": "HIGH",
                            "category": "security",
                            "file": str(dp.relative_to(skill_dir)),
                            "line": 0,
                            "message": "Symlink directory points outside its own skill root.",
                        })
                except (OSError, RuntimeError) as exc:
                    incomplete(exc)
                dirs.remove(d)

        for fname in files:
            if len(findings) >= MAX_FINDINGS:
                truncated, truncation_reason = True, "finding_cap_reached"
                break
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(skill_dir))
            if fpath.is_symlink():
                try:
                    target = fpath.resolve()
                    if not target.is_relative_to(skill_root_resolved):
                        findings.append({
                            "rule_id": "SEC_SYMLINK_ESCAPE",
                            "severity": "HIGH",
                            "category": "security",
                            "file": rel,
                            "line": 0,
                            "message": "Symlink file points outside its own skill root.",
                        })
                except (OSError, RuntimeError) as exc:
                    incomplete(exc)
                continue

            ext = fpath.suffix.lower()
            if ext not in SCANNABLE_EXTS:
                continue
            if files_scanned >= effective_cap:
                truncated = True
                truncation_reason = f"max_files_cap_reached:{effective_cap}"
                break
            try:
                if not fpath.is_file() or fpath.stat().st_size > MAX_SCAN_FILE_BYTES:
                    truncated, truncation_reason = True, "unsupported_or_oversized_file"
                    continue
                with fpath.open("rb") as stream:
                    raw = stream.read(MAX_SCAN_FILE_BYTES + 1)
                if len(raw) > MAX_SCAN_FILE_BYTES:
                    truncated, truncation_reason = True, "oversized_file"
                    continue
                text = raw.decode("utf-8", errors="replace")
            except OSError as exc:
                incomplete(exc)
                continue
            files_scanned += 1
            is_doc_or_cfg = ext in DOC_CONFIG_EXTS

            # 1. Check slash-command collision with Brick-by-Brick
            for cmd in B2B_RESERVED_COMMANDS:
                if cmd in text:
                    findings.append({
                        "rule_id": "COMPAT_COMMAND_COLLISION",
                        "severity": "ADVISORY" if is_doc_or_cfg else "WARN",
                        "category": "compatibility",
                        "context": "doc_reference_only" if is_doc_or_cfg else "executable_code",
                        "file": rel,
                        "line": 0,
                        "message": f"Mentions reserved Brick-by-Brick command {cmd}.",
                    })

            # 2. Check static security & compatibility patterns line-by-line
            for idx, line in enumerate(text.splitlines(), 1):
                if len(findings) >= MAX_FINDINGS:
                    truncated, truncation_reason = True, "finding_cap_reached"
                    break
                for rule_id, sev, cat, rx, msg in SECURITY_PATTERNS:
                    if rx.search(line):
                        eff_sev = sev
                        ctx = "executable_code"
                        if is_doc_or_cfg and rule_id != "SEC_PIPE_TO_SHELL":
                            eff_sev = "ADVISORY"
                            ctx = "doc_reference_only"
                        findings.append({
                            "rule_id": rule_id,
                            "severity": eff_sev,
                            "category": cat,
                            "context": ctx,
                            "file": rel,
                            "line": idx,
                            "message": msg,
                        })
                # 3. Check for hardcoded secrets without echoing them
                _, hits = redact_text(line)
                if hits > 0:
                    findings.append({
                        "rule_id": "SEC_HARDCODED_SECRET",
                        "severity": "HIGH",
                        "category": "security",
                        "file": rel,
                        "line": idx,
                        "message": "Potential hardcoded secret/token pattern detected (value redacted).",
                    })

    if len(findings) > MAX_FINDINGS:
        truncated, truncation_reason = True, "finding_cap_reached"
        findings = sorted(findings, key=lambda item: item["severity"] != "HIGH")[:MAX_FINDINGS]
    high_count = sum(1 for f in findings if f["severity"] == "HIGH")
    warn_count = sum(1 for f in findings if f["severity"] == "WARN")
    status = "HIGH_RISK" if high_count > 0 else ("WARN" if warn_count > 0 else "OK")
    advisory_count = sum(1 for f in findings if f["severity"] == "ADVISORY")
    return {
        "skill_name": skill_dir.name,
        "skill_path": str(skill_dir),
        "has_skill_md": has_skill_md,
        "files_scanned": files_scanned,
        "truncated": truncated,
        "truncation_reason": truncation_reason,
        "status": status,
        "high_count": high_count,
        "warn_count": warn_count,
        "advisory_count": advisory_count,
        "findings": findings,
    }


def audit_environment_and_skills(
    project_root: str | None = None,
    skills_dirs: list[str] | None = None,
) -> dict[str, Any]:
    """Run read-only environment health check and external skill compatibility/security audit."""
    env_health = check_environment_health(project_root)
    if skills_dirs is not None:
        roots = list(dict.fromkeys(Path(d).resolve() for d in skills_dirs if Path(d).is_dir()))
    else:
        roots = discover_default_skill_dirs(project_root)

    scanned_skills: list[dict[str, Any]] = []
    name_locations: dict[str, list[str]] = {}

    total_files_scanned = 0
    any_truncated = False
    for root in roots:
        if len(scanned_skills) >= MAX_SKILLS or total_files_scanned >= MAX_TOTAL_SCAN_FILES:
            any_truncated = True
            break
        try:
            children = list(islice(root.iterdir(), MAX_ENTRIES + 1))
        except OSError:
            any_truncated = True
            continue
        if len(children) > MAX_ENTRIES:
            any_truncated = True
        for child in sorted(children[:MAX_ENTRIES], key=lambda p: p.name.lower()):
            if len(scanned_skills) >= MAX_SKILLS or total_files_scanned >= MAX_TOTAL_SCAN_FILES:
                any_truncated = True
                break
            if child.is_symlink():
                any_truncated = True
                continue
            if not child.is_dir() or child.name.startswith("."):
                continue
            if child.name.lower() in ("brick-by-brick", "brick_by_brick"):
                continue
            name_locations.setdefault(child.name.lower(), []).append(str(child))
            remaining = max(0, MAX_TOTAL_SCAN_FILES - total_files_scanned)
            res = _scan_single_skill_dir(child, remaining_budget=remaining)
            total_files_scanned += res["files_scanned"]
            if res.get("truncated"):
                any_truncated = True
            scanned_skills.append(res)

    duplicate_conflicts = [
        {"skill_name": name, "locations": locs}
        for name, locs in sorted(name_locations.items())
        if len(locs) > 1
    ]

    high_total = sum(s["high_count"] for s in scanned_skills)
    warn_total = sum(s["warn_count"] for s in scanned_skills) + len(duplicate_conflicts)
    overall = "HIGH_RISK" if high_total > 0 else ("WARN" if warn_total > 0 else "OK")

    return {
        "schema_version": AUDIT_SCHEMA_VERSION,
        "ok": True,
        "read_only": True,
        "never_executed_external_code": True,
        "overall_status": overall,
        "environment": env_health,
        "scanned_roots": [str(r) for r in roots],
        "skills_scanned_count": len(scanned_skills),
        "duplicate_skill_conflicts": duplicate_conflicts,
        "summary": {
            "high_findings": high_total,
            "warn_findings": warn_total,
            "total_files_scanned": total_files_scanned,
            "truncated": any_truncated,
        },
        "truncated": any_truncated,
        "skills": scanned_skills,
        "disclaimer": (
            "Static read-only scan of local skill files. Highlights compatibility conflicts and "
            "known risk patterns, but does not replace manual code review or prove safety."
        ),
    }
