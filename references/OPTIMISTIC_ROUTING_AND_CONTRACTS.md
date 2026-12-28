# Optimistic Rollback, Semantic Contracts, Model Routing & Graceful Degradation (`v2.9.0`)

Load this reference when optimizing approval ergonomics, validating cross-file wave merges, routing models by brick complexity, or sealing partial deliveries.

## 1. Risk-Tiered Optimistic Execution & Snapshots (`runtime/snapshot_backend.py`)
- `evaluate_optimistic_policy()` routes reversible local edits to `OPTIMISTIC_WITH_SNAPSHOT` (eliminating approval fatigue) while keeping `REQUIRE_HUMAN_GATE` for irreversible/external actions (`publish`, `db_drop`, `external_send`, `payment`, or oversized diffs).
- **Lite Default**: `ZipSnapshotBackend` (Zip-Slip-safe atomic restore under `.b2b/snapshots/`).
- **Heavy Opt-In**: `GitWorktreeSnapshotBackend` (Git-aware with automatic fallback to `ZipSnapshotBackend`).

## 2. Cross-File Semantic Conflict Detection (`runtime/semantic_contract.py`)
- Capture exported symbol signatures via `capture_contract_baseline()` before a parallel wave.
- Pass `contract_baseline` into `merge_wave()`; breaking signature changes or removed exported symbols/methods trigger Fail-Closed rejection and rollback even when bricks edited disjoint `owned_paths`.

## 3. Model Tier Routing (`runtime/routing_advisor.py`)
- `plan_next()` attaches `routing_hints` (`fast` / `standard` / `reasoning`) per brick based on `task_type`, `access`, `priority`, `retry_count`, and budget pressure.

## 4. Graceful Degradation & Partial Delivery (`build_partial_delivery_report`)
- When budget is exhausted or a brick hits `CIRCUIT_OPEN_BLOCKED`, seal a clean `.b2b/PARTIAL_DELIVERY.md` separating verified shippable bricks from isolated blocked bricks with exact resume instructions.
