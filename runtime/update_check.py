#!/usr/bin/env python3
"""
brick-by-brick Offline-Safe Version Discovery & Incremental Diff (R04 — v5.3.0).
Zero external dependencies (Python 3.10+ stdlib only).

Design invariants:
- Strictly read-only discovery: NEVER downloads packages or overwrites files.
- Passive checks are enabled by default so users see updates without remembering to ask,
  but users can disable them permanently via `b2b check-update --disable` (persisted in
  ~/.b2b/update_prefs.json) or via B2B_OFFLINE=1 / B2B_NO_UPDATE_CHECK=1.
- Status queries NEVER wait on the network: passive checks read the 24h local cache and,
  when stale, refresh asynchronously on a daemon thread (1.5s timeout, silent on failure,
  zero stdout output so MCP stdio framing is never polluted).
- Aggregates known intermediate releases between local_version and latest, explicitly
  flagging missing intermediate history or breaking/migration requirements.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from gate_state import atomic_json

CURRENT_VERSION = "5.3.0"
DEFAULT_MANIFEST_URL = "https://gg22333.github.io/brick-by-brick/version.json"
CACHE_TTL_SECONDS = 24 * 3600
NETWORK_TIMEOUT_SECONDS = 1.5

_BG_LOCK = threading.Lock()
_BG_IN_FLIGHT = False


def parse_semver(ver: str) -> tuple[int, int, int, int, tuple]:
    """Parse semver string into sortable tuple (major, minor, patch, is_stable, pre_tag)."""
    cleaned = ver.strip().lstrip("vV")
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$", cleaned)
    if not m:
        raise ValueError(f"Invalid semver: {ver}")
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre = m.group(4) or ""
    is_stable = 1 if not pre else 0
    parts = tuple((0, int(v)) if v.isdigit() else (1, v) for v in pre.split("."))
    return (major, minor, patch, is_stable, parts)


def is_network_disabled() -> bool:
    for env_key in ("B2B_OFFLINE", "B2B_NO_UPDATE_CHECK"):
        val = os.environ.get(env_key, "").strip().lower()
        if val in ("1", "true", "yes", "on"):
            return True
    return False


def _cache_path(cache_dir: str | None = None) -> Path:
    if cache_dir:
        return Path(cache_dir).resolve() / ".update_cache.json"
    return Path.home() / ".b2b" / ".update_cache.json"


def _prefs_path(cache_dir: str | None = None) -> Path:
    if cache_dir:
        return Path(cache_dir).resolve() / "update_prefs.json"
    return Path.home() / ".b2b" / "update_prefs.json"


def is_auto_update_enabled(cache_dir: str | None = None) -> bool:
    """Return True if passive background update checks are allowed."""
    if is_network_disabled():
        return False
    ppath = _prefs_path(cache_dir)
    if not ppath.is_file():
        return True
    try:
        data = json.loads(ppath.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "auto_check_enabled" in data:
            return data["auto_check_enabled"] is True
    except Exception:
        return False
    return False


def set_auto_update_enabled(enabled: bool, cache_dir: str | None = None) -> dict[str, Any]:
    """Persist user preference to enable or disable automatic passive update checks."""
    ppath = _prefs_path(cache_dir)
    ppath.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "auto_check_enabled": bool(enabled),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    atomic_json(ppath, payload)
    return {"ok": True, "auto_check_enabled": bool(enabled), "prefs_path": str(ppath)}


def _load_cache(path: Path, now: float) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fetched_at = float(data.get("fetched_at", 0))
        if 0 <= now - fetched_at < CACHE_TTL_SECONDS and isinstance(data.get("manifest", {}).get("releases"), list):
            return data["manifest"]
    except Exception:
        return None
    return None


def _save_cache(path: Path, manifest: dict[str, Any], now: float) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, {"fetched_at": now, "manifest": manifest})
    except Exception:
        return


def _fetch_manifest_url(url: str, timeout: float = NETWORK_TIMEOUT_SECONDS) -> dict[str, Any]:
    if is_network_disabled():
        raise PermissionError("NETWORK_DISABLED")
    if not url.startswith("https://"):
        raise ValueError("Manifest URL must use https://")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"brick-by-brick/{CURRENT_VERSION}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(256 * 1024).decode("utf-8")
    obj = json.loads(raw)
    if not isinstance(obj, dict) or not isinstance(obj.get("releases"), list):
        raise ValueError("Malformed version manifest")
    return obj


def compute_incremental_diff(
    manifest: dict[str, Any],
    local_version: str = CURRENT_VERSION,
    include_prerelease: bool = False,
) -> dict[str, Any]:
    """Compute cumulative release diff from local_version to latest known release."""
    local_key = parse_semver(local_version)
    releases = manifest.get("releases")
    if not isinstance(releases, list):
        raise ValueError("Invalid release list")
    incomplete = False
    valid_releases: list[tuple[tuple[int, int, int, int, tuple], dict[str, Any]]] = []
    known_versions: set[str] = set()

    for rel in releases:
        if not isinstance(rel, dict) or not isinstance(rel.get("version"), str):
            incomplete = True
            continue
        try:
            key = parse_semver(str(rel["version"]))
        except ValueError:
            incomplete = True
            continue
        channel = str(rel.get("channel", "stable")).lower()
        normalized = rel["version"].lstrip("vV")
        if normalized in known_versions:
            incomplete = True
            continue
        known_versions.add(normalized)
        if not include_prerelease and (channel != "stable" or key[3] == 0):
            continue
        valid_releases.append((key, rel))

    valid_releases.sort(key=lambda pair: pair[0], reverse=True)
    newer = [rel for key, rel in valid_releases if key > local_key]
    latest_ver = valid_releases[0][1]["version"] if valid_releases else local_version
    history_complete = not incomplete and local_version.lstrip("vV") in known_versions
    previous = local_key
    for key, rel in reversed(valid_releases):
        if key <= local_key:
            continue
        if ((key[:2] == previous[:2] and key[2] > previous[2] + 1)
                or (key[0] == previous[0] and key[1] > previous[1] + 1)
                or key[0] > previous[0] + 1):
            history_complete = False
        previous = key

    breaking_any = any(bool(r.get("breaking")) for r in newer)
    migration_any = any(bool(r.get("migration_required")) for r in newer)

    return {
        "local_version": local_version.lstrip("vV"),
        "latest_version": str(latest_ver).lstrip("vV"),
        "update_available": len(newer) > 0,
        "releases_ahead": len(newer),
        "history_complete": history_complete,
        "history_warning": None if history_complete else "Known releases only. History may be incomplete.",
        "compare_url": (f"https://github.com/Gg22333/brick-by-brick/compare/v{local_version.lstrip('vV')}...v{latest_ver.lstrip('vV')}" if newer else None),
        "breaking_changes": breaking_any,
        "migration_required": migration_any,
        "incremental_releases": [
            {
                "version": r.get("version"),
                "date": r.get("date"),
                "channel": r.get("channel", "stable"),
                "breaking": bool(r.get("breaking")),
                "migration_required": bool(r.get("migration_required")),
                "min_supported_version": r.get("min_supported_version"),
                "changes": r.get("changes", {}),
                "release_url": r.get("release_url"),
                "compare_url": r.get("compare_url"),
                "artifacts": r.get("artifacts", []),
            }
            for r in newer
        ],
    }


def _background_refresh(manifest_url: str, cpath: Path) -> None:
    global _BG_IN_FLIGHT
    try:
        if not is_auto_update_enabled(str(cpath.parent)):
            return
        manifest = _fetch_manifest_url(manifest_url, timeout=NETWORK_TIMEOUT_SECONDS)
        _save_cache(cpath, manifest, time.time())
    except Exception:
        pass
    finally:
        with _BG_LOCK:
            _BG_IN_FLIGHT = False


def get_passive_update_notice(
    local_version: str = CURRENT_VERSION,
    manifest_url: str = DEFAULT_MANIFEST_URL,
    cache_dir: str | None = None,
    include_prerelease: bool = False,
    spawn_background: bool = True,
) -> dict[str, Any]:
    """Zero-blocking passive update check for status/startup hooks.

    Never waits on the network: reads 24h local cache; when stale and enabled,
    schedules a silent daemon thread refresh for subsequent status calls.
    """
    if not is_auto_update_enabled(cache_dir):
        return {
            "auto_check_enabled": False,
            "source": "disabled",
            "local_version": local_version.lstrip("vV"),
            "update_available": False,
        }

    now = time.time()
    cpath = _cache_path(cache_dir)
    cached = _load_cache(cpath, now)
    if cached is not None:
        diff = compute_incremental_diff(cached, local_version, include_prerelease)
        notice: dict[str, Any] = {
            "auto_check_enabled": True,
            "source": "cache",
            "local_version": diff["local_version"],
            "latest_version": diff["latest_version"],
            "update_available": diff["update_available"],
            "releases_ahead": diff["releases_ahead"],
            "breaking_changes": diff["breaking_changes"],
            "history_complete": diff["history_complete"],
            "migration_required": diff["migration_required"],
            "compare_url": diff["compare_url"],
        }
        if diff["update_available"]:
            notice["hint"] = (
                f"brick-by-brick v{diff['latest_version']} is available (local v{diff['local_version']}). "
                "Run `b2b check-update` to inspect cumulative changes, or `b2b check-update --disable` to turn off reminders."
            )
        return notice

    global _BG_IN_FLIGHT
    if spawn_background:
        with _BG_LOCK:
            if not _BG_IN_FLIGHT:
                _BG_IN_FLIGHT = True
                t = threading.Thread(
                    target=_background_refresh,
                    args=(manifest_url, cpath),
                    name="b2b-update-refresh",
                    daemon=True,
                )
                t.start()

    return {
        "auto_check_enabled": True,
        "source": "background_refresh_started" if spawn_background else "cache_miss",
        "local_version": local_version.lstrip("vV"),
        "update_available": False,
    }


def check_for_updates(
    local_version: str = CURRENT_VERSION,
    manifest_url: str = DEFAULT_MANIFEST_URL,
    manifest_override: dict[str, Any] | None = None,
    cache_dir: str | None = None,
    use_cache: bool = True,
    include_prerelease: bool = False,
    allow_network: bool = True,
) -> dict[str, Any]:
    """Check for newer brick-by-brick versions with offline guard and 24h cache."""
    auto_enabled = is_auto_update_enabled(cache_dir)
    if manifest_override is not None:
        diff = compute_incremental_diff(manifest_override, local_version, include_prerelease)
        return {"ok": True, "source": "override", "auto_check_enabled": auto_enabled, **diff}

    now = time.time()
    cpath = _cache_path(cache_dir)
    if use_cache:
        cached = _load_cache(cpath, now)
        if cached is not None:
            diff = compute_incremental_diff(cached, local_version, include_prerelease)
            return {"ok": True, "source": "cache", "auto_check_enabled": auto_enabled, **diff}

    if not allow_network or not auto_enabled or is_network_disabled():
        return {
            "ok": True,
            "source": "offline_skipped",
            "auto_check_enabled": auto_enabled,
            "local_version": local_version.lstrip("vV"),
            "latest_version": None,
            "update_available": False,
            "releases_ahead": 0,
            "note": "Network update check disabled (offline mode).",
        }

    try:
        manifest = _fetch_manifest_url(manifest_url, timeout=NETWORK_TIMEOUT_SECONDS)
        if use_cache:
            _save_cache(cpath, manifest, now)
        diff = compute_incremental_diff(manifest, local_version, include_prerelease)
        return {"ok": True, "source": "network", "auto_check_enabled": auto_enabled, **diff}
    except Exception as exc:
        return {
            "ok": False,
            "source": "network_error",
            "auto_check_enabled": auto_enabled,
            "local_version": local_version.lstrip("vV"),
            "latest_version": None,
            "update_available": False,
            "error": str(exc)[:160],
        }
