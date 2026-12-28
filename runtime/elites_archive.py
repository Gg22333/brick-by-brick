#!/usr/bin/env python3
"""MAP-Elites 2D Quality-Diversity Archive & `# EVOLVE-BLOCK` Protected Region Enforcer (v3.5.0).

Pure Python 3 stdlib implementation:
- MAP-Elites 2D grid persisted in `.b2b/elites_grid.json` (`schema_version: "3.5"`):
  retains the highest-fitness candidate per `(bin_x, bin_y)` niche (e.g. complexity/cost vs.
  coverage/performance) so hard tasks avoid mode collapse.
- `# EVOLVE-BLOCK-START[:name]` ... `# EVOLVE-BLOCK-END` protected region parser & patcher:
  restricts automated mutations strictly to declared blocks and enforces zero byte modification
  outside those blocks (`EVOLVE_BOUNDARY_VIOLATION` fail-closed).
- Adversarial Red-Team reproducible scoring helper: only mechanically reproduced findings
  earn positive score, eliminating self-review collusion and nitpick spam.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any


_START_RE = re.compile(r"^[ \t]*#[ \t]*EVOLVE-BLOCK-START(?::([A-Za-z0-9_.-]+))?[ \t]*$")
_END_RE = re.compile(r"^[ \t]*#[ \t]*EVOLVE-BLOCK-END(?::([A-Za-z0-9_.-]+))?[ \t]*$")


class EvolveBoundaryViolation(ValueError):
    """Raised when a candidate patch attempts to modify bytes outside `# EVOLVE-BLOCK`."""


def parse_evolve_blocks(source_text: str) -> list[dict[str, Any]]:
    """Parse all `# EVOLVE-BLOCK-START` .. `# EVOLVE-BLOCK-END` regions in source_text."""
    lines = source_text.splitlines(keepends=True)
    blocks: list[dict[str, Any]] = []
    open_block: dict[str, Any] | None = None
    auto_idx = 0

    for idx, line in enumerate(lines):
        m_start = _START_RE.match(line.rstrip("\r\n"))
        if m_start:
            if open_block is not None:
                raise EvolveBoundaryViolation(f"Nested EVOLVE-BLOCK-START at line {idx + 1}")
            auto_idx += 1
            name = m_start.group(1) or f"block_{auto_idx}"
            open_block = {"name": name, "start_line": idx, "body_start": idx + 1}
            continue
        m_end = _END_RE.match(line.rstrip("\r\n"))
        if m_end:
            if open_block is None:
                raise EvolveBoundaryViolation(f"Unmatched EVOLVE-BLOCK-END at line {idx + 1}")
            end_name = m_end.group(1)
            if end_name and end_name != open_block["name"]:
                raise EvolveBoundaryViolation(
                    f"Mismatched EVOLVE-BLOCK-END:{end_name} for {open_block['name']} at line {idx + 1}"
                )
            open_block["end_line"] = idx
            open_block["body"] = "".join(lines[open_block["body_start"] : idx])
            blocks.append(open_block)
            open_block = None

    if open_block is not None:
        raise EvolveBoundaryViolation(f"Unclosed EVOLVE-BLOCK-START:{open_block['name']}")
    return blocks


def _strip_evolve_bodies(source_text: str) -> bytes:
    """Return exact UTF-8 bytes of everything OUTSIDE `# EVOLVE-BLOCK` bodies (markers included)."""
    lines = source_text.splitlines(keepends=True)
    blocks = parse_evolve_blocks(source_text)
    if not blocks:
        return source_text.encode("utf-8")

    outside_parts: list[str] = []
    cursor = 0
    for blk in blocks:
        outside_parts.extend(lines[cursor : blk["body_start"]])
        outside_parts.append(f"<<EVOLVE_SLOT:{blk['name']}>>")
        cursor = blk["end_line"]
    outside_parts.extend(lines[cursor:])
    return "".join(outside_parts).encode("utf-8")


def verify_outside_bytes_unchanged(original_text: str, candidate_text: str) -> tuple[bool, str]:
    """Verify strictly zero byte modification outside `# EVOLVE-BLOCK` regions."""
    try:
        orig_outside = _strip_evolve_bodies(original_text)
        cand_outside = _strip_evolve_bodies(candidate_text)
    except EvolveBoundaryViolation as exc:
        return False, f"EVOLVE_BOUNDARY_VIOLATION: {exc}"

    if orig_outside != cand_outside:
        return False, "EVOLVE_BOUNDARY_VIOLATION: bytes outside # EVOLVE-BLOCK were modified"
    return True, "OK: outside bytes strictly identical"


def apply_evolve_patch(original_text: str, block_replacements: dict[str, str]) -> str:
    """Apply replacements strictly inside named `# EVOLVE-BLOCK` regions and verify boundary."""
    blocks = parse_evolve_blocks(original_text)
    if not blocks:
        raise EvolveBoundaryViolation("No # EVOLVE-BLOCK markers found in target file")

    known = {b["name"] for b in blocks}
    unknown = sorted(set(block_replacements.keys()) - known)
    if unknown:
        raise EvolveBoundaryViolation(f"Unknown EVOLVE-BLOCK names: {unknown}")

    lines = original_text.splitlines(keepends=True)
    out: list[str] = []
    cursor = 0
    for blk in blocks:
        out.extend(lines[cursor : blk["body_start"]])
        if blk["name"] in block_replacements:
            replacement = block_replacements[blk["name"]]
            if replacement and not replacement.endswith("\n"):
                replacement += "\n"
            out.append(replacement)
        else:
            out.extend(lines[blk["body_start"] : blk["end_line"]])
        cursor = blk["end_line"]
    out.extend(lines[cursor:])
    patched = "".join(out)

    ok, detail = verify_outside_bytes_unchanged(original_text, patched)
    if not ok:
        raise EvolveBoundaryViolation(detail)
    return patched


def score_red_team_finding(
    finding_id: str,
    *,
    reproduced_by_gate: bool,
    severity: float = 1.0,
) -> dict[str, Any]:
    """Adversarial Red-Team scoring: ONLY mechanically reproduced findings earn credit."""
    sev = max(0.0, min(5.0, float(severity)))
    score = round(sev, 4) if reproduced_by_gate else 0.0
    return {
        "finding_id": finding_id,
        "reproduced_by_gate": bool(reproduced_by_gate),
        "awarded_score": score,
        "verdict": "ACCEPTED_REPRODUCED" if reproduced_by_gate else "REJECTED_UNREPRODUCED",
    }


class MapElitesArchive:
    """Pure-JSON 2D Quality-Diversity MAP-Elites Archive (`.b2b/elites_grid.json`)."""

    SCHEMA_VERSION = "3.5"

    def __init__(
        self,
        project_root: str,
        *,
        axis_x_name: str = "complexity",
        axis_y_name: str = "coverage",
        bins_x: int = 5,
        bins_y: int = 5,
    ) -> None:
        self.project_root = os.path.abspath(project_root)
        self.grid_path = os.path.join(self.project_root, ".b2b", "elites_grid.json")
        self.bins_x = max(2, int(bins_x))
        self.bins_y = max(2, int(bins_y))
        self._data = self._load_or_init(axis_x_name, axis_y_name)

    def _load_or_init(self, axis_x_name: str, axis_y_name: str) -> dict[str, Any]:
        if os.path.isfile(self.grid_path):
            try:
                with open(self.grid_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict) and isinstance(data.get("cells"), dict):
                    return data
            except (OSError, json.JSONDecodeError):
                pass
        return {
            "schema_version": self.SCHEMA_VERSION,
            "axis_x": axis_x_name,
            "axis_y": axis_y_name,
            "bins_x": self.bins_x,
            "bins_y": self.bins_y,
            "cells": {},
        }

    def save(self) -> str:
        os.makedirs(os.path.dirname(self.grid_path), exist_ok=True)
        tmp = f"{self.grid_path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self._data, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, self.grid_path)
        return self.grid_path

    def _bin_index(self, value: float, num_bins: int) -> int:
        clamped = max(0.0, min(0.999999, float(value)))
        return int(clamped * num_bins)

    def insert_candidate(
        self,
        candidate_id: str,
        *,
        fitness: float,
        behavior_x: float,
        behavior_y: float,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert candidate into its `(bx, by)` niche if empty or strictly fitter."""
        bx = self._bin_index(behavior_x, self._data["bins_x"])
        by = self._bin_index(behavior_y, self._data["bins_y"])
        cell_key = f"{bx}:{by}"
        cells = self._data["cells"]
        existing = cells.get(cell_key)
        fit = round(float(fitness), 6)

        if existing is None or fit > float(existing.get("fitness", -1e9)):
            digest = hashlib.sha256(
                json.dumps(payload or {}, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()[:12]
            entry = {
                "candidate_id": candidate_id,
                "fitness": fit,
                "behavior_x": round(float(behavior_x), 4),
                "behavior_y": round(float(behavior_y), 4),
                "cell": cell_key,
                "payload_sha256": digest,
                "payload": payload or {},
                "selections": 0,
            }
            cells[cell_key] = entry
            self.save()
            return {"accepted": True, "replaced": existing is not None, "cell": cell_key, "entry": entry}

        return {"accepted": False, "replaced": False, "cell": cell_key, "incumbent_fitness": existing["fitness"]}

    def select_parent(self, strategy: str = "elites") -> dict[str, Any] | None:
        """Select a parent candidate (`elites` = highest fitness; `curiosity` = least selected niche)."""
        cells = self._data["cells"]
        if not cells:
            return None
        items = list(cells.values())
        if strategy == "curiosity":
            chosen = min(items, key=lambda c: (int(c.get("selections", 0)), -float(c.get("fitness", 0.0)), c["cell"]))
        else:
            chosen = max(items, key=lambda c: (float(c.get("fitness", 0.0)), -int(c.get("selections", 0)), c["cell"]))
        chosen["selections"] = int(chosen.get("selections", 0)) + 1
        self.save()
        return dict(chosen)

    def summary(self) -> dict[str, Any]:
        cells = self._data["cells"]
        total_cells = self._data["bins_x"] * self._data["bins_y"]
        best = max((float(c["fitness"]) for c in cells.values()), default=0.0)
        return {
            "schema_version": self.SCHEMA_VERSION,
            "occupied_niches": len(cells),
            "total_niches": total_cells,
            "coverage_ratio": round(len(cells) / max(1, total_cells), 4),
            "best_fitness": round(best, 6),
        }
