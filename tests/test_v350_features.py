#!/usr/bin/env python3
"""Tests for brick-by-brick v3.5.0: Swarm Speculation, Pheromone/PID Thermostat & MAP-Elites."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
for _p in (REPO_ROOT, RUNTIME_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from elites_archive import (  # noqa: E402
    EvolveBoundaryViolation,
    MapElitesArchive,
    apply_evolve_patch,
    parse_evolve_blocks,
    score_red_team_finding,
    verify_outside_bytes_unchanged,
)
from ledger_runtime import LedgerRuntime  # noqa: E402
from pheromone_thermostat import PheromoneThermostat  # noqa: E402
from swarm_speculator import SpeculativeBranch, SpeculativeStep, SwarmSpeculator  # noqa: E402


class TestV350SwarmControlAndEvolution(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="b2b_v350_")

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_01_swarm_speculator_isolated_staging_spatial_rescue_and_suffix_rollback(self) -> None:
        spec = SwarmSpeculator(self.root, initial_k=3, max_k=4)
        primary = SpeculativeBranch(
            branch_id="primary",
            steps=[
                SpeculativeStep("S1", "B1", {"a.txt": "ok1"}),
                SpeculativeStep("S2", "B2", {"b.txt": "bad2"}),
                SpeculativeStep("S3", "B3", {"c.txt": "tail3"}),
            ],
        )
        alt = SpeculativeBranch(
            branch_id="alt_rescue",
            steps=[
                SpeculativeStep("A1", "B1", {"a.txt": "ok1"}),
                SpeculativeStep("A2", "B2", {"b.txt": "good2"}),
                SpeculativeStep("A3", "B3", {"c.txt": "tail3"}),
            ],
            priority=2.0,
        )

        def verifier(step: SpeculativeStep, staged_dir: str) -> tuple[bool, str]:
            # Verify file exists inside isolated staging dir, NOT yet in release/
            for rel, content in step.draft_artifacts.items():
                p = os.path.join(staged_dir, rel)
                if not os.path.isfile(p):
                    return False, "missing staged file"
                if "bad" in content:
                    return False, "bad content"
            return True, "ok"

        # 1. Spatial branch-list rescue promotes A2 instead of rolling back S3
        res = spec.execute_wave(primary, verifier, alternatives=[alt])
        self.assertEqual(res["committed_steps"], ["S1", "A2", "S3"])
        self.assertEqual(res["rescued_by_branch"], "alt_rescue")
        self.assertEqual(res["rolled_back_suffix"], [])
        self.assertTrue(os.path.isfile(os.path.join(self.root, "release", "b.txt")))

        # 2. Without alternatives, mismatch at S2 commits prefix S1 and rolls back only suffix [S2, S3]
        release2 = os.path.join(self.root, "release_suffix")
        res2 = spec.execute_wave(primary, verifier, alternatives=[], commit_target_dir=release2)
        self.assertEqual(res2["committed_steps"], ["S1"])
        self.assertEqual(res2["rolled_back_suffix"], ["S2", "S3"])
        self.assertTrue(os.path.isfile(os.path.join(release2, "a.txt")))
        self.assertFalse(os.path.exists(os.path.join(release2, "b.txt")))
        self.assertFalse(os.path.exists(os.path.join(release2, "c.txt")))

    def test_02_swarm_speculator_appendix_b_kill_switch(self) -> None:
        spec = SwarmSpeculator(self.root, initial_k=2, max_spec_waste_ratio=0.50)
        bad_branch = SpeculativeBranch(
            branch_id="bad",
            steps=[
                SpeculativeStep("S1", "B1", {"x.txt": "fail"}),
                SpeculativeStep("S2", "B2", {"y.txt": "fail"}),
            ],
        )

        def always_fail(_step: SpeculativeStep, _dir: str) -> tuple[bool, str]:
            return False, "fail"

        r1 = spec.execute_wave(bad_branch, always_fail)
        self.assertTrue(r1["had_suffix_rollback"])
        # Second consecutive suffix rollback trips Appendix B kill-switch (k -> 0)
        r2 = spec.execute_wave(bad_branch, always_fail)
        self.assertTrue(r2["kill_switch_tripped"])
        self.assertEqual(spec.current_k, 0)
        r3 = spec.execute_wave(bad_branch, always_fail)
        self.assertEqual(r3["mode"], "deterministic_serial_fallback")
        self.assertEqual(r3["effective_k"], 0)

        # Explicit --no-adaptive lock
        locked = SwarmSpeculator(self.root, initial_k=3, no_adaptive=True)
        self.assertEqual(locked.current_k, 0)
        self.assertTrue(locked.kill_switch_tripped)

    def test_03_pheromone_6channel_bounds_evaporation_and_deficit_bounty(self) -> None:
        pt = PheromoneThermostat(self.root, rho=0.20, min_bound=0.05, max_bound=1.0)
        pt.deposit("penalty", 5.0)
        self.assertEqual(pt.channels["penalty"], 1.0)
        for _ in range(30):
            pt.evaporate()
        # MAX-MIN lower bound prevents signal extinction
        self.assertGreaterEqual(pt.channels["penalty"], 0.05)

        bounties = pt.compute_deficit_bounties(
            goal_weights={"security": 0.5, "docs": 0.2, "tests": 0.3},
            coverage_scores={"security": 0.1, "docs": 0.9, "tests": 0.8},
        )
        # Highest weight * (1 - q) dimension ('security') must rank #1
        self.assertEqual(bounties[0]["dimension"], "security")
        self.assertGreater(bounties[0]["bounty_score"], bounties[-1]["bounty_score"])
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".b2b", "pheromone_field.json")))

    def test_04_pid_thermostat_annealing_auditable_stimuli_and_no_adaptive(self) -> None:
        rt = LedgerRuntime(self.root)
        pt = PheromoneThermostat(self.root, min_dwell_steps=2, max_stimuli_per_task=2)

        # High-risk / merge_wave forces immediate annealing <= 0.20
        annealed = pt.step_control(verification_error=0.1, lyapunov_v=0.4, in_merge_wave=True, ledger_runtime=rt)
        self.assertTrue(annealed["annealed"])
        self.assertLessEqual(annealed["temperature"], 0.20)

        # Lyapunov stagnation (delta_v < 0.05 for 2 consecutive steps) injects auditable stimulus
        pt.step_control(verification_error=0.1, lyapunov_v=0.50, ledger_runtime=rt)
        pt.step_control(verification_error=0.1, lyapunov_v=0.51, ledger_runtime=rt)
        st = pt.step_control(verification_error=0.1, lyapunov_v=0.52, target_dimension="security", ledger_runtime=rt)
        self.assertIsNotNone(st["stimulus_applied"])
        self.assertEqual(st["stimuli_remaining"], 1)

        import json
        ok_chain, *_ = rt.verify_chain()
        self.assertTrue(ok_chain)
        with open(os.path.join(self.root, ".b2b", "events.jsonl"), "r", encoding="utf-8") as fh:
            events = [json.loads(ln) for ln in fh if ln.strip()]
        stim_events = [e for e in events if e.get("event_type") == "SYNTHETIC_STIMULUS_APPLIED"]
        self.assertEqual(len(stim_events), 1)
        self.assertEqual(stim_events[0]["payload"]["target_dimension"], "security")

        # --no-adaptive kill-switch locks temperature to 0.1 with zero stimuli
        locked = PheromoneThermostat(self.root, no_adaptive=True)
        lk = locked.step_control(verification_error=0.9, lyapunov_v=0.5, ledger_runtime=rt)
        self.assertEqual(lk["mode"], "no_adaptive_locked")
        self.assertEqual(lk["temperature"], 0.1)
        self.assertIsNone(lk["stimulus_applied"])

    def test_05_map_elites_2d_grid_diversity_and_parent_selection(self) -> None:
        arch = MapElitesArchive(self.root, bins_x=4, bins_y=4)
        r1 = arch.insert_candidate("c1", fitness=0.70, behavior_x=0.10, behavior_y=0.20, payload={"v": 1})
        self.assertTrue(r1["accepted"])
        # Same niche, lower fitness rejected
        r2 = arch.insert_candidate("c2", fitness=0.60, behavior_x=0.12, behavior_y=0.22, payload={"v": 2})
        self.assertFalse(r2["accepted"])
        # Same niche, higher fitness replaces incumbent
        r3 = arch.insert_candidate("c3", fitness=0.85, behavior_x=0.11, behavior_y=0.21, payload={"v": 3})
        self.assertTrue(r3["accepted"])
        self.assertTrue(r3["replaced"])
        # Distinct niche preserved simultaneously (prevents mode collapse)
        r4 = arch.insert_candidate("c4", fitness=0.78, behavior_x=0.85, behavior_y=0.90, payload={"v": 4})
        self.assertTrue(r4["accepted"])

        summary = arch.summary()
        self.assertEqual(summary["occupied_niches"], 2)
        self.assertEqual(summary["best_fitness"], 0.85)

        p_elite = arch.select_parent("elites")
        self.assertEqual(p_elite["candidate_id"], "c3")
        p_curious = arch.select_parent("curiosity")
        self.assertEqual(p_curious["candidate_id"], "c4")

    def test_06_evolve_block_zero_outside_byte_change_and_red_team_scoring(self) -> None:
        src = (
            "HEADER = 'IMMUTABLE'\n"
            "# EVOLVE-BLOCK-START:heuristic\n"
            "def score(x):\n"
            "    return x * 1\n"
            "# EVOLVE-BLOCK-END\n"
            "FOOTER = 'IMMUTABLE_END'\n"
        )
        blocks = parse_evolve_blocks(src)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["name"], "heuristic")

        patched = apply_evolve_patch(src, {"heuristic": "def score(x):\n    return x * 2 + 1"})
        ok, _msg = verify_outside_bytes_unchanged(src, patched)
        self.assertTrue(ok)
        self.assertIn("return x * 2 + 1", patched)

        # Any outside byte edit MUST fail closed
        tampered = patched.replace("IMMUTABLE_END", "TAMPERED_END")
        ok_bad, msg_bad = verify_outside_bytes_unchanged(src, tampered)
        self.assertFalse(ok_bad)
        self.assertIn("EVOLVE_BOUNDARY_VIOLATION", msg_bad)

        with self.assertRaises(EvolveBoundaryViolation):
            apply_evolve_patch(src, {"nonexistent": "pass"})

        # Red-Team scoring only awards reproduced findings
        repro = score_red_team_finding("F1", reproduced_by_gate=True, severity=2.5)
        self.assertEqual(repro["awarded_score"], 2.5)
        self.assertEqual(repro["verdict"], "ACCEPTED_REPRODUCED")
        unrepro = score_red_team_finding("F2", reproduced_by_gate=False, severity=4.0)
        self.assertEqual(unrepro["awarded_score"], 0.0)
        self.assertEqual(unrepro["verdict"], "REJECTED_UNREPRODUCED")


if __name__ == "__main__":
    unittest.main()
