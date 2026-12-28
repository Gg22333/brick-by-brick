# Mid-Flight Adoption, Delta Replan & Wave Concurrency Reference (`v2.7.0`)

## 1. Mid-Flight Takeover (`b2b adopt`)
When a chat or coding session grows large mid-way without initial planning:
```bash
python3 runtime/b2b_runtime.py adopt --project . --name my-app --goal "Finish auth refactor" --profile standard --emit-agents-md
```
- Scans existing files, preserves them as `T00_BASELINE` (`COMMITTED`), freezes `B2B_ORIGIN.md`, creates `T01_CONTINUE` (`READY`), writes `.b2b/config.json`, and updates `.gitignore`.

## 2. Incremental Amendment (`delta-replan`)
After amending requirements via `[B2B:ORIGIN:AMEND]`, avoid throwing away unaffected work:
```bash
python3 runtime/b2b_runtime.py delta-replan --project . --changed T02 --reason "Updated API schema"
```
- Computes the exact transitive downstream closure in the DAG from `--changed`.
- Invalidates only changed bricks and their dependents (`READY`), while preserving all unaffected `COMMITTED`/`COMPLETED` bricks.

## 3. Parallel Waves & Leases (`mode="wave"`)
- `EXECUTION_MODE: single` is the zero-overhead default.
- Switch to `mode="wave"` only for independent modules with disjoint `owned_paths`. Claim bricks via `claim_brick` (TTL lease), enforce real-time path guards via `integrations/hooks/b2b_hook_guard.py`, and finalize each wave with `merge_wave` (integration test + `ckpt_W<N>.zip` + Fail-Closed rollback).
