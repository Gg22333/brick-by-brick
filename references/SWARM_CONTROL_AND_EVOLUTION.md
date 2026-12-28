# Swarm Speculation, Homeostasis Control & MAP-Elites Evolution (`v3.5.0`)

All `v3.5.0` modules are implemented in **pure Python 3 standard library** (`dependencies = []`) and obey the global Appendix B kill-switches (`B2B_PROFILE=lite`, `--no-adaptive`).

## 1. Swarm Rolling-Horizon Speculation (`runtime/swarm_speculator.py`)
- **Isolated Visibility**: Fast workers draft up to `k` lookahead steps inside `.b2b/spec_staging/<run_id>/`. Live `release/` is touched only after deterministic verification passes.
- **Spatial Branch-List Rescue**: When primary step `idx` fails verification, verified spatial alternative branches at `idx` are promoted before falling back to suffix rollback.
- **Suffix-Only Rollback**: Verified prefixes `[0..idx-1]` remain committed; only the unverified suffix `[idx..]` is rolled back.
- **Appendix B Kill-Switch**: If sliding-window `waste_ratio > max_spec_waste_ratio` (default `0.50`), `consecutive_suffix_rollbacks >= 2`, or `no_adaptive=True`, horizon `k` automatically collapses to `0` (deterministic serial execution).

## 2. Six-Channel Pheromone & Bounded PID Homeostasis (`runtime/pheromone_thermostat.py`)
- **Six-Channel Pheromone Field (`.b2b/pheromone_field.json`, `schema_version: "3.5"`)**: `quality`, `deficit`, `penalty`, `consensus`, `curiosity`, and `temperature` with MAX-MIN bounds and evaporation rate `rho`.
- **Incentive-Compatible Deficit Bounty**: Combines `GOAL_WEIGHTS` with `deficit = 1 - q_i` to rank marginal goal-coverage payoff and prevent easy-brick gaming.
- **Bounded PID + Hysteresis + Annealing**: Pure arithmetic PID with Anti-windup clamping, minimum dwell-time anti-chatter, and automatic annealing (`0.0–0.2`) on high-risk bricks or `merge_wave`.
- **Auditable Synthetic Stimuli**: Lyapunov stagnation (`delta_v < 0.05` streak) triggers bounded stimuli capped by `max_stimuli_per_task`, recorded as `SYNTHETIC_STIMULUS_APPLIED` events in `.b2b/events.jsonl`. `no_adaptive=True` locks deterministic temperature `0.1`.

## 3. MAP-Elites Archive & `# EVOLVE-BLOCK` (`runtime/elites_archive.py`)
- **MAP-Elites 2D Grid (`.b2b/elites_grid.json`, `schema_version: "3.5"`)**: Preserves the highest-fitness candidate per `(bin_x, bin_y)` niche to prevent mode collapse.
- **`# EVOLVE-BLOCK-START[:name]` .. `# EVOLVE-BLOCK-END`**: Restricts automated mutations strictly inside declared blocks and verifies zero byte modification outside those regions (`EvolveBoundaryViolation` fail-closed).
- **Red-Team Reproducible Scoring**: `score_red_team_finding` awards positive score only when `reproduced_by_gate=True`.
