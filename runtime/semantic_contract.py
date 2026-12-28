#!/usr/bin/env python3
"""Zero-dependency Cross-File Interface Contract Digest & Semantic Conflict Detector (v2.9.0).

Detects semantic conflicts across parallel wave bricks even when they edit disjoint
owned_paths (e.g., Brick A renames or removes a function parameter that Brick B calls).
Uses Python `ast` for .py files and lightweight regex extraction for JS/TS/JSON files.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
from typing import Any


def _safe_resolve(root: str, rel: str) -> str:
    real_root = os.path.realpath(root)
    target = os.path.realpath(os.path.join(real_root, rel))
    if os.path.commonpath([real_root, target]) != real_root:
        raise ValueError(f"Path escapes project root: {rel}")
    return target


def extract_file_contract(abs_path: str) -> dict[str, Any]:
    """Extract exported symbols & signatures from a source/config file."""
    with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()
    ext = os.path.splitext(abs_path)[1].lower()
    symbols: dict[str, dict[str, Any]] = {}

    if ext == ".py":
        try:
            tree = ast.parse(text)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.name.startswith("_"):
                        continue
                    pos_args = [a.arg for a in node.args.args]
                    kwonly = [a.arg for a in node.args.kwonlyargs]
                    num_defaults = len(node.args.defaults)
                    required_pos = pos_args[: len(pos_args) - num_defaults] if num_defaults else pos_args
                    symbols[node.name] = {
                        "kind": "function",
                        "args": pos_args,
                        "required_args": required_pos,
                        "kwonly": kwonly,
                    }
                elif isinstance(node, ast.ClassDef):
                    if node.name.startswith("_"):
                        continue
                    methods = [
                        n.name
                        for n in node.body
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_")
                    ]
                    symbols[node.name] = {"kind": "class", "methods": sorted(methods)}
        except SyntaxError as e:
            return {"symbols": {}, "contract_hash": "", "parse_error": str(e)}
    elif ext in (".js", ".ts", ".mjs", ".jsx", ".tsx"):
        for m in re.finditer(r"export\s+(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(([^)]*)\)", text):
            args = [a.strip().split("=")[0].split(":")[0].strip() for a in m.group(2).split(",") if a.strip()]
            symbols[m.group(1)] = {"kind": "function", "args": args, "required_args": args}
        for m in re.finditer(r"export\s+(?:const|let|var|class)\s+([A-Za-z0-9_$]+)", text):
            symbols.setdefault(m.group(1), {"kind": "export"})
    elif ext == ".json":
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                for k in sorted(obj.keys()):
                    symbols[str(k)] = {"kind": "json_key", "type": type(obj[k]).__name__}
        except json.JSONDecodeError as e:
            return {"symbols": {}, "contract_hash": "", "parse_error": str(e)}

    digest = hashlib.sha256(json.dumps(symbols, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    return {"symbols": symbols, "contract_hash": digest, "parse_error": None}


def capture_contract_baseline(project_root: str, rel_files: list[str]) -> dict[str, dict[str, Any]]:
    """Capture a baseline contract digest map for a list of workspace files."""
    root = os.path.abspath(project_root)
    baseline: dict[str, dict[str, Any]] = {}
    for rel in sorted(set(rel_files)):
        abs_p = _safe_resolve(root, rel)
        if os.path.isfile(abs_p):
            baseline[rel.replace("\\", "/")] = extract_file_contract(abs_p)
    return baseline


def detect_semantic_conflicts(
    project_root: str,
    baseline: dict[str, dict[str, Any]],
    rel_files: list[str] | None = None,
) -> dict[str, Any]:
    """Compare current exported contracts against baseline and flag breaking semantic drift."""
    root = os.path.abspath(project_root)
    targets = sorted(set((rel_files or []) + list((baseline or {}).keys())))
    conflicts: list[dict[str, Any]] = []
    unchanged: list[str] = []
    compatible_changes: list[str] = []

    for rel in targets:
        norm_rel = rel.replace("\\", "/")
        old_info = (baseline or {}).get(norm_rel)
        if old_info is None:
            continue
        abs_p = _safe_resolve(root, norm_rel)
        if not os.path.isfile(abs_p):
            conflicts.append({"file": norm_rel, "kind": "EXPORTED_FILE_DELETED", "symbol": "*"})
            continue
        new_info = extract_file_contract(abs_p)
        if new_info.get("parse_error"):
            conflicts.append({"file": norm_rel, "kind": "PARSE_ERROR", "error": new_info["parse_error"]})
            continue
        if new_info["contract_hash"] == old_info.get("contract_hash"):
            unchanged.append(norm_rel)
            continue

        old_syms = old_info.get("symbols") or {}
        new_syms = new_info.get("symbols") or {}
        file_had_break = False

        for sym_name, old_spec in old_syms.items():
            if sym_name not in new_syms:
                conflicts.append({
                    "file": norm_rel,
                    "kind": "SYMBOL_REMOVED",
                    "symbol": sym_name,
                })
                file_had_break = True
                continue
            new_spec = new_syms[sym_name]
            if old_spec.get("kind") == "function" and new_spec.get("kind") == "function":
                old_req = old_spec.get("required_args") or []
                new_req = new_spec.get("required_args") or []
                old_args = old_spec.get("args") or []
                new_args = new_spec.get("args") or []
                # Breaking if new required args added, or existing positional arg names removed/reordered
                if len(new_req) > len(old_req) or any(a not in new_args for a in old_req):
                    conflicts.append({
                        "file": norm_rel,
                        "kind": "BREAKING_SIGNATURE_CHANGE",
                        "symbol": sym_name,
                        "old_required_args": old_req,
                        "new_required_args": new_req,
                    })
                    file_had_break = True
            elif old_spec.get("kind") == "class" and new_spec.get("kind") == "class":
                removed_methods = sorted(set(old_spec.get("methods") or []) - set(new_spec.get("methods") or []))
                if removed_methods:
                    conflicts.append({
                        "file": norm_rel,
                        "kind": "CLASS_METHODS_REMOVED",
                        "symbol": sym_name,
                        "removed_methods": removed_methods,
                    })
                    file_had_break = True

        if not file_had_break:
            compatible_changes.append(norm_rel)

    return {
        "ok": len(conflicts) == 0,
        "conflict_count": len(conflicts),
        "conflicts": conflicts,
        "unchanged_files": unchanged,
        "compatible_changes": compatible_changes,
    }
