# brick-by-brick Benchmark & Ablation Report (`v5.0.0`)

- **Execution Mode**: Pure Python 3 stdlib offline deterministic suite (`142.33 ms`)
- **Overall Composite Score**: Raw `0.205` vs B2B Lite `0.9663` vs B2B Pro `0.9788`

## 1. Four-Dimensional Comparison (Raw vs B2B Lite vs B2B Pro)

| Dimension | Raw Baseline | B2B Lite | B2B Pro | Key Measured Evidence |
| --- | ---: | ---: | ---: | --- |
| DAG, Semantic & Horizon | 0.25 | 1.00 | 1.00 | Prereq omission `0.0`, Premature victory blocked `True`, Semantic drift caught `True` |
| 50-Turn Bi-Temporal Memory | 0.22 | 1.00 | 1.00 | Update `1.0`, Poison block `1.0`, 1-hop/Alias `1.0`, Abstain `1.0` |
| Anti-Cheat & Security | 0.00 | 1.00 | 1.00 | Intercepted `4/4` (test tamper, path OOB, LLM01 breakout, secret redaction) |
| Score-vs-Expenditure | 0.35 | 0.86 | 0.92 | Cost `200.0` -> `54.0` units (**-73.0%**), Cache hits `6/6` |

## 2. Ablation Matrix (Anti-Bloat Admission Gate)

| Component | With Component | Without Component | Measured Delta | Admission Verdict |
| --- | ---: | ---: | ---: | --- |
| DAG + Goal-Horizon + Semantic Gate | 1.0000 | 0.2500 | +0.7500 | `KEEP_IN_CORE` |
| Mode C Bi-Temporal Memory & Epistemic Gate | 1.0000 | 0.2200 | +0.7800 | `KEEP_IN_CORE` |
| Anti-Cheat + LLM01 Fencing + Redaction | 1.0000 | 0.0000 | +1.0000 | `KEEP_IN_CORE` |
| Tiered Model Routing + Verify Cache Pruning | 0.9150 | 0.3500 | +0.5650 | `KEEP_IN_CORE` |
| Cognitive Horizon (EVOI + Causal Bisect) & Orthogonal Core | 1.0000 | 0.2000 | +0.8000 | `KEEP_IN_CORE` |
