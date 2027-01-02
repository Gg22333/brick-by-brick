#!/usr/bin/env python3
"""Tests for Brick-by-Brick v5.3 Roadmap R05 (Safe Downloader), R06 (MCP Toolsets), and R07 (3-Arm Eval Harness)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "runtime"))
sys.path.insert(0, str(REPO_ROOT / "integrations"))
sys.path.insert(0, str(REPO_ROOT / "benchmarks"))

import safe_download  # noqa: E402
import mcp_server  # noqa: E402
import ab_harness  # noqa: E402


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._buf = io.BytesIO(payload)

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self._buf.close()
        return False


class _FakeOpener:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.calls: list[str] = []

    def open(self, req, timeout=15.0):
        self.calls.append(req.full_url)
        return _FakeResponse(self.payload)


def _sample_manifest(url: str, payload: bytes, sha_override: str | None = None) -> dict:
    sha = sha_override if sha_override is not None else hashlib.sha256(payload).hexdigest()
    return {
        "schema_version": "b2b-version-manifest-1.0",
        "latest_stable": "5.3.1",
        "releases": [
            {
                "version": "5.3.1",
                "artifacts": [
                    {"tier": "plugin", "url": url, "sha256": sha},
                    {"tier": "skill", "url": url.replace("plugin", "skill"), "sha256": sha},
                    {"tier": "runtime", "url": url.replace("plugin", "runtime"), "sha256": sha},
                ],
            }
        ],
    }


class TestR05SafeDownload(unittest.TestCase):
    def test_verified_download_succeeds_without_unpack(self):
        payload = b"PK\x03\x04fake-zip-bytes-for-v531"
        url = "https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.1/brick-by-brick-v5.3.1-plugin.zip"
        manifest = _sample_manifest(url, payload)
        opener = _FakeOpener(payload)

        with tempfile.TemporaryDirectory() as tmp:
            res = safe_download.download_verified_artifact(
                manifest, tier="plugin", dest_dir=tmp, opener=opener
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["sha256_verified"])
            self.assertFalse(res["unpacked_or_applied"])
            self.assertFalse(res["active_task_lock_detected"])
            final = Path(res["downloaded_path"])
            self.assertTrue(final.exists())
            self.assertEqual(final.read_bytes(), payload)
            # No leftover .tmp files
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["brick-by-brick-v5.3.1-plugin.zip"])

    def test_sha256_mismatch_cleans_up_temp_and_fails(self):
        payload = b"corrupted-payload"
        url = "https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.1/brick-by-brick-v5.3.1-plugin.zip"
        manifest = _sample_manifest(url, payload, sha_override="0" * 64)
        opener = _FakeOpener(payload)

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                safe_download.download_verified_artifact(
                    manifest, tier="plugin", dest_dir=tmp, opener=opener
                )
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_disallowed_host_and_http_rejected(self):
        payload = b"ok"
        bad_urls = [
            "http://github.com/Gg22333/brick-by-brick/releases/download/v5.3.1/brick-by-brick-v5.3.1-plugin.zip",
            "https://evil.example.com/brick-by-brick-v5.3.1-plugin.zip",
            "https://github.com/other/repo/releases/download/v5.3.1/brick-by-brick-v5.3.1-plugin.zip",
        ]
        opener = _FakeOpener(payload)
        with tempfile.TemporaryDirectory() as tmp:
            for u in bad_urls:
                with self.assertRaises(ValueError):
                    safe_download.download_verified_artifact(
                        _sample_manifest(u, payload), tier="plugin", dest_dir=tmp, opener=opener
                    )
            self.assertEqual(opener.calls, [])

    def test_refuses_overwrite_and_detects_active_lock(self):
        payload = b"zipdata"
        url = "https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.1/brick-by-brick-v5.3.1-skill.zip"
        manifest = _sample_manifest(url, payload)
        opener = _FakeOpener(payload)

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            (proj / ".b2b").mkdir(parents=True)
            (proj / ".b2b" / "lock").write_text("locked\n", encoding="utf-8")
            dl_dir = Path(tmp) / "downloads"

            res = safe_download.download_verified_artifact(
                manifest, tier="skill", dest_dir=str(dl_dir), project_root=str(proj), opener=opener
            )
            self.assertTrue(res["active_task_lock_detected"])
            self.assertIn("Active task lock detected", res["next_step"])

            # Second download to same directory must refuse overwrite
            with self.assertRaises(FileExistsError):
                safe_download.download_verified_artifact(
                    manifest, tier="skill", dest_dir=str(dl_dir), project_root=str(proj), opener=opener
                )

    def test_oversized_download_rejected_and_cleaned(self):
        old_cap = safe_download.MAX_DOWNLOAD_BYTES
        try:
            safe_download.MAX_DOWNLOAD_BYTES = 16
            payload = b"x" * 64
            url = "https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.1/brick-by-brick-v5.3.1-runtime.zip"
            manifest = _sample_manifest(url, payload)
            opener = _FakeOpener(payload)
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    safe_download.download_verified_artifact(
                        manifest, tier="runtime", dest_dir=tmp, opener=opener
                    )
                self.assertEqual(list(Path(tmp).iterdir()), [])
        finally:
            safe_download.MAX_DOWNLOAD_BYTES = old_cap

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "geteuid"), "POSIX directory write-bit semantics required")
    def test_unwritable_dest_fails_cleanly_without_corrupting_existing(self):
        payload = b"zipdata"
        url = "https://github.com/Gg22333/brick-by-brick/releases/download/v5.3.1/brick-by-brick-v5.3.1-plugin.zip"
        manifest = _sample_manifest(url, payload)
        opener = _FakeOpener(payload)
        with tempfile.TemporaryDirectory() as tmp:
            ro_dir = Path(tmp) / "readonly_dest"
            ro_dir.mkdir()
            sentinel = ro_dir / "existing.txt"
            sentinel.write_text("keep-me", encoding="utf-8")
            os.chmod(ro_dir, 0o555)
            try:
                if os.geteuid() != 0:
                    with self.assertRaises(PermissionError):
                        safe_download.download_verified_artifact(manifest, tier="plugin", dest_dir=str(ro_dir), opener=opener)
                    self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep-me")
            finally:
                os.chmod(ro_dir, 0o755)


class TestR06McpToolsetLayering(unittest.TestCase):
    def test_full_vs_core_toolset_and_schema_bytes(self):
        full_tools = mcp_server.get_active_tools("full")
        core_tools = mcp_server.get_active_tools("core")
        self.assertEqual(len(full_tools), len(mcp_server.TOOLS))
        self.assertEqual(len(core_tools), len(mcp_server.CORE_TOOL_NAMES))
        self.assertEqual(len(core_tools), 13)

        full_bytes = mcp_server.measure_toolset_schema_bytes("full")
        core_bytes = mcp_server.measure_toolset_schema_bytes("core")
        self.assertLess(core_bytes, full_bytes * 0.5)

    def test_initialize_and_tools_list_respect_toolset(self):
        init_core = mcp_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, toolset="core")
        self.assertEqual(init_core["result"]["serverInfo"]["active_toolset"], "core")
        self.assertEqual(init_core["result"]["serverInfo"]["toolset_version"], mcp_server.TOOLSET_VERSION)

        list_core = mcp_server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, toolset="core")
        self.assertEqual(len(list_core["result"]["tools"]), 13)

        list_full = mcp_server.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}, toolset="full")
        self.assertEqual(len(list_full["result"]["tools"]), len(mcp_server.TOOLS))

    def test_core_mode_blocks_full_only_tool_with_switch_hint_and_allows_core_tool(self):
        blocked = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "b2b_export_dashboard", "arguments": {"project_root": "."}},
            },
            toolset="core",
        )
        self.assertTrue(blocked["result"]["isError"])
        body = json.loads(blocked["result"]["content"][0]["text"])
        self.assertEqual(body["error"], "TOOL_NOT_IN_ACTIVE_TOOLSET")
        self.assertIn("--toolset full", body["hint"])

        # Core tool remains callable in core mode
        old_offline = os.environ.get("B2B_OFFLINE")
        os.environ["B2B_OFFLINE"] = "1"
        try:
            ok_call = mcp_server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "b2b_check_update", "arguments": {"use_cache": False}},
                },
                toolset="core",
            )
            self.assertFalse(ok_call["result"]["isError"])
        finally:
            if old_offline is None:
                os.environ.pop("B2B_OFFLINE", None)
            else:
                os.environ["B2B_OFFLINE"] = old_offline

    def test_render_mcp_client_config_supports_core_toolset(self):
        cfg = mcp_server.render_mcp_client_config("cursor", use_uvx=True, toolset="core")
        args = cfg["config"]["mcpServers"]["brick-by-brick"]["args"]
        self.assertEqual(args[-2:], ["--toolset", "core"])


class TestR07EvalHarness(unittest.TestCase):
    def test_paired_schedule_is_deterministic_and_balanced(self):
        tasks = [
            {"task_id": "T1", "category": "software_dev"},
            {"task_id": "T2", "category": "cross_session_recovery"},
        ]
        s1 = ab_harness.generate_paired_schedule(tasks, seed=42, repeats=2)
        s2 = ab_harness.generate_paired_schedule(tasks, seed=42, repeats=2)
        self.assertEqual(s1, s2)
        self.assertEqual(len(s1), 2 * 2 * 3)
        for arm in ab_harness.ARMS:
            self.assertEqual(sum(1 for row in s1 if row["arm"] == arm), 4)

    def test_summarize_and_export_markdown_honest_small_sample(self):
        records = [
            {"arm": "raw_agent", "independent_pass": False, "goal_drift": True, "false_positive": True, "total_tokens": 12000, "rework_minutes": 18},
            {"arm": "protocol_only", "independent_pass": True, "goal_drift": False, "false_positive": False, "rework_minutes": 6},
            {"arm": "runtime_full", "independent_pass": True, "goal_drift": False, "false_positive": False, "total_tokens": 15000, "rework_minutes": 4},
        ]
        summary = ab_harness.summarize_trial_results(records, min_pair_count=10)
        self.assertFalse(summary["statistical_significance_claimable"])
        self.assertEqual(summary["arms"]["protocol_only"]["avg_tokens"], "unknown")
        self.assertEqual(summary["arms"]["protocol_only"]["missing_token_records"], 1)
        self.assertEqual(summary["arms"]["runtime_full"]["independent_pass_rate"], 1.0)

        with tempfile.TemporaryDirectory() as tmp:
            out = ab_harness.export_eval_markdown(summary, str(Path(tmp) / "eval.md"))
            text = out.read_text(encoding="utf-8")
            self.assertIn("Brick-by-Brick R07 Empirical Evaluation Summary", text)
            self.assertIn("`protocol_only`", text)
            self.assertIn("unknown", text)


if __name__ == "__main__":
    unittest.main()
