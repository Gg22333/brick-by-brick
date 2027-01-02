#!/usr/bin/env python3
"""Modular Lite / Standard / Pro Profile & Pluggable Backend Configuration.

Persists per-project module selections in .b2b/config.json so users can freely mix
zero-dependency Lite defaults with opt-in Heavy adapters (vector/graph memory,
Git worktree snapshots, external verifiers, distributed leases, external redactors),
with automatic graceful fallback to Lite when optional dependencies are unavailable.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
from typing import Any

from pathlib import Path
from ledger_runtime import FileLock
from gate_state import atomic_json

CONFIG_VERSION = "2.7.0"

PROFILES: dict[str, dict[str, str]] = {
    "lite": {
        "track": "markdown_core",
        "memory_backend": "stdlib_bm25",
        "verifier_mode": "stdlib_rules",
        "lease_backend": "local_file",
        "snapshot_backend": "zip_checkpoint",
        "redaction_hook": "stdlib_regex",
        "routing_advisor": "static_rules",
    },
    "standard": {
        "track": "dual_track_mcp",
        "memory_backend": "stdlib_bm25",
        "verifier_mode": "stdlib_plus_external",
        "lease_backend": "local_file",
        "snapshot_backend": "git_worktree_or_zip",
        "redaction_hook": "stdlib_regex",
        "routing_advisor": "static_rules",
    },
    "pro": {
        "track": "dual_track_mcp_hooks",
        "memory_backend": "vector_or_graph_with_fallback",
        "verifier_mode": "stdlib_plus_external",
        "lease_backend": "distributed_or_local",
        "snapshot_backend": "git_worktree_or_zip",
        "redaction_hook": "external_or_regex",
        "routing_advisor": "telemetry_or_static",
    },
}

# Optional external requirement probes for Heavy modules (graceful fallback to Lite)
HEAVY_REQUIREMENTS: dict[str, dict[str, Any]] = {
    "git_worktree_or_zip": {"bin": "git", "fallback": "zip_checkpoint"},
    "vector_or_graph_with_fallback": {"py_any": ["chromadb", "qdrant_client", "neo4j"], "fallback": "stdlib_bm25"},
    "distributed_or_local": {"py_any": ["redis"], "fallback": "local_file"},
    "external_or_regex": {"bin": "gitleaks", "fallback": "stdlib_regex"},
    "telemetry_or_static": {"py_any": ["opentelemetry"], "fallback": "static_rules"},
}


def config_path(project_root: str) -> str:
    return os.path.join(os.path.abspath(project_root), ".b2b", "config.json")


def _probe_heavy_available(backend_name: str) -> bool:
    req = HEAVY_REQUIREMENTS.get(backend_name)
    if not req:
        return True
    if "bin" in req:
        return shutil.which(req["bin"]) is not None
    if "py_any" in req:
        return any(importlib.util.find_spec(mod) is not None for mod in req["py_any"])
    return True


def resolve_effective_modules(modules: dict[str, str]) -> dict[str, Any]:
    """Resolve requested module selections with automatic graceful fallback to Lite."""
    effective: dict[str, str] = {}
    fallbacks: dict[str, dict[str, str]] = {}
    for key, val in modules.items():
        if val in HEAVY_REQUIREMENTS and not _probe_heavy_available(val):
            fb = HEAVY_REQUIREMENTS[val]["fallback"]
            effective[key] = fb
            fallbacks[key] = {
                "requested": val,
                "effective": fb,
                "reason": "optional_dependency_unavailable",
            }
        else:
            effective[key] = val
    return {"effective_modules": effective, "fallbacks": fallbacks}


def config_lock(project_root):
    base = Path(project_root).resolve() / ".b2b"
    if base.resolve() != base or (base / "config.json").is_symlink():
        raise ValueError("Configuration must be a local file")
    base.mkdir(parents=True, exist_ok=True)
    return FileLock(base / ".config.lock", owner_id="config")


def read_config_for_update(project_root):
    path = Path(config_path(project_root))
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError("Invalid configuration, original preserved")
    return data


def save_profile_config(
    project_root: str,
    profile: str = "lite",
    module_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Write .b2b/config.json with chosen profile and optional per-module overrides."""
    prof = profile if profile in PROFILES else "lite"
    modules = dict(PROFILES[prof])
    if module_overrides:
        for k, v in module_overrides.items():
            if k in modules and isinstance(v, str) and v.strip():
                modules[k] = v.strip()

    resolved = resolve_effective_modules(modules)
    cfg = {
        "config_version": CONFIG_VERSION,
        "profile": prof,
        "requested_modules": modules,
        "effective_modules": resolved["effective_modules"],
        "fallbacks": resolved["fallbacks"],
    }
    path = config_path(project_root)
    with config_lock(project_root):
        atomic_json(path, {**read_config_for_update(project_root), **cfg})
    return {"config_path": path, **cfg}


def load_profile_config(project_root: str) -> dict[str, Any]:
    """Load .b2b/config.json or return resolved Lite default if absent."""
    path = config_path(project_root)
    if not os.path.isfile(path):
        modules = dict(PROFILES["lite"])
        resolved = resolve_effective_modules(modules)
        return {
            "config_path": path,
            "exists": False,
            "config_version": CONFIG_VERSION,
            "profile": "lite",
            "requested_modules": modules,
            "effective_modules": resolved["effective_modules"],
            "fallbacks": resolved["fallbacks"],
        }
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    req = data.get("requested_modules") or dict(PROFILES.get(data.get("profile", "lite"), PROFILES["lite"]))
    resolved = resolve_effective_modules(req)
    data["effective_modules"] = resolved["effective_modules"]
    data["fallbacks"] = resolved["fallbacks"]
    data["config_path"] = path
    data["exists"] = True
    return data
