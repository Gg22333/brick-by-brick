# Security Policy

`brick-by-brick` is a local durable execution kernel and protocol layer. Its security model is intentionally small, inspectable, and Fail-Closed.

## Supported Versions

| Version | Supported |
| --- | --- |
| v2.4.0 | Yes |
| < v2.4.0 | No |

## Threat Model & Security Boundaries

- **Fail-Closed recovery**: Corrupted `.b2b/events.jsonl` hash chains, mismatched `ORIGIN_SHA256` values, and invalid checkpoint archives halt recovery with `FAIL_CLOSED_MANUAL_RECOVERY` instead of silently rebuilding or overwriting state.
- **Path boundaries**: `verify_gate.py` resolves candidate files with `realpath` and `commonpath`, rejecting paths that escape the project root. Checkpoint rollback validates ZIP CRC and rejects absolute paths and Zip-Slip traversal before extraction.
- **No implicit shell execution**: `verify_gate.py` executes list-form `check_cmd` values directly. String commands are refused unless `allow_shell=True` (CLI `--allow-shell` / MCP `allow_shell: true`) is explicitly supplied; prefer list-form commands in automation.
- **Tamper-evident ledger**: `.b2b/events.jsonl` is append-only with SHA-256 chaining over canonical event fields. Writes call `flush()` and `os.fsync()`; SQLite uses WAL for the projection.
- **Atomic coordination**: The unified `FileLock` uses `O_CREAT | O_EXCL` creation, PID liveness checks, stale-lock takeover, ownership tokens, and atomic rename-based release. SQLite projection rebuilds use a temporary database and `os.replace`.
- **Hook guard exit contract**: `integrations/hooks/b2b_hook_guard.py` exits `0` when a project is clean or has no `.b2b/` runtime, and exits `2` with a JSON block reason on a corrupted hash chain. In `pre-tool` mode it also blocks unreadable locks and active live foreign locks. Use it as a `PreToolUse` guard for write tools and as a `Stop` guard for end-of-turn checks.
- **Local-only integration surface**: `integrations/mcp_server.py` speaks JSON-RPC 2.0 over stdio. It does not open a network listener or start a background daemon. Tool inputs are local paths or values provided by the connected agent.
- **Anti-tamper verification**: `verify` accepts `--protected-hashes-json` (a map of protected verifier/test files to expected SHA-256 prefixes) and `--owned-paths` (allowed path prefixes for the verified brick). Tampered verifier hashes fail with `verifier_tamper` and out-of-bound files fail with `owned_path_boundary`; both produce `commit_allowed=false` and exit code `2`.
- **Verification cache**: `input_hash` is computed from the verifier version, origin hash, file hashes, forbid regex, check command, shell setting, `protected_hashes`, and `owned_paths`. Changed inputs or options miss the cache; `--no-cache` / `force=True` bypasses cache reuse.
- **Large-I/O safety**: `io_chunker.py` resolves every source, manifest, and target path inside the project root, stores chunk outputs atomically with recorded SHA-256 hashes, and `io-reduce` fails closed on any pending or tampered chunk. `budget-check` rejects over-budget plans (`REJECT_OVER_BUDGET`, `admitted=false`).

## Reporting a Vulnerability

Please report suspected vulnerabilities privately through GitHub Security Advisories:

**https://github.com/Gg22333/brick-by-brick/security/advisories/new**

Do not open a public issue with exploit details, credentials, or a working proof of concept. Include:

- affected version and operating system;
- the smallest reproducible project or command sequence;
- expected vs. actual Fail-Closed behavior;
- impact assessment and any suggested fix.

The maintainer (`Gg22333`) will review the report privately, reproduce it locally, and coordinate a fix and disclosure timeline with the reporter.

