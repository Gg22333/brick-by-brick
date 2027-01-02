#!/usr/bin/env python3
"""
brick-by-brick Safe Release Downloader (R05 — v5.3.1).
Zero external dependencies (Python 3.10+ stdlib only).

Design invariants:
- Explicit user invocation ONLY; NEVER unpacks, executes, or overwrites existing installs.
- Strictly forbids self-update in v5.3.
- Enforces HTTPS-only, host allowlist, redirect cap (<=5), max byte cap (20 MiB),
  safe basename validation, atomic temp-file staging, and mandatory SHA-256 verification.
- Cleans up temporary files on any failure; refuses to overwrite existing target files.
- Clearly states that HTTPS + SHA-256 verifies integrity, not publisher digital signature.
"""

from __future__ import annotations

from update_check import is_network_disabled, parse_semver
import hashlib
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ALLOWED_DOWNLOAD_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "gg22333.github.io",
})
ALLOWED_TIERS = frozenset({"plugin", "skill", "runtime"})
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024  # 20 MiB hard ceiling
MAX_REDIRECTS = 5
DOWNLOAD_TIMEOUT_SECONDS = 15.0


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self) -> None:
        super().__init__()
        self.redirects = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.redirects += 1
        if self.redirects > MAX_REDIRECTS:
            raise urllib.error.HTTPError(newurl, code, "Too many redirects", headers, fp)
        _validate_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _validate_download_url(url: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(f"Only https:// URLs are permitted: {url}")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_DOWNLOAD_HOSTS:
        raise ValueError(f"Download host not in allowlist: {host}")
    if host == "github.com" and not parsed.path.startswith("/Gg22333/brick-by-brick/releases/download/"):
        raise ValueError(f"GitHub URL outside release download path: {parsed.path}")
    return parsed


def _safe_filename_from_url(url: str) -> str:
    path = urllib.parse.urlparse(url).path
    name = Path(path).name
    if not name or not re.match(r"^[A-Za-z0-9._-]+\.(zip|md)$", name):
        raise ValueError(f"Unsafe or unsupported artifact filename: {name!r}")
    if ".." in name or "/" in name or "\\" in name:
        raise ValueError(f"Path traversal rejected in filename: {name!r}")
    return name


def _check_active_task_lock(project_root: str | None) -> bool:
    if not project_root:
        return False
    lock_file = Path(project_root) / ".b2b" / "lock"
    return lock_file.exists()


def download_verified_artifact(
    manifest: dict[str, Any],
    tier: str,
    dest_dir: str,
    version: str | None = None,
    project_root: str | None = None,
    opener: Any = None,
) -> dict[str, Any]:
    """Download a single release artifact into an isolated directory and verify SHA-256."""
    t = tier.strip().lower()
    if t not in ALLOWED_TIERS:
        raise ValueError(f"Invalid tier {tier!r}; expected one of {sorted(ALLOWED_TIERS)}")

    releases = manifest.get("releases") or []
    target_rel = None
    if version:
        v_clean = version.lstrip("vV")
        for rel in releases:
            if str(rel.get("version", "")).lstrip("vV") == v_clean:
                target_rel = rel
                break
    elif releases:
        stable = [r for r in releases if r.get("channel", "stable") == "stable"
                  and parse_semver(r["version"])[3] == 1]
        target_rel = max(stable, key=lambda r: parse_semver(r["version"]), default=None)

    if not target_rel:
        raise ValueError(f"Release version not found in manifest: {version or 'latest'}")

    artifact = None
    for art in target_rel.get("artifacts", []):
        if str(art.get("tier", "")).lower() == t:
            artifact = art
            break
    if not artifact:
        raise ValueError(f"Tier {t!r} not found in release {target_rel.get('version')}")

    url = str(artifact.get("url") or "")
    expected_sha = str(artifact.get("sha256") or "").strip().lower()
    if not re.match(r"^[0-9a-f]{64}$", expected_sha):
        raise ValueError("Artifact manifest missing valid 64-hex SHA-256 digest; refusing unverified download")

    _validate_download_url(url)
    filename = _safe_filename_from_url(url)

    if opener is None and is_network_disabled():
        raise PermissionError("NETWORK_DISABLED")
    expected_size = artifact.get("size_bytes")
    if expected_size is not None and (type(expected_size) is not int or not 0 < expected_size <= MAX_DOWNLOAD_BYTES):
        raise ValueError("Invalid artifact size")
    dest = Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    final_path = dest / filename
    if final_path.exists():
        raise FileExistsError(f"Target file already exists (refusing overwrite): {final_path}")

    active_lock = _check_active_task_lock(project_root)

    if opener is None:
        opener = urllib.request.build_opener(_SafeRedirectHandler())

    req = urllib.request.Request(url, headers={"User-Agent": "brick-by-brick/5.3.0"})
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".b2b_dl_", suffix=".tmp", dir=str(dest))
    tmp_path = Path(tmp_name)
    hasher = hashlib.sha256()
    total_bytes = 0
    try:
        with os.fdopen(tmp_fd, "wb") as out_fh:
            with opener.open(req, timeout=DOWNLOAD_TIMEOUT_SECONDS) as resp:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > MAX_DOWNLOAD_BYTES:
                        raise ValueError(f"Download exceeded {MAX_DOWNLOAD_BYTES} byte limit")
                    hasher.update(chunk)
                    out_fh.write(chunk)
            out_fh.flush()
            os.fsync(out_fh.fileno())
        if not total_bytes or (expected_size is not None and total_bytes != expected_size):
            raise ValueError("Artifact size mismatch")
        actual_sha = hasher.hexdigest().lower()
        if actual_sha != expected_sha:
            raise ValueError(f"SHA-256 mismatch: expected {expected_sha}, got {actual_sha}")

        # Atomic exclusive publish into final_path (prevents TOCTOU overwrite race)
        try:
            os.link(tmp_path, final_path)
        except FileExistsError:
            raise
        except OSError:
            # Exclusive copy preserves existing files. Only the hard-link path
            # offers atomic visibility. Clean up our own partial copy on error.
            fd = os.open(str(final_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
            owned = os.fstat(fd)
            try:
                with os.fdopen(fd, "wb") as dst, tmp_path.open("rb") as src:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())
            except BaseException:
                if final_path.exists() and os.path.samestat(owned, final_path.lstat()):
                    final_path.unlink()
                raise
    finally:
        tmp_path.unlink(missing_ok=True)

    return {
        "ok": True,
        "version": target_rel.get("version"),
        "tier": t,
        "source_url": url,
        "downloaded_path": str(final_path),
        "bytes": total_bytes,
        "sha256": actual_sha,
        "sha256_verified": True,
        "unpacked_or_applied": False,
        "active_task_lock_detected": active_lock,
        "verification_note": "HTTPS + SHA-256 integrity check passed (not a publisher cryptographic signature).",
        "next_step": (
            "Active task lock detected: finish or pause current tasks before replacing installation. "
            if active_lock
            else ""
        )
        + (
            "Replace plugin via your desktop host plugin manager (Codex Desktop / Claude Code)."
            if t == "plugin"
            else "Upload the verified skill archive in your web chat Upload Skill dialog."
            if t == "skill"
            else "Upgrade CLI via your original install channel (pip / uvx / git pull)."
        ),
    }
