# Zero-Friction Distribution, MCP Registry & CI Gate (`v3.2.0`)

`brick-by-brick v3.2.0` packages the zero-dependency Python 3.10+ stdlib runtime into a standard PEP 517 distribution while preserving `dependencies = []`.

## 1. Zero-Friction Installation (`pyproject.toml`)

- **Run MCP server directly with `uvx` (zero install)**:
  ```bash
  uvx --from brick-by-brick b2b-mcp
  ```
- **Install global `b2b` and `b2b-mcp` commands via `pipx` or offline `pip`**:
  ```bash
  pipx install brick-by-brick
  # or offline from a local checkout:
  python3 -m pip install --no-deps .
  ```

## 2. Official MCP Registry (`server.json`) & `--print-config`

- Root `server.json` follows the official MCP Registry reverse-DNS specification (`io.github.Gg22333/brick-by-brick`, `stdio` transport, PyPI package `brick-by-brick`).
- Print ready-to-paste client configuration JSON for any major MCP host:
  ```bash
  b2b-mcp --print-config cursor
  b2b-mcp --print-config claude-desktop
  b2b-mcp --print-config claude-code
  b2b-mcp --print-config gemini-cli
  b2b-mcp --print-config antigravity
  # Use --local to emit a direct python3 path instead of uvx:
  python3 integrations/mcp_server.py --print-config cursor --local
  ```

## 3. GitHub Action CI Gate (`.github/workflows/b2b-ci-gate.yml`)

Drops directly into `.github/workflows/` to enforce four mechanical PR checks with zero external packages:
1. `b2b replay --compare-live` (ledger hash-chain & SQLite parity)
2. `b2b goal-audit --no-record-event` (`GOAL_WEIGHTS` coverage & no-progress gate)
3. `scripts/pre_end_check.py` (zero scratch/lock/secret leaks)
4. `python3 -W error::ResourceWarning -m unittest discover -s tests`
