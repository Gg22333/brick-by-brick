#!/usr/bin/env python3
"""Strict unit tests for brick-by-brick v3.2.0 Distribution, MCP Registry & CI Gate."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 stdlib has no tomllib
    tomllib = None

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_INTEGRATIONS_DIR = os.path.join(_REPO_ROOT, "integrations")
if _INTEGRATIONS_DIR not in sys.path:
    sys.path.insert(0, _INTEGRATIONS_DIR)

import mcp_server  # noqa: E402


class TestV320DistributionAndCI(unittest.TestCase):
    def test_01_zero_dependency_pyproject_toml(self) -> None:
        pyproject_path = os.path.join(_REPO_ROOT, "pyproject.toml")
        self.assertTrue(os.path.isfile(pyproject_path))
        with open(pyproject_path, "rb") as f:
            raw = f.read()
        if tomllib is None:
            # Python 3.10 fallback: verify the same fields with strict patterns.
            text = raw.decode("utf-8")
            self.assertRegex(text, r'(?m)^name\s*=\s*"brick-by-brick"')
            m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
            self.assertIn(m.group(1) if m else None, ("3.2.0", "3.3.0", "3.4.0", "3.5.0", "4.0.0", "5.0.0"))
            self.assertRegex(text, r"(?m)^dependencies\s*=\s*\[\s*\]")
            self.assertRegex(text, r'(?m)^b2b\s*=\s*"runtime\.b2b_runtime:main"')
            self.assertRegex(text, r'(?m)^b2b-mcp\s*=\s*"integrations\.mcp_server:cli_main"')
            return
        data = tomllib.loads(raw.decode("utf-8"))
        proj = data["project"]
        self.assertEqual(proj["name"], "brick-by-brick")
        self.assertIn(proj["version"], ("3.2.0", "3.3.0", "3.4.0", "3.5.0", "4.0.0", "5.0.0"))
        self.assertEqual(proj["dependencies"], [])
        scripts = proj["scripts"]
        self.assertEqual(scripts["b2b"], "runtime.b2b_runtime:main")
        self.assertEqual(scripts["b2b-mcp"], "integrations.mcp_server:cli_main")

    def test_02_official_mcp_registry_server_json(self) -> None:
        server_json_path = os.path.join(_REPO_ROOT, "server.json")
        self.assertTrue(os.path.isfile(server_json_path))
        with open(server_json_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        self.assertEqual(meta["name"], "io.github.Gg22333/brick-by-brick")
        self.assertIn(meta["version"], ("3.2.0", "3.3.0", "3.4.0", "3.5.0", "4.0.0", "5.0.0"))
        pkgs = meta["packages"]
        self.assertTrue(len(pkgs) >= 1)
        self.assertEqual(pkgs[0]["registryType"], "pypi")
        self.assertEqual(pkgs[0]["identifier"], "brick-by-brick")
        self.assertEqual(pkgs[0]["transport"]["type"], "stdio")

    def test_03_print_config_all_five_clients_uvx_and_local(self) -> None:
        for client in mcp_server.SUPPORTED_CONFIG_CLIENTS:
            uvx_cfg = mcp_server.render_mcp_client_config(client, use_uvx=True)
            srv = uvx_cfg["config"]["mcpServers"]["brick-by-brick"]
            self.assertEqual(srv["command"], "uvx")
            self.assertEqual(srv["args"], ["--from", "brick-by-brick", "b2b-mcp"])

            local_cfg = mcp_server.render_mcp_client_config(client, use_uvx=False, repo_root=_REPO_ROOT)
            lsrv = local_cfg["config"]["mcpServers"]["brick-by-brick"]
            self.assertEqual(lsrv["command"], "python3")
            self.assertTrue(lsrv["args"][0].endswith(os.path.join("integrations", "mcp_server.py")))

        # Verify CLI invocation for --print-config and --version
        proc_cfg = subprocess.run(
            [sys.executable, "-B", os.path.join(_REPO_ROOT, "integrations", "mcp_server.py"), "--print-config", "cursor"],
            capture_output=True,
            text=True,
            check=True,
        )
        parsed = json.loads(proc_cfg.stdout)
        self.assertIn("mcpServers", parsed)
        self.assertIn("brick-by-brick", parsed["mcpServers"])

        proc_ver = subprocess.run(
            [sys.executable, "-B", os.path.join(_REPO_ROOT, "integrations", "mcp_server.py"), "--version"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertTrue(any(v in proc_ver.stdout for v in ("3.2.0", "3.3.0", "3.4.0", "3.5.0", "4.0.0", "5.0.0")))

    def test_04_github_action_b2b_ci_gate_template(self) -> None:
        wf_path = os.path.join(_REPO_ROOT, ".github", "workflows", "b2b-ci-gate.yml")
        self.assertTrue(os.path.isfile(wf_path))
        with open(wf_path, "r", encoding="utf-8") as f:
            yml = f.read()
        for expected in (
            "b2b-ci-gate",
            "replay --root . --compare-live",
            "goal-audit --root . --no-record-event",
            "scripts/pre_end_check.py",
            "-W error::ResourceWarning",
        ):
            self.assertIn(expected, yml)

    def test_05_package_entry_point_imports_cleanly(self) -> None:
        import integrations.mcp_server as pkg_mcp
        import runtime.b2b_runtime as pkg_cli

        self.assertTrue(callable(pkg_cli.main))
        self.assertTrue(callable(pkg_mcp.cli_main))
        self.assertIn(pkg_mcp.SERVER_VERSION, ("3.2.0", "3.3.0", "3.4.0", "3.5.0", "4.0.0", "5.0.0"))
        self.assertEqual(len(pkg_mcp.TOOLS), 39)


if __name__ == "__main__":
    unittest.main()
