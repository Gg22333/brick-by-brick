# Brick-by-Brick v5.3 — Verification Integrity, Independent Review & Operations Protocol (T03–T07)

This reference defines the operational contracts for R02 (Verification Integrity Guard), R03 (Independent Review Protocol), R04 (Update Discovery), R05 (Safe Release Download), and R06 (MCP Toolset Layering).

## 1. R02 — Verification Integrity Guard (`runtime/verify_integrity.py`)
- **Primary mechanism**: Protected Acceptance Contract (`.b2b/acceptance_contract.json`) binding SHA-256 hashes of protected test/acceptance files plus `required_checks`.
- **Secondary signal**: Non-executing Python `ast` structural inspection over changed Python test files (`assert_count`, `skip_decorators`, `broad_except_handlers`, `parametrize_decorators`).
- **Hard-block vs. Review-signal separation**:
  - **Hard-block (`contract_violation`)**: Required check omitted, or protected contract file hash changed without explicit `authorized_amendment=True`.
  - **Non-blocking review signal (`review_signals`)**: Structural shifts in assertions, skips, or exception handlers. Legitimate refactors, `@pytest.mark.parametrize`, justified skips, and non-Python files (`NON_PYTHON_UNSCANNED`) are **never** hard-blocked without contract grounds.
- **Honesty boundary**: Never claims to infer model intent or cover all programming languages; unparseable files are explicitly marked (`PARSE_ERROR`) and queued for review under strict policy.

## 2. R03 — Independent Review State Machine (`runtime/independent_review.py`)

### Review Packet Boundary
- `build_review_packet()` exports **read-only** context: Origin digest, acceptance contract, target brick artifact digest, and objective verification receipts.
- Executor self-evaluation / self-praise text is **excluded by default**.
- If the host cannot cryptographically prove process/privilege isolation between executor and reviewer, `independence_verified` is recorded as `False` (`self_declared`). A host may assert `verified_external`. The runtime trusts the supplied declaration and cannot independently validate the reviewer’s identity.

### State Transition Table

| Condition | Gate Status | Normal Mode (`strict=False`) | Strict Mode (`strict=True`) |
| --- | --- | --- | --- |
| No review record for brick | `MISSING_REVIEW` | Recommended (advisory pass) | **Blocked** |
| Review exists for older `artifact_sha` | `STALE_REVIEW` | Advisory warning | **Blocked** |
| Any reviewer returned `REJECTED` | `REJECTED` | **Blocked** | **Blocked** |
| Both `APPROVED` and `REJECTED` exist for same `artifact_sha` | `CONFLICT` | **Blocked** | **Blocked** |
| User recorded explicit risk acceptance (`record_risk_acceptance`) | `RISK_ACCEPTED_NOT_APPROVED` | Allowed with explicit non-approved marker | Allowed only when policy permits explicit risk acceptance; **never** rewritten as `APPROVED` |
| Self-declared approval or unresolved issues | `NEEDS_INDEPENDENT_REVIEW` in strict mode | Advisory | **Blocked** |
| External `APPROVED` matching current artifact and context | `APPROVED` | **Passed** | **Passed** |

## 3. R04 — Version Discovery & Passive Check (`runtime/update_check.py`)
- **Passive by default, opt-out anytime**: High-frequency status checks (`b2b_status`) read the 24h local cache without waiting on the network. When stale and enabled, a silent daemon thread refreshes `docs/version.json` (1.5s timeout, zero `stdout` output).
- **Disable switches**:
  - Persistent: `b2b check-update --disable` (or MCP `b2b_check_update(set_auto_check=False)`) writes `~/.b2b/update_prefs.json`. Re-enable with `--enable`.
  - Ephemeral/CI: `B2B_OFFLINE=1` or `B2B_NO_UPDATE_CHECK=1` guarantees zero outbound requests.
- **Cumulative diff**: Aggregates known intermediate releases between local version and latest, flagging `breaking_changes`, `migration_required`, and `history_complete: false` if intermediate history is missing.

## 4. R05 — Safe Release Downloader (`runtime/safe_download.py`)
- Explicit invocation only: `b2b download-update --tier plugin|skill|runtime --dest <dir>`.
- Enforces HTTPS-only, strict host allowlist (`github.com/Gg22333/brick-by-brick/releases/download/...`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`, `gg22333.github.io`), `<=5` redirects, `<=20 MiB` cap, safe basename regex, temp-file staging, mandatory 64-hex SHA-256 verification, cleanup on any failure, and refusal to overwrite existing files.
- Checks `.b2b/lock` and warns if an active task is running. Never unpacks, executes, or self-updates.
- Integrity note: HTTPS + SHA-256 verifies transport and file integrity, **not** a publisher cryptographic signature.

## 5. R06 — MCP Toolset Layering (`integrations/mcp_server.py`)
- `--toolset full` (default): All 55 tools exposed (full backward compatibility).
- `--toolset core` (or `B2B_MCP_TOOLSET=core`): 13 core lifecycle tools (`b2b_init`, `b2b_status`, `b2b_event`, `b2b_transition`, `b2b_verify`, `b2b_verify_integrity`, `b2b_checkpoint`, `b2b_recover`, `b2b_handoff`, `b2b_memory_gateway_read`, `b2b_export_report`, `b2b_check_update`, `b2b_review_gate`), cutting tool schema overhead by 75.4% in UTF-8 bytes while keeping all security boundaries intact. Calling a full-only tool in `core` mode returns an explicit switch hint.

## RC2 operational rules

Read the exact `artifact_sha256` returned by verification. It includes tracked inputs and required deliverables. Strict review needs a current host-asserted external approval without open issues, or an explicit permitted risk acceptance. The latter keeps `approved=false`. A subsequent negative review needs a fresh decision. Legacy unbound approvals require renewal in strict mode.

Ordinary mode accepts externally declared completed checks for compatibility. For runtime-observed evidence use `--strict-integrity` with a registered contract and a successful named verifier. Configure `strict_review` or `strict_integrity` in the plan or brick to persist the choice across calls. Re-run verification after any change before submitting the ledger transition. Core can evaluate a review and read permitted memory. Record reviews and promote verified memory using Full. The toolset limits visibility and does not grant identity or permissions.
