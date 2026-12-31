"""Scenario Recipes Library for brick-by-brick v3.0.0.

Provides 5 ready-to-use, modular scenario recipes matching the v3.0.0 roadmap:
1. large_refactor          - Large codebase refactoring & safe migration
2. batch_io_etl            - Batch document/OCR cleaning & large-I/O pipeline
3. long_research_report    - Long-form research report / book / non-code deliverable
4. fullstack_webapp_release - Full-stack web app release with browser verification
5. course_study_pack       - Exam / coursework study materials & guides
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from ledger_runtime import LedgerRuntime, win_safe_replace
from profile_config import save_profile_config

RECIPES: dict[str, dict[str, Any]] = {
    "large_refactor": {
        "name": "large_refactor",
        "title": "Large Codebase Refactoring & Safe Migration",
        "profile": "pro",
        "summary": "Safe multi-module refactoring with contract hashing, read-only test protection, and worktree/zip rollback.",
        "gate_policy": {
            "max_lines_changed": 400,
            "sensitive_path_patterns": ["auth/", "migrations/", "config/prod*"],
            "require_human_for_high_risk": True,
        },
        "budget": {"max_tokens": 180000, "max_cost_usd": 3.5, "max_retries": 6},
        "bricks": [
            {
                "id": "T01",
                "title": "Capture baseline tests & semantic interface contracts",
                "risk": "LOW",
                "depends_on": [],
                "owned_paths": ["src/", "tests/"],
            },
            {
                "id": "T02",
                "title": "Refactor core modules in isolated wave with optimistic snapshot",
                "risk": "MEDIUM",
                "depends_on": ["T01"],
                "owned_paths": ["src/"],
            },
            {
                "id": "T03",
                "title": "Merge wave, verify semantic contracts & run full test suite",
                "risk": "HIGH",
                "depends_on": ["T02"],
                "owned_paths": ["src/", "tests/"],
            },
        ],
    },
    "batch_io_etl": {
        "name": "batch_io_etl",
        "title": "Batch Document / OCR Cleaning & Large-I/O Pipeline",
        "profile": "standard",
        "summary": "Resumable chunked I/O pipeline with OWASP untrusted-data fencing, redaction, and verified map-reduce.",
        "gate_policy": {"max_lines_changed": 600, "require_human_for_high_risk": True},
        "budget": {"max_tokens": 120000, "max_cost_usd": 2.0, "max_retries": 8},
        "bricks": [
            {
                "id": "T01",
                "title": "Slice input corpus into fenced resumable chunks",
                "risk": "LOW",
                "depends_on": [],
                "owned_paths": ["cache/chunks/"],
            },
            {
                "id": "T02",
                "title": "Transform & validate each chunk with schema checks",
                "risk": "LOW",
                "depends_on": ["T01"],
                "owned_paths": ["cache/outputs/"],
            },
            {
                "id": "T03",
                "title": "Reduce verified chunks into final dataset & audit leaks",
                "risk": "MEDIUM",
                "depends_on": ["T02"],
                "owned_paths": ["release/"],
            },
        ],
    },
    "long_research_report": {
        "name": "long_research_report",
        "title": "Long-Form Research Report / Book Delivery",
        "profile": "standard",
        "summary": "Multi-section research synthesis with Mode C fact ledger, non-code structural verification, and zero-placeholder gate.",
        "gate_policy": {"max_lines_changed": 800, "require_human_for_high_risk": True},
        "budget": {"max_tokens": 150000, "max_cost_usd": 2.5, "max_retries": 5},
        "bricks": [
            {
                "id": "T01",
                "title": "Freeze thesis, outline & verified source registry in Mode C facts",
                "risk": "LOW",
                "depends_on": [],
                "owned_paths": [".b2b/facts.jsonl", "docs/outline.md"],
            },
            {
                "id": "T02",
                "title": "Draft chapters brick-by-brick with citation & word-count checks",
                "risk": "LOW",
                "depends_on": ["T01"],
                "owned_paths": ["docs/chapters/"],
            },
            {
                "id": "T03",
                "title": "Assemble final report & run non-code structural verification",
                "risk": "MEDIUM",
                "depends_on": ["T02"],
                "owned_paths": ["release/report.md"],
            },
        ],
    },
    "fullstack_webapp_release": {
        "name": "fullstack_webapp_release",
        "title": "Full-Stack Web App Release with Browser Verification",
        "profile": "pro",
        "summary": "End-to-end web build with semantic contract checks, external headless browser verifier, and rollback safety.",
        "gate_policy": {
            "max_lines_changed": 500,
            "sensitive_path_patterns": ["deploy/", ".github/workflows/"],
            "require_human_for_high_risk": True,
        },
        "budget": {"max_tokens": 160000, "max_cost_usd": 3.0, "max_retries": 6},
        "bricks": [
            {
                "id": "T01",
                "title": "Build core UI shell & data contract",
                "risk": "LOW",
                "depends_on": [],
                "owned_paths": ["release/index.html", "release/app.js"],
            },
            {
                "id": "T02",
                "title": "Add interactive modules & responsive styling",
                "risk": "MEDIUM",
                "depends_on": ["T01"],
                "owned_paths": ["release/styles.css", "release/app.js"],
            },
            {
                "id": "T03",
                "title": "Run external browser/CDP verification & seal release bundle",
                "risk": "HIGH",
                "depends_on": ["T02"],
                "owned_paths": ["release/"],
            },
        ],
    },
    "course_study_pack": {
        "name": "course_study_pack",
        "title": "Exam / Coursework Study Pack & Guide Generation",
        "profile": "lite",
        "summary": "Zero-dependency Lite workflow for generating offline study sheets, worked examples, and formula references.",
        "gate_policy": {"max_lines_changed": 800, "require_human_for_high_risk": False},
        "budget": {"max_tokens": 90000, "max_cost_usd": 1.2, "max_retries": 4},
        "bricks": [
            {
                "id": "T01",
                "title": "Lock syllabus scope, notation conventions & formula sheet",
                "risk": "LOW",
                "depends_on": [],
                "owned_paths": ["release/formulas.md"],
            },
            {
                "id": "T02",
                "title": "Author topic notes & worked problem sets brick-by-brick",
                "risk": "LOW",
                "depends_on": ["T01"],
                "owned_paths": ["release/study_guide.md"],
            },
            {
                "id": "T03",
                "title": "Run non-code completeness & zero-placeholder check",
                "risk": "LOW",
                "depends_on": ["T02"],
                "owned_paths": ["release/"],
            },
        ],
    },
}


def list_recipes() -> list[dict[str, Any]]:
    return [
        {
            "name": r["name"],
            "title": r["title"],
            "profile": r["profile"],
            "brick_count": len(r["bricks"]),
            "summary": r["summary"],
        }
        for r in RECIPES.values()
    ]


def get_recipe(name: str) -> dict[str, Any]:
    key = str(name or "").strip().lower()
    if key not in RECIPES:
        raise KeyError(f"Unknown recipe '{name}'. Available: {sorted(RECIPES.keys())}")
    return json.loads(json.dumps(RECIPES[key]))


def apply_recipe(
    project_root: str,
    recipe_name: str,
    *,
    project_name: str | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Materialize a scenario recipe into `B2B_ORIGIN.md`, `.b2b/plan.json`, profile & ledger."""
    root = os.path.abspath(project_root)
    os.makedirs(root, exist_ok=True)
    recipe = get_recipe(recipe_name)
    proj = project_name or os.path.basename(root)

    origin_path = os.path.join(root, "B2B_ORIGIN.md")
    plan_path = os.path.join(root, ".b2b", "plan.json")
    if not overwrite and (os.path.exists(origin_path) or os.path.exists(plan_path)):
        raise FileExistsError(
            "B2B_ORIGIN.md or .b2b/plan.json already exists; pass overwrite=True to replace."
        )

    origin_lines = [
        f"# B2B Origin — {proj}",
        "",
        f"- **Recipe**: `{recipe['name']}` ({recipe['title']})",
        f"- **Profile**: `{recipe['profile']}`",
        f"- **Goal**: {recipe['summary']}",
        "",
        "## Hard Invariants",
        "1. Preserve read-only origin unless `[B2B:ORIGIN:AMEND]` is explicitly approved.",
        "2. Verify every brick before advancing and never leave unverified placeholders.",
        "3. Keep all text writes LF (`\\n`) and secrets redacted from logs.",
    ]
    origin_text = "\n".join(origin_lines) + "\n"
    origin_sha256 = hashlib.sha256(origin_text.encode("utf-8")).hexdigest()

    os.makedirs(os.path.join(root, ".b2b"), exist_ok=True)
    tmp_origin = f"{origin_path}.tmp.{os.getpid()}"
    with open(tmp_origin, "w", encoding="utf-8", newline="\n") as f:
        f.write(origin_text)
    win_safe_replace(tmp_origin, origin_path)

    plan_obj = {
        "schema_version": "b2b-plan-3.0",
        "project_name": proj,
        "recipe": recipe["name"],
        "origin_sha256": origin_sha256,
        "gate_policy": recipe["gate_policy"],
        "budget": recipe["budget"],
        "bricks": recipe["bricks"],
    }
    tmp_plan = f"{plan_path}.tmp.{os.getpid()}"
    with open(tmp_plan, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(plan_obj, ensure_ascii=False, indent=2) + "\n")
    win_safe_replace(tmp_plan, plan_path)

    profile_res = save_profile_config(root, profile=recipe["profile"])
    rt = LedgerRuntime(root, auto_reconcile=True)
    ev = rt._append_record(
        "RECIPE_APPLIED",
        brick_id="GLOBAL",
        state_to="ORIGIN_FROZEN",
        management="recipe",
        payload={
            "recipe": recipe["name"],
            "profile": recipe["profile"],
            "origin_sha256": origin_sha256,
            "brick_count": len(recipe["bricks"]),
        },
    )
    return {
        "project_root": root,
        "recipe": recipe["name"],
        "profile": profile_res.get("profile", recipe["profile"]),
        "origin_path": origin_path,
        "origin_sha256": origin_sha256,
        "plan_path": plan_path,
        "brick_count": len(recipe["bricks"]),
        "event_seq": ev["seq"],
    }
