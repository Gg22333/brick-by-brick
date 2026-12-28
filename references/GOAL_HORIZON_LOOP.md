# Goal-Weighted Horizon Planning & Loop Engineering (`v3.1.0`)

`brick-by-brick v3.1.0` adds zero-dependency **Goal-Weighted Horizon Planning** and **Loop Engineering** gates on top of the `v3.0.0` scheduler to eliminate **Premature Victory** and **Self-Grading Failure** without adding any external dependencies.

## 1. `GOAL_WEIGHTS` & Coverage Auditing (`runtime/goal_horizon.py`)

Declare normalized goal weights in `.b2b/plan.json` (`"goal_weights": {"dim": 0.4, ...}`) or in `.b2b/B2B_ORIGIN.md` under `## GOAL_WEIGHTS`, and tag each brick with `goal_dims` and optional `expected_gain`.

- **`audit_goal_horizon()` / `goal-audit` / `b2b_goal_audit`**:
  - Computes weighted goal coverage across completed bricks (or planned bricks with `--count-planned`).
  - Triggers `status="HORIZON_INSUFFICIENT"` whenever `weighted_coverage < threshold` (default `0.80`) OR any core dimension (`weight >= 0.20`) has `0.0` coverage.
  - Ranks missing dimensions by `gap_weight = weight * (1 - coverage)` descending and blocks premature completion (`premature_victory_blocked=True`).
  - **Backward Compatibility**: Plans without `goal_weights` return `status="NOT_CONFIGURED"` and never block legacy `v3.0.0` workflows.

## 2. Anti-Scope-Creep Brake (`EXTEND_HORIZON_GATE`)

- **`extend_horizon()` / `extend-horizon` / `b2b_extend_horizon`**:
  - Proposes candidate extension bricks strictly targeting existing `GOAL_WEIGHTS` dimensions (out-of-scope dimensions raise `ValueError`).
  - Requires explicit human approval (`approved=True`) before mutating `.b2b/plan.json`.
  - Caps automatic horizon waves at `max_extensions` (default `2`), returning `EXTEND_HORIZON_GATE_EXHAUSTED` once exhausted.

## 3. No-Progress Detector, Evaluator Split & Fast/Slow Dual-Loop

- **`detect_no_progress()`**: Halts (`NO_PROGRESS_HALT`) after `window` (default `3`) consecutive failed/zero-gain cycles.
- **`evaluate_fast_slow_and_referee()` / `verify_with_referee()`**:
  - **Evaluator Split**: Rejects self-grading when `evaluator_id == generator_id`.
  - **Zero-Trust Fast Loop**: Requires a verified mechanical `verify_gate` receipt (`verdict == "VERIFIED"`, `commit_allowed == True`).
  - **Blue-Red-Mechanical Referee**: Red-team findings only score and block when mechanically reproduced (`reproduced_by_gate=True`).
  - **Slow Loop Gate**: Cross-session rule/memory promotion (`facts.jsonl`, `lessons.md`) requires independent `slow_loop_approved=True`.
- **Global Kill-Switch**: Pass `--no-adaptive` to `plan-next` to bypass adaptive horizon/no-progress checks and fall back to pure deterministic `v3.0` scheduling.
