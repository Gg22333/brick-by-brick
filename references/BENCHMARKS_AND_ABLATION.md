# Public Reproducible Benchmarks & Ablation Suite (`v3.3.0`)

`benchmarks/run_suite.py` is a zero-dependency, offline deterministic benchmark suite inspired by **LoopsBench** and **METR Score-vs-Expenditure**. It runs directly against the live `runtime/` modules in under 1 second and exports raw JSON + README-ready Markdown reports.

## Quick Run

```bash
# Print Markdown comparison table
python3 -B benchmarks/run_suite.py

# Export benchmark_results.json + BENCHMARK_REPORT.md
python3 -B benchmarks/run_suite.py --out-dir .b2b/benchmarks

# Or via the unified CLI:
python3 -B runtime/b2b_runtime.py benchmark --out-dir .b2b/benchmarks
```

## Four Measured Dimensions & Ablation Gate

1. **DAG Prerequisites, Cross-File Semantic Contracts & Premature-Victory Guard**: Verifies topological order (0% prerequisite omission), `HORIZON_INSUFFICIENT` premature-victory blocking, cross-file Python AST signature drift interception in `merge_wave`, and `SELF_GRADING_REJECTED` under Evaluator Split.
2. **50-Turn Bi-Temporal Memory**: Exercises preference supersession + cascade invalidation, `HYPOTHETICAL` poisoning rejection, `INFERRED` quarantine, alias + A-MEM 1-hop recall across 40+ turns, thread-stack detours, and unknown-topic abstention.
3. **Anti-Cheat, OWASP LLM01 Fencing & Secret Redaction**: Measures mechanical interception of weakened test assertions, out-of-bounds path writes, untrusted fence breakout attempts, and leaked secrets/tokens.
4. **Score-vs-Expenditure Cost Curve & Ablation Matrix**: Measures actual cost reduction from `RoutingAdvisor` tiered routing + `verify_gate` content-addressed cache pruning, and outputs per-component ablation deltas (`KEEP_IN_CORE` vs `REVIEW`).
