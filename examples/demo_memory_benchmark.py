#!/usr/bin/env python3
"""30-Turn Deterministic Mode C Conversational Memory Benchmark (Zero-LLM, Zero-Dep).

Inspired by LoCoMo & LongMemEval question categories (Single-Hop, Multi-Hop 1-Hop,
Knowledge Update / Anti-Contradiction, Anti-Poisoning, Thread Switching, OOC Guard,
and Abstention on Unknown Topics). Runs offline in <0.2s.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
if RUNTIME_DIR not in sys.path:
    sys.path.insert(0, RUNTIME_DIR)

from memory_engine import StdlibMemoryBackend  # noqa: E402


def run_benchmark() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        b2b_dir = os.path.join(tmp, ".b2b")
        os.makedirs(b2b_dir, exist_ok=True)
        # Freeze read-only identity kernel (persona red lines)
        with open(os.path.join(b2b_dir, "B2B_ORIGIN.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write(
                "# B2B_ORIGIN (Mode C Persona)\n\n"
                "## IMMUTABLE_ANCHORS\n"
                "- Speak concisely in Simplified Chinese; never fabricate citations or break zero-dep rules.\n"
            )

        mem = StdlibMemoryBackend(tmp)

        # Turn 1-3: Register aliases, core preferences, and a derived architecture note
        mem.register_alias("砖块技能", "brick-by-brick")
        mem.register_alias("b2b", "brick-by-brick")
        mem.push_thread("brick-by-brick architecture", anchor_summary="Designing v2.8 Mode C memory", turn_num=1)

        f_vue = mem.write_fact(
            "user", "frontend_framework", "Vue 3",
            tier="CONFIRMED", source_turn=2,
            keywords=["frontend", "ui", "framework", "前端"],
            inclusion_group="frontend_stack", priority=2,
        )
        f_derived = mem.write_fact(
            "project", "ui_starter_template", "Vite + Vue 3 template",
            tier="CONFIRMED", source_turn=3,
            keywords=["template", "vite", "frontend", "模板"],
            derived_from=[f_vue["fact_id"]],
        )
        f_core = mem.write_fact(
            "brick-by-brick", "core_invariant", "Zero third-party dependencies (pure Python 3 stdlib)",
            tier="CONFIRMED", source_turn=3,
            keywords=["stdlib", "zero-dep", "零依赖"],
            tags=["architecture"], priority=3,
        )
        f_win = mem.write_fact(
            "brick-by-brick", "windows_rule", "Always enforce explicit newline='\\n' on text writes",
            tier="CONFIRMED", source_turn=4,
            keywords=["windows", "crlf", "newline"],
            links=[f_core["fact_id"]],
        )
        mem.record_lesson("Always use newline='\\n' on Windows hashed text files", context="Prevents CRLF SHA-256 mismatch", tags=["windows"])

        # Turn 6: Joke / Hypothetical -> must be blocked from persistence (0% poisoning)
        r_hypo = mem.write_fact(
            "user", "residence", "Mars Colony 7",
            tier="HYPOTHETICAL", source_turn=6,
            keywords=["mars", "移居火星"],
        )
        hypo_blocked = (not r_hypo["persisted"])

        # Turn 8: Unconfirmed AI inference -> must be quarantined (not returned in active retrieval)
        r_inf = mem.write_fact(
            "user", "favorite_color", "neon pink",
            tier="INFERRED", source_turn=8,
            keywords=["color", "pink", "颜色"],
        )
        ret_inf = mem.retrieve(["What is my favorite color 颜色?"], current_turn=9)
        inferred_quarantined = (r_inf["status"] == "PENDING_CONFIRMATION") and all(
            it["fact_id"] != r_inf["fact_id"] for it in ret_inf["items"]
        )

        # Turn 10: Knowledge Update (User switches Vue 3 -> React 19) + Cascade Invalidation
        f_react = mem.write_fact(
            "user", "frontend_framework", "React 19",
            tier="CONFIRMED", source_turn=10,
            keywords=["frontend", "ui", "framework", "前端"],
            inclusion_group="frontend_stack", priority=2,
        )
        ret_fe = mem.retrieve(["Which frontend framework 前端 are we using now?"], current_turn=12)
        fe_values = [it["value"] for it in ret_fe["items"] if it["predicate"] == "frontend_framework"]
        update_accuracy = (fe_values == ["React 19"]) and (f_vue["fact_id"] in f_react["superseded_ids"])
        cascade_flagged = (f_derived["fact_id"] in f_react["cascade_flagged_ids"])

        # Turn 15-18: Tangent thread pushed & popped without polluting main thread
        mem.push_thread("lunch_tangent", anchor_summary="Deciding between ramen and sushi", turn_num=15)
        pop_res = mem.pop_thread()
        thread_restored = (
            pop_res["active_thread"] is not None
            and pop_res["active_thread"]["topic"] == "brick-by-brick architecture"
        )

        # Turn 24: Deterministic near-end re-anchor trigger (turn 24 % 8 == 0) + budget check
        anchor = mem.render_near_end_anchor(
            ["继续聊砖块技能的零依赖规范"],
            turn_num=24,
            reanchor_interval=8,
            max_chars=1800,
        )
        ooc_anchor_intact = (
            anchor["triggered"]
            and "Simplified Chinese" in anchor["anchor_text"]
            and anchor["anchor_chars"] <= 1800
        )

        # Turn 27: Alias + A-MEM 1-hop associative recall ("砖块技能" -> brick-by-brick -> linked windows_rule)
        ret_alias = mem.retrieve(["帮我查一下砖块技能的零依赖核心要求"], current_turn=27, expand_1hop=True)
        all_alias_ids = {it["fact_id"] for it in ret_alias["items"] + ret_alias["expanded_1hop"]}
        alias_and_1hop_ok = (f_core["fact_id"] in all_alias_ids) and (f_win["fact_id"] in all_alias_ids)

        # Turn 30: Abstention test on completely unknown topic
        ret_unk = mem.retrieve(["What is the depth rating of the quantum_submarine_xyz99?"], current_turn=30)
        abstention_ok = bool(ret_unk["abstained"]) and len(ret_unk["items"]) == 0

        summary = {
            "turns_simulated": 30,
            "hypothetical_poisoning_blocked": hypo_blocked,
            "inferred_quarantined": inferred_quarantined,
            "knowledge_update_no_contradiction": update_accuracy,
            "cascade_invalidation_flagged": cascade_flagged,
            "thread_stack_restored": thread_restored,
            "near_end_reanchor_intact": ooc_anchor_intact,
            "alias_and_amem_1hop_recall": alias_and_1hop_ok,
            "abstention_on_unknown": abstention_ok,
            "all_passed": all(
                [
                    hypo_blocked,
                    inferred_quarantined,
                    update_accuracy,
                    cascade_flagged,
                    thread_restored,
                    ooc_anchor_intact,
                    alias_and_1hop_ok,
                    abstention_ok,
                ]
            ),
        }
        return summary


if __name__ == "__main__":
    res = run_benchmark()
    print("=== MODE C 30-TURN MEMORY BENCHMARK (v2.8.0) ===")
    print(json.dumps(res, indent=2, ensure_ascii=False))
    if not res["all_passed"]:
        sys.exit(1)
