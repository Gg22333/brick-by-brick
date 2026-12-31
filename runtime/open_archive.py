"""Cross-Tool Open Archive Protocol for brick-by-brick v3.0.0.

Produces and imports portable, schema-versioned `.b2b-archive.zip` bundles
(`b2b-open-archive-3.0`) so a task paused in Host A (e.g. Claude Code / Cursor)
can be handed off and resumed deterministically in Host B (e.g. Gemini CLI /
Codex CLI) with full hash verification, redaction-on-export, and Zip-Slip defense.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
import zipfile
from typing import Any

from ledger_runtime import LedgerRuntime, win_safe_replace
from recovery_engine import _snapshot
from redaction import redact_text, redact_obj
from scheduler import evaluate_schedule, load_plan

OPEN_ARCHIVE_SCHEMA = "b2b-open-archive-3.0"
MANIFEST_NAME = "b2b_archive_manifest.json"

_EXCLUDED_NAMES = {
    ".authority_key",
    ".env",
    ".env.local",
    ".env.production",
    ".ledger.lock",
    "runtime.db",
    "runtime.db-wal",
    "runtime.db-shm",
}
_EXCLUDED_EXTS = {".pyc", ".pyo", ".key", ".pem", ".p12", ".pfx"}
_REDACT_EXTS = {".md", ".txt", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".cfg", ".ini"}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _detect_git_head(project_root: str) -> dict[str, Any]:
    """Best-effort git repository metadata; returns None values outside Git."""
    info: dict[str, Any] = {"is_git_repo": False, "head_sha": None, "branch": None}
    try:
        r_head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=project_root,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r_head.returncode == 0 and r_head.stdout.strip():
            info["is_git_repo"] = True
            info["head_sha"] = r_head.stdout.strip()
        r_br = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=project_root,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r_br.returncode == 0 and r_br.stdout.strip():
            info["branch"] = r_br.stdout.strip()
    except Exception:
        pass
    return info


def _is_safe_archive_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").strip("/")
    if not norm or norm.startswith("/") or ":" in norm:
        return False
    parts = norm.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return True


def _collect_archive_files(root: str, include_release: bool = False) -> list[str]:
    """Collect relative paths for portable B2B state, origin, memory, and optional release."""
    selected: list[str] = []
    for top in ("B2B_ORIGIN.md", "B2B_STATE.md", "AGENTS.md"):
        p = _snapshot.check_member(root, top)
        if os.path.isfile(p):
            selected.append(top)

    scan_dirs = [".b2b"]
    if include_release:
        scan_dirs.append("release")

    for sub in scan_dirs:
        base = _snapshot.check_member(root, sub)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                d for d in dirnames if d not in ("__pycache__", "snapshots", "snapshot.pending", "rollback.previous", ".git")
            )
            for subdir in dirnames:
                _snapshot.reject_link(os.path.join(dirpath, subdir))
            for fn in sorted(filenames):
                if fn in _EXCLUDED_NAMES:
                    continue
                if fn.endswith(".lock") or ".tmp." in fn:
                    continue
                ext = os.path.splitext(fn)[1].lower()
                if ext in _EXCLUDED_EXTS:
                    continue
                full = os.path.join(dirpath, fn)
                _snapshot.reject_link(full)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                selected.append(rel)

    return sorted(set(selected))


def export_open_archive(
    project_root: str,
    output_zip_path: str | None = None,
    *,
    source_host: str = "generic",
    redact: bool = True,
    include_release: bool = False,
    pending_external_actions: list[str] | None = None,
) -> dict[str, Any]:
    """Export a portable, verifiable v3.0 Open Archive bundle."""
    root = os.path.abspath(project_root)
    rt = LedgerRuntime(root, auto_reconcile=False)
    chain_ok, event_count, chain_reason = rt.verify_chain()
    if not chain_ok:
        raise ValueError(f"Cannot export archive from corrupted ledger: {chain_reason}")

    plan = load_plan(root)
    origin_path = os.path.join(root, "B2B_ORIGIN.md")
    origin_sha256 = ""
    if os.path.isfile(origin_path):
        with open(origin_path, "rb") as f:
            origin_sha256 = _sha256_bytes(f.read())
    elif isinstance(plan, dict):
        origin_sha256 = str(plan.get("origin_sha256") or "")

    completed_bricks: list[str] = []
    pending_bricks: list[str] = []
    next_bounded_action: dict[str, Any] = {}
    if isinstance(plan, dict) and plan.get("bricks"):
        sched = evaluate_schedule(root, plan=plan, prune_cached=True)
        eff = sched.get("effective_states", {})
        for b in plan.get("bricks", []):
            bid = str(b.get("id", ""))
            st = eff.get(bid, "READY")
            if st in ("COMMITTED", "COMPLETED", "SKIPPED_CACHED"):
                completed_bricks.append(bid)
            else:
                pending_bricks.append(bid)
        ready = sched.get("ready_bricks", [])
        next_bounded_action = {
            "ready_bricks": ready,
            "recommended_next": ready[0] if ready else None,
            "resume_command": "python3 runtime/b2b_runtime.py plan-next --root .",
        }

    rel_files = _collect_archive_files(root, include_release=include_release)
    out_path = (
        os.path.abspath(output_zip_path)
        if output_zip_path
        else os.path.join(root, ".b2b", f"open_archive_{int(time.time())}.b2b-archive.zip")
    )
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp_zip = f"{out_path}.tmp.{os.getpid()}"

    file_entries: list[dict[str, Any]] = []
    redacted_count = 0

    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in rel_files:
            full = os.path.join(root, rel)
            with open(full, "rb") as f:
                raw = f.read()
            ext = os.path.splitext(rel)[1].lower()
            # Never mutate B2B_ORIGIN.md or events.jsonl if that would break hashes;
            # ledger events are already redacted on write by LedgerRuntime.
            can_redact = (
                redact
                and ext in _REDACT_EXTS
                and rel not in ("B2B_ORIGIN.md", ".b2b/events.jsonl")
            )
            payload_bytes = raw
            was_redacted = False
            if can_redact:
                try:
                    txt = raw.decode("utf-8")
                    cleaned, _ = redact_text(txt)
                    if cleaned != txt:
                        was_redacted = True
                        redacted_count += 1
                    payload_bytes = cleaned.encode("utf-8")
                except UnicodeDecodeError:
                    payload_bytes = raw
            zf.writestr(rel, payload_bytes)
            file_entries.append(
                {
                    "path": rel,
                    "sha256": _sha256_bytes(payload_bytes),
                    "bytes": len(payload_bytes),
                    "redacted": was_redacted,
                }
            )

        manifest = {
            "schema_version": OPEN_ARCHIVE_SCHEMA,
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "source_host": source_host,
            "project_name": (plan.get("project_name") if isinstance(plan, dict) else None)
            or os.path.basename(root),
            "workspace_basename": os.path.basename(root),
            "git": _detect_git_head(root),
            "origin_sha256": origin_sha256,
            "ledger_event_count": event_count,
            "ledger_chain_ok": chain_ok,
            "completed_bricks": completed_bricks,
            "pending_bricks": pending_bricks,
            "pending_external_actions": redact_obj(list(pending_external_actions or []))[0],
            "next_bounded_action": next_bounded_action,
            "redaction_enabled": bool(redact),
            "redacted_file_count": redacted_count,
            "files": file_entries,
        }
        manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        zf.writestr(MANIFEST_NAME, manifest_bytes)

    win_safe_replace(tmp_zip, out_path)
    with open(out_path, "rb") as f:
        archive_sha256 = _sha256_bytes(f.read())

    return {
        "schema_version": OPEN_ARCHIVE_SCHEMA,
        "archive_path": out_path,
        "archive_sha256": archive_sha256,
        "file_count": len(file_entries),
        "redacted_file_count": redacted_count,
        "origin_sha256": origin_sha256,
        "completed_bricks": completed_bricks,
        "pending_bricks": pending_bricks,
        "next_bounded_action": next_bounded_action,
    }


def inspect_open_archive(archive_zip_path: str) -> dict[str, Any]:
    """Read and validate the manifest of an Open Archive without extracting."""
    path = os.path.abspath(archive_zip_path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Archive not found: {path}")
    with zipfile.ZipFile(path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"Archive CRC error on entry: {bad}")
        if MANIFEST_NAME not in zf.namelist():
            raise ValueError(f"Missing {MANIFEST_NAME} in archive")
        manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
    return manifest


def import_open_archive(
    archive_zip_path: str,
    target_root: str,
    *,
    verify_checksums: bool = True,
    target_host: str = "generic",
) -> dict[str, Any]:
    """Import a v3.0 Open Archive into target_root with Zip-Slip & SHA-256 verification."""
    archive_path = os.path.abspath(archive_zip_path)
    dest_root = os.path.abspath(target_root)
    os.makedirs(dest_root, exist_ok=True)

    with zipfile.ZipFile(archive_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"Archive CRC error on entry: {bad}")
        names = zf.namelist()
        if MANIFEST_NAME not in names:
            raise ValueError(f"Missing {MANIFEST_NAME} in archive")
        manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
        if manifest.get("schema_version") != OPEN_ARCHIVE_SCHEMA:
            raise ValueError(
                f"Unsupported archive schema_version: {manifest.get('schema_version')}"
            )

        expected_hashes = {
            str(item["path"]): str(item["sha256"])
            for item in manifest.get("files", [])
            if isinstance(item, dict) and "path" in item and "sha256" in item
        }

        # Pre-validate all archive entries before writing anything (fail-closed)
        verified_payloads: list[tuple[str, bytes]] = []
        for name in names:
            if name == MANIFEST_NAME:
                continue
            if not _is_safe_archive_path(name):
                raise ValueError(f"Unsafe path rejected (Zip-Slip): {name}")
            data = zf.read(name)
            if verify_checksums:
                exp = expected_hashes.get(name)
                if exp is None:
                    raise ValueError(f"Unlisted archive entry not in manifest: {name}")
                actual = _sha256_bytes(data)
                if actual != exp:
                    raise ValueError(
                        f"Checksum mismatch for {name}: expected {exp[:12]}, got {actual[:12]}"
                    )
            _snapshot.check_member(dest_root, name)
            verified_payloads.append((name, data))

    restored_files: list[str] = []
    for rel, data in verified_payloads:
        out_file = os.path.abspath(os.path.join(dest_root, rel))
        if not out_file.startswith(dest_root + os.sep):
            raise ValueError(f"Resolved path escapes target_root: {rel}")
        os.makedirs(os.path.dirname(out_file), exist_ok=True)
        tmp = f"{out_file}.tmp.{os.getpid()}"
        with open(tmp, "wb") as f:
            f.write(data)
        win_safe_replace(tmp, out_file)
        restored_files.append(rel)

    # Reconcile SQLite projection and verify ledger hash chain on Host B
    rt = LedgerRuntime(dest_root, auto_reconcile=True)
    chain_ok, event_count, chain_reason = rt.verify_chain()
    if not chain_ok:
        raise ValueError(f"Imported ledger failed hash-chain verification: {chain_reason}")

    origin_path = os.path.join(dest_root, "B2B_ORIGIN.md")
    actual_origin_sha = ""
    if os.path.isfile(origin_path):
        with open(origin_path, "rb") as f:
            actual_origin_sha = _sha256_bytes(f.read())
    expected_origin_sha = str(manifest.get("origin_sha256") or "")
    if expected_origin_sha and actual_origin_sha and actual_origin_sha != expected_origin_sha:
        raise ValueError("Imported B2B_ORIGIN.md hash does not match manifest origin_sha256")

    return {
        "schema_version": OPEN_ARCHIVE_SCHEMA,
        "target_root": dest_root,
        "source_host": manifest.get("source_host", "unknown"),
        "target_host": target_host,
        "restored_count": len(restored_files),
        "origin_sha256": actual_origin_sha or expected_origin_sha,
        "ledger_chain_ok": chain_ok,
        "ledger_event_count": event_count,
        "completed_bricks": manifest.get("completed_bricks", []),
        "pending_bricks": manifest.get("pending_bricks", []),
        "next_bounded_action": manifest.get("next_bounded_action", {}),
    }
