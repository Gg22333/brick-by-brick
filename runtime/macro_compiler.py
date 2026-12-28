#!/usr/bin/env python3
"""Cross-Project Procedural Memory & Macro-Brick Compilation (v5.0.0, Pure Stdlib).

Compiles recurring verified DAG subgraphs and verification contracts into parameterized
reusable Playbooks under `recipes/compiled/<macro_id>.json`, turning repetitive slow
planning into deterministic muscle memory.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from typing import Any


_PLACEHOLDER_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def compile_macro_brick(
    project_root: str,
    *,
    macro_name: str,
    verified_bricks: list[dict[str, Any]],
    parameters: list[str] | None = None,
    min_verified_count: int = 1,
) -> dict[str, Any]:
    """Compile verified bricks into a parameterized Macro-Brick Playbook under `recipes/compiled/`."""
    eligible = [b for b in verified_bricks if b.get("verified", False)]
    if len(eligible) < int(min_verified_count):
        raise ValueError(
            f"Need at least {min_verified_count} verified bricks to compile macro; got {len(eligible)}"
        )

    slug = re.sub(r"[^a-z0-9_-]+", "_", macro_name.strip().lower()).strip("_") or "macro"
    digest = hashlib.sha256(
        json.dumps(eligible, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:8]
    macro_id = f"{slug}_{digest}"

    inferred_params: set[str] = set(parameters or [])
    steps: list[dict[str, Any]] = []
    for idx, b in enumerate(eligible, start=1):
        step_obj = {
            "step_seq": idx,
            "id_template": str(b.get("id", f"M{idx}")),
            "title_template": str(b.get("title", f"Step {idx}")),
            "depends_on": list(b.get("depends_on", [])),
            "owned_paths": list(b.get("owned_paths", [])),
            "verify_cmd": str(b.get("verify_cmd", "")),
        }
        raw_str = json.dumps(step_obj, ensure_ascii=False)
        for m in _PLACEHOLDER_RE.findall(raw_str):
            inferred_params.add(m)
        steps.append(step_obj)

    playbook = {
        "schema_version": "5.0",
        "macro_id": macro_id,
        "macro_name": macro_name,
        "compiled_ts": time.time(),
        "parameters": sorted(inferred_params),
        "steps": steps,
    }

    compiled_dir = os.path.join(os.path.abspath(project_root), "recipes", "compiled")
    os.makedirs(compiled_dir, exist_ok=True)
    out_path = os.path.join(compiled_dir, f"{macro_id}.json")
    tmp = f"{out_path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(playbook, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, out_path)
    playbook["output_path"] = out_path
    return playbook


def instantiate_macro(playbook_path: str, param_values: dict[str, str]) -> list[dict[str, Any]]:
    """Instantiate a compiled Macro-Brick Playbook with concrete parameter bindings."""
    with open(playbook_path, "r", encoding="utf-8") as fh:
        playbook = json.load(fh)

    required = set(playbook.get("parameters", []))
    missing = sorted(required - set(param_values.keys()))
    if missing:
        raise ValueError(f"Missing required macro parameters: {missing}")

    raw_steps = json.dumps(playbook.get("steps", []), ensure_ascii=False)
    for k, v in param_values.items():
        raw_steps = raw_steps.replace(f"{{{{{k}}}}}", str(v))
    return json.loads(raw_steps)
