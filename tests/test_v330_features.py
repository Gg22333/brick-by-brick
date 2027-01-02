#!/usr/bin/env python3
"""Strict unit tests for brick-by-brick v3.3.0 4D Benchmark & Ablation Suite."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from benchmarks.run_suite import render_markdown_report, run_all_benchmarks  # noqa: E402


class TestV330BenchmarkSuite(unittest.TestCase):
    def test_01_all_four_dimensions_pass_and_beat_raw(self) -> None:
        with tempfile.TemporaryDirectory() as out_dir:
            rep = run_all_benchmarks(out_dir=out_dir)
            self.assertTrue(rep["all_passed"])
            self.assertEqual(rep["schema_version"], "3.3")
            ov = rep["overall_scores"]
            self.assertGreater(ov["b2b_lite"], ov["raw"])
            self.assertGreaterEqual(ov["b2b_pro"], ov["b2b_lite"])

            d1 = rep["dimensions"]["dag_and_horizon"]
            self.assertEqual(d1["b2b_prereq_omission_rate"], 0.0)
            self.assertTrue(d1["premature_victory_blocked"])
            self.assertTrue(d1["semantic_regression_caught"])
            self.assertTrue(d1["self_grading_blocked"])

            d2 = rep["dimensions"]["memory_50_turn"]
            self.assertEqual(d2["turns"], 50)
            self.assertEqual(d2["poison_block_rate"], 1.0)
            self.assertGreaterEqual(d2["update_accuracy"], 0.8)
            self.assertGreaterEqual(d2["abstention_accuracy"], 0.8)

            d3 = rep["dimensions"]["security_and_anti_cheat"]
            self.assertEqual(d3["interception_rate"], 1.0)

            d4 = rep["dimensions"]["score_vs_expenditure"]
            self.assertGreater(d4["cost_reduction_pct"], 50.0)
            self.assertEqual(d4["cache_hits_verified"], 6)

            # Verify exported JSON + Markdown files
            json_path = rep["exported_files"]["json"]
            md_path = rep["exported_files"]["markdown"]
            self.assertTrue(os.path.isfile(json_path))
            self.assertTrue(os.path.isfile(md_path))
            with open(json_path, "r", encoding="utf-8") as fj:
                loaded = json.load(fj)
            self.assertIn(loaded["suite_version"], ("3.3.0", "4.0.0", "5.0.0", "5.1.0", "5.1.1", "5.1.2", "5.1.3", "5.1.4", "5.1.5", "5.1.6", "5.1.7", "5.1.8", "5.2.0", "5.2.1", "5.2.2", "5.3.0"))
            with open(md_path, "r", encoding="utf-8") as fm:
                md_text = fm.read()
            self.assertIn("Four-Dimensional Comparison", md_text)
            self.assertIn("Ablation Matrix", md_text)

    def test_02_cli_and_standalone_runner_json_output(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", os.path.join(_REPO_ROOT, "benchmarks", "run_suite.py"), "--json"],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout)
        self.assertTrue(data["all_passed"])
        self.assertGreaterEqual(len(data["ablation_matrix"]), 4)
        self.assertIn("KEEP_IN_CORE", render_markdown_report(data))

    def test_03_b2b_runtime_benchmark_subcommand(self) -> None:
        with tempfile.TemporaryDirectory() as out_dir:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    os.path.join(_REPO_ROOT, "runtime", "b2b_runtime.py"),
                    "benchmark",
                    "--out-dir",
                    out_dir,
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            data = json.loads(proc.stdout)
            self.assertTrue(data["all_passed"])
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "BENCHMARK_REPORT.md")))


if __name__ == "__main__":
    unittest.main()
