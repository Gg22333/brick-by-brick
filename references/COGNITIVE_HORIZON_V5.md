# Cognitive Horizon & Orthogonal Consolidation (`v5.0.0`)

All `v5.0.0` modules are **100% pure Python 3 standard library** (`dependencies = []`) and obey the three Anti-Bloat Invariants.

## 1. Hypothesis Ledger & EVOI Gating (`runtime/hypothesis_evoi.py`)
- Persists unverified assumptions in `.b2b/hypotheses.jsonl` (`schema_version: "5.0"`) with confidence, rework impact cost, falsification probe, and rollback boundary.
- Computes `EVOI = (1 - confidence) * impact_cost * probe_accuracy`: triggers `ASK_USER_CLARIFY` when `EVOI > interruption_cost`, otherwise `PROCEED_WITH_DEFAULT` with an explicit rollback boundary.

## 2. Trace Causal Bisect & Counterfactual Replay (`runtime/causal_bisect.py`)
- Binary-searches `.b2b/events.jsonl` in $O(\log N)$ evaluations to isolate the earliest causal decision where health flips from `True` to `False`.
- Confirms causality via counterfactual replay (`counterfactual_replay`) before allowing `promote_causal_antibody` to write into `.b2b/antibodies.json`.

## 3. Meta-Harness Offline Distillation (`runtime/meta_harness.py`)
- Analyzes historical `.b2b/events.jsonl` traces offline to synthesize `.b2b/profile_tuned.json` (`DRAFT_PENDING_APPROVAL`).
- Requires explicit human approval (`approve_tuned_profile`) before becoming `APPROVED_ACTIVE`.

## 4. Cross-Project Macro-Brick Compilation (`runtime/macro_compiler.py`)
- Compiles verified DAG subgraphs into parameterized Playbooks under `recipes/compiled/<macro_id>.json` and instantiates them deterministically (`instantiate_macro`).

## 5. Orthogonal Consolidation Facades (`runtime/orthogonal_core.py`)
- `HomeostasisController`: Unified error/progress -> hysteresis-damped temperature, lookahead `k`, and circuit-break output (`--no-adaptive` locks all).
- `ContextPipeline`: Unified `Ingest MinHash Dedup -> Sink Anchor -> Elastic Prefix Pack` under a single budget contract.
- `DeterministicGate`: Unified `RedactionEngine` + `AntibodyLibrary` regex/AST screening with a single structured `PASS`/`BLOCKED` receipt.
