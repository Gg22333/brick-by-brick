#!/usr/bin/env python3
"""Risk-Tiered Optimistic Execution & Pluggable SnapshotBackend (Lite ZIP / Heavy Git Worktree).

Reduces human approval fatigue by letting low/medium-risk local edits proceed
optimistically behind a cheap atomic rollback capsule, while reserving hard human
gates strictly for irreversible or high-blast-radius external actions.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
import zipfile
from functools import wraps
from pathlib import Path
from uuid import uuid4
from abc import ABC, abstractmethod
from typing import Any

from ledger_runtime import LedgerRuntime, win_safe_replace
from recovery_engine import _snapshot, _checkpoint_lock, _digest

SNAPSHOT_IGNORE_DIRS = {".b2b", ".git", "__pycache__", "node_modules", ".venv", "venv"}
IRREVERSIBLE_ACTIONS = {
    "external_send",
    "email_send",
    "publish",
    "deploy_prod",
    "db_drop",
    "delete_protected",
    "payment",
}


def evaluate_optimistic_policy(
    action_kind: str,
    changed_lines: int = 0,
    irreversible: bool = False,
    max_optimistic_lines: int = 400,
) -> dict[str, Any]:
    """Decide between OPTIMISTIC_WITH_SNAPSHOT and REQUIRE_HUMAN_GATE."""
    kind = (action_kind or "local_edit").strip().lower()
    reasons: list[str] = []
    if irreversible or kind in IRREVERSIBLE_ACTIONS:
        reasons.append(f"irreversible_or_external:{kind}")
    if int(changed_lines) > int(max_optimistic_lines):
        reasons.append(f"changed_lines_exceeded:{changed_lines}>{max_optimistic_lines}")

    if reasons:
        return {
            "decision": "REQUIRE_HUMAN_GATE",
            "allow_optimistic": False,
            "snapshot_recommended": True,
            "reasons": reasons,
        }
    return {
        "decision": "OPTIMISTIC_WITH_SNAPSHOT",
        "allow_optimistic": True,
        "snapshot_recommended": True,
        "reasons": ["local_reversible_within_threshold"],
    }


class SnapshotBackend(ABC):
    """Abstract interface for Lite (ZIP) and Heavy (Git Worktree) rollback capsules."""

    @abstractmethod
    def create_snapshot(self, label: str, rel_paths: list[str] | None = None) -> dict[str, Any]:
        """Create a restorable rollback capsule before an optimistic edit."""

    @abstractmethod
    def restore_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        """Restore workspace files from a previously created snapshot capsule."""

    @abstractmethod
    def list_snapshots(self) -> list[dict[str, Any]]:
        """List available snapshot capsules."""


def _serialized(method):
    @wraps(method)
    def run(self, *args, **kwargs):
        with _checkpoint_lock(self.root):
            if any(os.path.lexists(os.path.join(self.root, ".b2b", marker))
                   for marker in ("rollback.previous", "snapshot.pending")):
                raise RuntimeError("Unfinished checkpoint recovery")
            LedgerRuntime(self.root, auto_reconcile=False).reconcile_projection()
            return method(self, *args, **kwargs)
    return run


def _apply_files(root, names, read_member):
    """Stage all contents before installing. Keep backups if rollback itself fails."""
    pending = Path(root) / ".b2b" / "snapshot.pending"
    if pending.exists():
        raise RuntimeError(f"Review interrupted snapshot before retrying: {pending}")
    pending.mkdir()
    installed = []
    created_dirs = []
    prepared = []
    seen = set()
    keep = False
    try:
        for i, name in enumerate(names):
            target = Path(_snapshot.check_member(root, name))
            normalized = os.path.normcase(str(target))
            if normalized in seen or name.split("/")[0] in (".git", ".b2b"):
                raise ValueError("Duplicate or reserved snapshot target")
            seen.add(normalized)
            if target.exists() and not target.is_file():
                raise ValueError("Restore target is not a file")
            staged = pending / f"new-{i}"
            staged.write_bytes(read_member(name))
            backup = pending / f"old-{i}" if target.exists() else None
            if backup:
                shutil.copy2(target, backup)
                shutil.copymode(target, staged)
            prepared.append((target, staged, backup))
        manifest = [{"path": str(t.relative_to(root)), "backup": b.name if b else None}
                    for t, _, b in prepared]
        with (pending / "manifest.json").open("w", encoding="utf-8") as stream:
            json.dump(manifest, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        for target, staged, backup in prepared:
            parents = []
            d = target.parent
            while not d.exists():
                parents.append(d)
                d = d.parent
            for d in reversed(parents):
                d.mkdir()
                created_dirs.append(d)
            win_safe_replace(staged, target)
            installed.append((target, backup))
    except BaseException:
        keep = True
        for target, backup in reversed(installed):
            if backup:
                win_safe_replace(backup, target)
            else:
                target.unlink(missing_ok=True)
        for d in reversed(created_dirs):
            d.rmdir()
        keep = False
        raise
    finally:
        if not keep:
            shutil.rmtree(pending)
    return list(names)


class ZipSnapshotBackend(SnapshotBackend):
    """Zero-dependency Lite rollback capsule using Zip-Slip-safe staged ZIP archives."""

    def __init__(self, project_root: str):
        self.root = os.path.abspath(project_root)
        self.snap_dir = os.path.join(self.root, ".b2b", "snapshots")
        os.makedirs(self.snap_dir, exist_ok=True)
        self.index_path = os.path.join(self.snap_dir, "index.json")

    def _load_index(self) -> list[dict[str, Any]]:
        if not os.path.isfile(self.index_path):
            return []
        with open(self.index_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save_index(self, items: list[dict[str, Any]]) -> None:
        tmp = f"{self.index_path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
        win_safe_replace(tmp, self.index_path)

    def _collect_files(self, rel_paths: list[str] | None = None) -> list[str]:
        if rel_paths:
            out: list[str] = []
            real_root = os.path.realpath(self.root)
            for rp in rel_paths:
                abs_p = _snapshot.check_member(real_root, rp)
                if os.path.commonpath([real_root, abs_p]) != real_root:
                    raise ValueError(f"Snapshot path escapes project root: {rp}")
                if os.path.isfile(abs_p):
                    out.append(os.path.relpath(abs_p, real_root).replace("\\", "/"))
            return sorted(set(out))

        discovered: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames if d not in SNAPSHOT_IGNORE_DIRS)
            for sub in dirnames:
                _snapshot.reject_link(os.path.join(dirpath, sub))
            for fn in sorted(filenames):
                if fn.endswith((".pyc", ".pyo")):
                    continue
                abs_p = os.path.join(dirpath, fn)
                _snapshot.reject_link(abs_p)
                discovered.append(os.path.relpath(abs_p, self.root).replace("\\", "/"))
        return discovered

    @_serialized
    def create_snapshot(self, label: str, rel_paths: list[str] | None = None) -> dict[str, Any]:
        safe_label = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (label or "snap"))[:32]
        ts = f"{time.time_ns()}-{uuid4().hex[:8]}"
        snap_id = f"SNAP-{safe_label}-{ts}"
        zip_path = os.path.join(self.snap_dir, f"{snap_id}.zip")
        files = self._collect_files(rel_paths)

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for rel in files:
                zf.write(os.path.join(self.root, rel), arcname=rel)

        sha = _digest(zip_path)

        meta = {
            "snapshot_id": snap_id,
            "backend": "zip_checkpoint",
            "label": safe_label,
            "zip_path": zip_path,
            "file_count": len(files),
            "files": files,
            "sha256": sha,
            "created_ts": round(time.time(), 3),
        }
        idx = self._load_index()
        idx.append(meta)
        self._save_index(idx)

        rt = LedgerRuntime(self.root)
        rt.append_event(
            "OPTIMISTIC_SNAPSHOT_CREATED",
            brick_id=safe_label,
            payload={"snapshot_id": snap_id, "backend": "zip_checkpoint", "file_count": len(files), "sha256": sha},
        )
        return meta

    @_serialized
    def restore_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        idx = self._load_index()
        entry = next((x for x in idx if x.get("snapshot_id") == snapshot_id), None)
        if entry is None:
            raise FileNotFoundError(f"Unknown snapshot_id: {snapshot_id}")
        zip_path = entry["zip_path"]
        if not os.path.isfile(zip_path):
            raise FileNotFoundError(f"Snapshot archive missing: {zip_path}")

        real_root = os.path.realpath(self.root)
        expected = entry.get("sha256", "")
        if len(expected) not in (16, 64) or not _digest(zip_path).startswith(expected):
            raise ValueError("Snapshot checksum mismatch")
        with zipfile.ZipFile(zip_path, "r") as zf:
            if zf.testzip() is not None:
                raise RuntimeError(f"Corrupt snapshot archive: {snapshot_id}")
            names = [m for m in zf.namelist() if not m.endswith("/")]
            if names != entry["files"]:
                raise ValueError("Snapshot contents differ from index")
            restored_files = _apply_files(real_root, names, zf.read)

        rt = LedgerRuntime(self.root)
        rt.append_event(
            "OPTIMISTIC_SNAPSHOT_RESTORED",
            brick_id=entry.get("label", "GLOBAL"),
            payload={"snapshot_id": snapshot_id, "restored_count": len(restored_files)},
        )
        return {
            "restored": True,
            "snapshot_id": snapshot_id,
            "backend": "zip_checkpoint",
            "restored_count": len(restored_files),
            "restored_files": restored_files,
        }

    def list_snapshots(self) -> list[dict[str, Any]]:
        return self._load_index()


class GitWorktreeSnapshotBackend(SnapshotBackend):
    """Heavy opt-in Git worktree/stash snapshot adapter with automatic fallback to ZipSnapshotBackend."""

    def __init__(self, project_root: str):
        self.root = os.path.abspath(project_root)
        self._fallback = ZipSnapshotBackend(self.root)
        self.git_available = self._check_git_repo()

    def _check_git_repo(self) -> bool:
        if shutil.which("git") is None:
            return False
        try:
            proc = subprocess.run(
                ["git", "rev-parse", "--is-inside-work-tree"],
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=10,
            )
            return proc.returncode == 0 and proc.stdout.strip() == "true"
        except Exception:
            return False

    def create_snapshot(self, label: str, rel_paths: list[str] | None = None) -> dict[str, Any]:
        # Always delegate to ZipSnapshotBackend when not in a clean git repo or when scoped paths requested
        res = self._fallback.create_snapshot(label, rel_paths=rel_paths)
        if self.git_available:
            proc = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if proc.returncode == 0:
                res["git_head"] = proc.stdout.strip()
                res["backend"] = "git_aware_zip_checkpoint"
        return res

    def restore_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        return self._fallback.restore_snapshot(snapshot_id)

    def list_snapshots(self) -> list[dict[str, Any]]:
        return self._fallback.list_snapshots()


class BaseDeltaSnapshotBackend(SnapshotBackend):
    """v3.4.0 LoRA-inspired Frozen Base + Compact Delta SnapshotBackend (pure stdlib).

    Stores file blobs content-addressed by SHA-256 once in `.b2b/snapshots_delta/blobs/`
    and records each subsequent snapshot as a tiny JSON delta against the frozen base,
    dramatically cutting disk usage across multi-round optimistic executions.
    """

    def __init__(self, project_root: str):
        self.root = os.path.abspath(project_root)
        self.store_dir = os.path.join(self.root, ".b2b", "snapshots_delta")
        self.blobs_dir = os.path.join(self.store_dir, "blobs")
        os.makedirs(self.blobs_dir, exist_ok=True)
        self.index_path = os.path.join(self.store_dir, "index.json")
        self._collector = ZipSnapshotBackend(self.root)

    def _load_index(self) -> list[dict[str, Any]]:
        if not os.path.isfile(self.index_path):
            return []
        with open(self.index_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save_index(self, items: list[dict[str, Any]]) -> None:
        tmp = f"{self.index_path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
        win_safe_replace(tmp, self.index_path)

    def _store_blob(self, data: bytes) -> tuple[str, bool]:
        h = hashlib.sha256(data).hexdigest()
        blob_path = os.path.join(self.blobs_dir, h)
        if os.path.isfile(blob_path):
            return h, False
        tmp = f"{blob_path}.tmp.{os.getpid()}"
        with open(tmp, "wb") as f:
            f.write(data)
        win_safe_replace(tmp, blob_path)
        return h, True

    @_serialized
    def create_snapshot(self, label: str, rel_paths: list[str] | None = None) -> dict[str, Any]:
        safe_label = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (label or "snap"))[:32]
        ts = f"{time.time_ns()}-{uuid4().hex[:8]}"
        idx = self._load_index()
        files = self._collector._collect_files(rel_paths)

        current_manifest: dict[str, str] = {}
        new_blobs = 0
        new_bytes = 0
        for rel in files:
            with open(os.path.join(self.root, rel), "rb") as f:
                data = f.read()
            h, created = self._store_blob(data)
            current_manifest[rel] = h
            if created:
                new_blobs += 1
                new_bytes += len(data)

        is_base = len(idx) == 0
        base_id = None if is_base else idx[0]["snapshot_id"]
        base_manifest = {} if is_base else idx[0]["manifest"]

        if is_base:
            snap_id = f"BASE-{safe_label}-{ts}"
            delta_added: dict[str, str] = dict(current_manifest)
            delta_deleted: list[str] = []
        else:
            snap_id = f"DELTA-{safe_label}-{ts}"
            delta_added = {k: v for k, v in current_manifest.items() if base_manifest.get(k) != v}
            delta_deleted = sorted(k for k in base_manifest if k not in current_manifest)

        meta: dict[str, Any] = {
            "snapshot_id": snap_id,
            "backend": "base_delta",
            "is_base": is_base,
            "base_id": base_id,
            "label": safe_label,
            "file_count": len(files),
            "delta_changed_count": len(delta_added),
            "delta_deleted_count": len(delta_deleted),
            "new_blobs_written": new_blobs,
            "new_bytes_written": new_bytes,
            "created_ts": round(time.time(), 3),
        }
        if is_base:
            meta["manifest"] = current_manifest
        else:
            meta["delta_added"] = delta_added
            meta["delta_deleted"] = delta_deleted

        idx.append(meta)
        self._save_index(idx)

        rt = LedgerRuntime(self.root)
        rt.append_event(
            "OPTIMISTIC_SNAPSHOT_CREATED",
            brick_id=safe_label,
            payload={
                "snapshot_id": snap_id,
                "backend": "base_delta",
                "is_base": is_base,
                "delta_changed_count": len(delta_added),
                "new_bytes_written": new_bytes,
            },
        )
        return meta

    @_serialized
    def restore_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        idx = self._load_index()
        entry = next((x for x in idx if x.get("snapshot_id") == snapshot_id), None)
        if entry is None:
            raise FileNotFoundError(f"Unknown snapshot_id: {snapshot_id}")

        if entry.get("is_base"):
            target_manifest = dict(entry.get("manifest") or {})
        else:
            base_entry = next((x for x in idx if x.get("snapshot_id") == entry.get("base_id")), None)
            if base_entry is None:
                raise FileNotFoundError(f"Missing frozen base snapshot: {entry.get('base_id')}")
            target_manifest = dict(base_entry.get("manifest") or {})
            for dpath in entry.get("delta_deleted") or []:
                target_manifest.pop(dpath, None)
            target_manifest.update(entry.get("delta_added") or {})

        real_root = os.path.realpath(self.root)
        def read_blob(rel):
            h = target_manifest[rel]
            if not isinstance(h, str) or len(h) != 64 or any(c not in "0123456789abcdef" for c in h):
                raise ValueError("Invalid snapshot digest")
            data = Path(_snapshot.check_member(self.blobs_dir, h)).read_bytes()
            if hashlib.sha256(data).hexdigest() != h:
                raise ValueError("Snapshot content does not match manifest")
            return data

        restored = _apply_files(real_root, sorted(target_manifest), read_blob)

        rt = LedgerRuntime(self.root)
        rt.append_event(
            "OPTIMISTIC_SNAPSHOT_RESTORED",
            brick_id=entry.get("label", "GLOBAL"),
            payload={"snapshot_id": snapshot_id, "backend": "base_delta", "restored_count": len(restored)},
        )
        return {
            "restored": True,
            "snapshot_id": snapshot_id,
            "backend": "base_delta",
            "restored_count": len(restored),
            "restored_files": restored,
        }

    def list_snapshots(self) -> list[dict[str, Any]]:
        return self._load_index()


def get_snapshot_backend(project_root: str, prefer_heavy: bool = False, mode: str = "zip") -> SnapshotBackend:
    if mode == "base_delta":
        return BaseDeltaSnapshotBackend(project_root)
    if prefer_heavy:
        return GitWorktreeSnapshotBackend(project_root)
    return ZipSnapshotBackend(project_root)
