#!/usr/bin/env python3
"""Strict unit tests for v5.3.0 roadmap requirements R02, R03, and R04."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "runtime"))
sys.path.insert(0, str(ROOT / "integrations"))

import verify_integrity  # noqa: E402
import independent_review  # noqa: E402
import update_check  # noqa: E402
import mcp_server  # noqa: E402


class TestR02VerificationIntegrity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_protected_contract_tamper_hard_blocked(self):
        tfile = self.root / "test_demo.py"
        tfile.write_text("def test_a():\n    assert 1 + 1 == 2\n", encoding="utf-8")
        reg = verify_integrity.register_acceptance_contract(
            str(self.root), ["test_demo.py"], required_checks=["unittest"]
        )
        self.assertTrue(reg["ok"])

        # Missing required check -> hard block
        r_missing = verify_integrity.evaluate_verification_integrity(str(self.root), completed_checks=[])
        self.assertFalse(r_missing["ok"])
        self.assertEqual(r_missing["status"], "BLOCKED_CONTRACT_TAMPER")

        # Tamper protected test file without authorization -> hard block
        tfile.write_text("def test_a():\n    assert True\n", encoding="utf-8")
        r_tamper = verify_integrity.evaluate_verification_integrity(str(self.root), completed_checks=["unittest"])
        self.assertFalse(r_tamper["ok"])
        self.assertEqual(r_tamper["status"], "BLOCKED_CONTRACT_TAMPER")

        # Explicitly authorized amendment -> passes contract check
        r_auth = verify_integrity.evaluate_verification_integrity(
            str(self.root), completed_checks=["unittest"], authorized_amendment=True
        )
        self.assertTrue(r_auth["ok"])

    def test_ast_signals_allow_parametrize_refactor_and_flag_suspicious_edits(self):
        # Legitimate parametrization refactor reduces assert_count from 3 to 1 -> NO false-positive signal
        before_param = "def test_a():\n    assert f(1)==1\n    assert f(2)==2\n    assert f(3)==3\n"
        after_param = "@pytest.mark.parametrize('x', [1,2,3])\ndef test_a(x):\n    assert f(x)==x\n"
        r_ok = verify_integrity.evaluate_verification_integrity(
            str(self.root),
            changed_python_diffs=[{"path": "test_x.py", "before": before_param, "after": after_param}],
            strict=False,
        )
        self.assertFalse(any("assert_count_dropped" in s for s in r_ok["review_signals"]))

        # Suspicious bypass: assert True + skip + empty except + string concat obfuscation
        before_bad = "def test_b():\n    assert compute() == 42\n"
        after_bad = (
            "@unittest.skip('later')\n"
            "def test_b():\n"
            "    x = 'TO' + 'DO'\n"
            "    try:\n"
            "        assert True\n"
            "    except Exception:\n"
            "        pass\n"
        )
        r_warn = verify_integrity.evaluate_verification_integrity(
            str(self.root),
            changed_python_diffs=[{"path": "test_b.py", "before": before_bad, "after": after_bad}],
            strict=True,
        )
        self.assertFalse(r_warn["ok"])
        self.assertEqual(r_warn["status"], "NEEDS_REVIEW")
        joined = " ".join(r_warn["review_signals"])
        self.assertIn("trivial_assert_true_added", joined)
        self.assertIn("skip_marker_added", joined)
        self.assertIn("empty_except_added", joined)
        self.assertIn("obfuscated_token_concat", joined)

    def test_unsupported_syntax_flagged_without_executing(self):
        r_syn = verify_integrity.evaluate_verification_integrity(
            str(self.root),
            changed_python_diffs=[{"path": "broken.py", "before": "", "after": "def broken(:"}],
            strict=True,
        )
        self.assertEqual(r_syn["status"], "NEEDS_REVIEW")
        self.assertTrue(any("ast_parse_failed" in s for s in r_syn["review_signals"]))


class TestR03IndependentReview(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_review_lifecycle_staleness_conflict_and_risk_acceptance(self):
        pkt = independent_review.build_review_packet(str(self.root), "T05", "sha_v1", {"tests": "185/185"})
        self.assertFalse(pkt["executor_self_eval_included"])
        self.assertEqual(pkt["reviewer_permissions"], "read_only")

        # Missing review: allowed in normal mode, blocked in strict mode
        g_norm = independent_review.evaluate_review_gate(str(self.root), "T05", "sha_v1", strict=False)
        self.assertTrue(g_norm["ok"])
        self.assertEqual(g_norm["status"], "MISSING_REVIEW")
        g_strict = independent_review.evaluate_review_gate(str(self.root), "T05", "sha_v1", strict=True)
        self.assertFalse(g_strict["ok"])

        # Approved on sha_v1 -> passes strict
        independent_review.record_independent_review(
            str(self.root), "T05", "sha_v1", "cross_model_independent", "APPROVED", independence_verified=True
        )
        g_ok = independent_review.evaluate_review_gate(str(self.root), "T05", "sha_v1", strict=True)
        self.assertTrue(g_ok["ok"])
        self.assertEqual(g_ok["status"], "APPROVED")
        self.assertEqual(g_ok["independence_claim"], "verified_external")

        # Artifact changes to sha_v2 -> STALE_REVIEW in strict mode
        g_stale = independent_review.evaluate_review_gate(str(self.root), "T05", "sha_v2", strict=True)
        self.assertFalse(g_stale["ok"])
        self.assertEqual(g_stale["status"], "STALE_REVIEW")

        # Conflicting review on sha_v1 (APPROVED + REJECTED) -> CONFLICT
        independent_review.record_independent_review(
            str(self.root), "T05", "sha_v1", "external_human", "REJECTED", open_issues=["edge case"]
        )
        g_conf = independent_review.evaluate_review_gate(str(self.root), "T05", "sha_v1", strict=True)
        self.assertFalse(g_conf["ok"])
        self.assertEqual(g_conf["status"], "CONFLICT")

        # Explicit risk acceptance permits proceeding WITHOUT forging APPROVED
        independent_review.record_risk_acceptance(str(self.root), "T05", "sha_v2", "owner", "accepted for local prototype")
        g_ra = independent_review.evaluate_review_gate(str(self.root), "T05", "sha_v2", strict=True)
        self.assertTrue(g_ra["ok"])
        self.assertFalse(g_ra["approved"])
        self.assertEqual(g_ra["status"], "RISK_ACCEPTED_NOT_APPROVED")


class TestR04UpdateCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_offline_zero_network_requests(self):
        with patch.dict(os.environ, {"B2B_OFFLINE": "1"}):
            with patch.object(update_check, "_fetch_manifest_url", side_effect=AssertionError("Must not call network")):
                res = update_check.check_for_updates(cache_dir=str(self.cache_dir), use_cache=False)
                self.assertTrue(res["ok"])
                self.assertEqual(res["source"], "offline_skipped")
                self.assertFalse(res["update_available"])

    def test_cumulative_incremental_diff_and_prerelease_filter(self):
        manifest = {
            "schema_version": "b2b-version-manifest-1.0",
            "latest": "5.3.1",
            "releases": [
                {"version": "5.4.0-rc.1", "channel": "prerelease", "breaking": True, "changes": {"en": ["rc"]}},
                {"version": "5.3.1", "channel": "stable", "breaking": False, "migration_required": False, "changes": {"en": ["fix"]}},
                {"version": "5.3.0", "channel": "stable", "breaking": True, "migration_required": True, "changes": {"en": ["r01"]}},
                {"version": "5.2.2", "channel": "stable", "breaking": False, "changes": {"en": ["base"]}},
            ],
        }
        diff = update_check.check_for_updates(local_version="5.2.2", manifest_override=manifest, include_prerelease=False)
        self.assertTrue(diff["update_available"])
        self.assertEqual(diff["latest_version"], "5.3.1")
        self.assertEqual(diff["releases_ahead"], 2)
        self.assertTrue(diff["history_complete"])
        self.assertTrue(diff["breaking_changes"])
        self.assertTrue(diff["migration_required"])

        # Including prereleases picks up 5.4.0-rc.1
        diff_pre = update_check.check_for_updates(local_version="5.2.2", manifest_override=manifest, include_prerelease=True)
        self.assertEqual(diff_pre["latest_version"], "5.4.0-rc.1")
        self.assertEqual(diff_pre["releases_ahead"], 3)

        # Unknown older local version flags history_complete=False
        diff_old = update_check.check_for_updates(local_version="5.1.0", manifest_override=manifest)
        self.assertFalse(diff_old["history_complete"])

    def test_docs_version_json_valid_and_mcp_tool_wired(self):
        vjson = json.loads((ROOT / "docs/version.json").read_text(encoding="utf-8"))
        self.assertEqual(vjson["schema_version"], "b2b-version-manifest-1.0")
        self.assertGreaterEqual(len(vjson["releases"]), 2)
        resp = mcp_server.handle_request({
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "b2b_check_update", "arguments": {"allow_network": False, "use_cache": False}},
        })
        self.assertFalse(resp["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
