#!/usr/bin/env python3
"""Adaptive Immune Antibody Library (`.b2b/antibodies.json`, v4.0.0, Zero-Dependency Lite Core).

Compiles previously intercepted drift, prompt-injection, test-tampering, and forbidden-command
patterns (from `DEAD_ENDS`) into static regex and Python AST antibody rules:
- O(1) / sub-millisecond zero-Token screening on subsequent turns (`BLOCKED_BY_ANTIBODY`).
- Automatic TTL / time-decay pruning so stale rules retire gracefully.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import time
from typing import Any


class AntibodyLibrary:
    """Zero-dependency persistent adaptive immune library (`.b2b/antibodies.json`)."""

    SCHEMA_VERSION = "4.0"

    def __init__(self, project_root: str, *, default_ttl_sec: float = 86400.0 * 30.0) -> None:
        self.project_root = os.path.abspath(project_root)
        self.path = os.path.join(self.project_root, ".b2b", "antibodies.json")
        self.default_ttl_sec = float(default_ttl_sec)
        self._data = self._load_or_init()

    def _load_or_init(self) -> dict[str, Any]:
        if os.path.isfile(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict) and isinstance(data.get("rules"), list):
                    return data
            except (OSError, json.JSONDecodeError):
                pass
        return {"schema_version": self.SCHEMA_VERSION, "rules": []}

    def save(self) -> str:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = f"{self.path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self._data, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, self.path)
        return self.path

    def compile_antibody(
        self,
        *,
        pattern: str,
        kind: str = "regex",
        category: str = "dead_end",
        reason: str = "",
        ttl_sec: float | None = None,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Compile a regex or AST-call antibody rule and persist it."""
        if kind not in ("regex", "ast_call"):
            raise ValueError(f"Unsupported antibody kind: {kind}")
        if kind == "regex":
            re.compile(pattern)  # validate regex upfront

        ts = float(now_ts if now_ts is not None else time.time())
        ttl = float(ttl_sec if ttl_sec is not None else self.default_ttl_sec)
        rule_id = "ab_" + hashlib.sha256(f"{kind}:{pattern}".encode("utf-8")).hexdigest()[:10]

        for existing in self._data["rules"]:
            if existing["rule_id"] == rule_id:
                existing["expires_at"] = ts + ttl
                existing["updated_ts"] = ts
                existing["reason"] = reason or existing.get("reason", "")
                self.save()
                return dict(existing)

        rule = {
            "rule_id": rule_id,
            "kind": kind,
            "pattern": pattern,
            "category": category,
            "reason": reason,
            "created_ts": ts,
            "updated_ts": ts,
            "expires_at": ts + ttl,
            "hits": 0,
        }
        self._data["rules"].append(rule)
        self.save()
        return dict(rule)

    def prune_stale_antibodies(self, *, now_ts: float | None = None) -> dict[str, Any]:
        """Remove expired antibody rules based on TTL time decay."""
        ts = float(now_ts if now_ts is not None else time.time())
        before = len(self._data["rules"])
        self._data["rules"] = [r for r in self._data["rules"] if float(r.get("expires_at", 0.0)) > ts]
        pruned = before - len(self._data["rules"])
        if pruned > 0:
            self.save()
        return {"before": before, "pruned": pruned, "remaining": len(self._data["rules"])}

    def screen_text(self, text: str, *, now_ts: float | None = None) -> dict[str, Any]:
        """Zero-Token millisecond regex screening against active antibodies."""
        ts = float(now_ts if now_ts is not None else time.time())
        matches: list[dict[str, Any]] = []
        dirty = False
        for rule in self._data["rules"]:
            if rule.get("kind") != "regex" or float(rule.get("expires_at", 0.0)) <= ts:
                continue
            if re.search(rule["pattern"], text or "", flags=re.IGNORECASE | re.MULTILINE):
                rule["hits"] = int(rule.get("hits", 0)) + 1
                dirty = True
                matches.append({
                    "rule_id": rule["rule_id"],
                    "category": rule["category"],
                    "reason": rule["reason"],
                })
        if dirty:
            self.save()
        return {
            "blocked": bool(matches),
            "status": "BLOCKED_BY_ANTIBODY" if matches else "CLEAN",
            "matches": matches,
        }

    def screen_python_ast(self, code: str, *, now_ts: float | None = None) -> dict[str, Any]:
        """Zero-Token Python AST screening for forbidden calls (e.g., `eval`, `os.system`)."""
        ts = float(now_ts if now_ts is not None else time.time())
        active_calls = {
            rule["pattern"]: rule
            for rule in self._data["rules"]
            if rule.get("kind") == "ast_call" and float(rule.get("expires_at", 0.0)) > ts
        }
        if not active_calls:
            return {"blocked": False, "status": "CLEAN", "matches": []}

        try:
            tree = ast.parse(code or "")
        except SyntaxError:
            return {"blocked": False, "status": "CLEAN", "matches": []}

        matches: list[dict[str, Any]] = []
        dirty = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            call_name = self._extract_call_name(node.func)
            if call_name in active_calls:
                rule = active_calls[call_name]
                rule["hits"] = int(rule.get("hits", 0)) + 1
                dirty = True
                matches.append({
                    "rule_id": rule["rule_id"],
                    "call": call_name,
                    "lineno": getattr(node, "lineno", 0),
                    "category": rule["category"],
                    "reason": rule["reason"],
                })
        if dirty:
            self.save()
        return {
            "blocked": bool(matches),
            "status": "BLOCKED_BY_ANTIBODY" if matches else "CLEAN",
            "matches": matches,
        }

    @staticmethod
    def _extract_call_name(func: ast.AST) -> str:
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            parent = AntibodyLibrary._extract_call_name(func.value)
            return f"{parent}.{func.attr}" if parent else func.attr
        return ""
