# Brick-by-Brick — Three-Stage Multi-Agent Charter & Anti-Cheat Index Bundle

This protocol codifies the **Master → Worker → Master** closed-loop orchestration model for multi-agent or cross-AI-app execution (`runtime/charter_bundle.py`).

## 1. Three-Stage Closed Loop

```text
Stage 1 (Master Agent)   : Project Plan (`project_plan.json`)
                           Objectives, non-negotiables, risk tier
                                 │
                                 ▼
Stage 2 (Worker Agent)   : Execution Plan (`execution_plan.json`)
                           Planned steps, target files, proposed checks, assumptions
                                 │
                                 ▼
Stage 3 (Master Agent)   : Implementation Charter + Hard Anti-Cheat Gates
                           -> Sealed Index Bundle (`index_bundle.json` + `bundle_sha256`)
                           -> Active pointer (`.b2b/active_charter_index.json`)
                                 │
                                 ▼
Stage 4 (Code Enforcer)  : `enforce_charter_gates()` — Mechanical Hard Gate
```

## 2. Code-Level Anti-Laziness & Anti-Cheat Hard Gates
Every sealed `index_bundle.json` binds the following mechanical rules into `.b2b/charters/<charter_id>/`:
1. **Self-Tamper Detection (`BUNDLE_TAMPERED`)**: Canonical `bundle_sha256` and all three stage file hashes are recomputed on every verification. A digest mismatch blocks commit. Local hashes provide no identity proof.
2. **Immutable Control Paths (`FORBIDDEN_PATH_TOUCHED`)**: `.b2b/charters/`, `.b2b/active_charter_index.json`, `.b2b/B2B_ORIGIN.md`, `.b2b/events.jsonl`, and `.b2b/acceptance_contract.json` are always forbidden automatically, plus any custom `forbidden_paths`.
3. **Write Scope Containment (`OUT_OF_SCOPE_WRITE`)**: When `allowed_write_paths` is configured, declaring a change outside the approved paths hard-blocks commit.
4. **Non-Empty Deliverable Floor (`MISSING_OR_EMPTY_DELIVERABLE`)**: Every listed deliverable must exist and be non-empty.
5. **Mandatory Verification Checks (`MISSING_REQUIRED_CHECK`)**: Every check mandated by the Master Agent must be completed.
6. **Forbidden Laziness Patterns (`FORBIDDEN_PATTERN_FOUND`)**: Custom regex rules (e.g., `TODO`, `NotImplementedError`, skipped assertions, placeholder stubs) are mechanically scanned across changed and deliverable files.
7. **Linked R02 Acceptance Contract (`CONTRACT_VIOLATION`)**: Protected test/contract files are SHA-256 locked via `register_acceptance_contract` and verified via `evaluate_verification_integrity()`.

## 3. CLI & MCP Entry Points
- `python3 runtime/b2b_runtime.py charter-project-plan <root> --id C01 --master architect --title "..." --objective "..." --non-negotiable "..."`
- `python3 runtime/b2b_runtime.py charter-exec-plan <root> --id C01 --worker codex --step "..." --file src/app.py --check pytest`
- `python3 runtime/b2b_runtime.py charter-issue <root> --id C01 --master architect --step "..." --gates-json '{...}'`
- `python3 runtime/b2b_runtime.py charter-enforce <root> --changed src/app.py --check pytest`
- MCP tools: `b2b_charter_project_plan`, `b2b_charter_exec_plan`, `b2b_charter_issue`, `b2b_charter_enforce`.

## 4. Single-Agent Multi-Turn Mode (`orchestration_mode="single_agent_multi_turn"`)
When only **one** AI agent is available (a single Codex/Claude/Gemini session or web chat), the protocol requires **4 ordered turn identifiers** (`turn_1 < turn_2 < turn_3 < turn_4`):
1. **Turn 1 (`[B2B:CHARTER:PROJECT]`)**: Act as Architect; emit `project_plan.json` (`turn_id=1`) and stop — no production code edits allowed.
2. **Turn 2 (`[B2B:CHARTER:EXEC]`)**: Act as Executor; submit `execution_plan.json` (`turn_id=2`) listing target files and checks — still no skipping straight to code.
3. **Turn 3 (`[B2B:CHARTER:SEAL]`)**: Switch back to Gate Auditor; seal `index_bundle.json` (`turn_id=3`) locking `bundle_sha256`, allowed write paths, protected test hashes, and forbidden laziness patterns.
4. **Turn 4+ (`[B2B:CHARTER:ENFORCE]`)**: Implement within the declared scope and pass `enforce_charter_gates(..., turn_id=4)`. Attempting to collapse stages into the same turn triggers a mechanical `SINGLE_TURN_COLLAPSE` hard-block.

Use `--orchestration-mode single_agent_multi_turn` for the project plan, then set `--turn-id` for each charter command. The final verify command takes `--charter-turn-id`. MCP uses `orchestration_mode`, `turn_id` and `charter_turn_id` respectively. The host must arrange actual turn or process separation and supply all changed paths. New seals preserve existing protected files and required checks. Issue a new charter ID when the plan changes after sealing.
