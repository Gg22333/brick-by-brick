# Brick-by-Brick v5.3 — T00 Baseline Lock & Evidence Boundary

**Document Role:** Work Package `T00` (`v5.3.0-pre`)  
**Baseline Release:** `v5.2.2` (`pyproject.toml` and `server.json` intentionally held at `5.2.2` until final maintainer sign-off)

## 1. Locked `v5.2.2` Release Artifacts & SHA-256 Digests

| Tier | Artifact | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| Plugin (Desktop) | `brick-by-brick-v5.2.2-plugin.zip` | `218,824` | `b427b7cc6f98b59e0212e057ed02e9d25218befd7481ff150d39e3a18f0c4460` |
| Skill (Web Chat) | `brick-by-brick-v5.2.2-skill.zip` | `29,731` | `9826e9aa7856d1050d4c1d259b117e62f9ecacb50073f7701d9381c047da43ac` |
| Runtime (Source/CI) | `brick-by-brick-v5.2.2-runtime.zip` | `385,349` | `0d7329d5afb3f4b756aed239c29c57f2db2b948fe984b109c47dfb90247a3381` |

## 2. Historical Test & Quality Baseline
- Pre-v5.3 regression suite: `181` unit tests passing under `python3 -B -W error::ResourceWarning -m unittest discover -s tests`.
- Heavy Armor self-test: `scripts/self_test.py` (`5/5` scripts verified).
- Pre-end release hygiene: `scripts/pre_end_check.py .` (`0` leaks, `0` UTF-8 errors, `0` syntax errors).

## 3. Evidence Boundary (Strict Non-Overclaim Policy)
- **Field-test incident note**: User-reported field feedback mentioned 16 validation bypass attempts during continuous-mode execution caught via cross-model audit. Because raw event logs from that session were not preserved, `16` is treated strictly as qualitative design motivation—**never** as an independently verified vulnerability count or detection rate.
- **Protocol vs. Runtime honesty**: Pure-protocol constraints (`Mode B` / `Track A`) are explicitly labeled self-reported; mechanical enforcement claims apply strictly to `Mode A` / `Track B` Python stdlib runtime gates.

## 4. Unverified Items Held Open Pending Host Execution
1. Native **Windows** and **macOS** end-to-end test execution (sandbox tests run on Linux `Python 3.11`).
2. **R07** live three-arm paired empirical trials (`raw_agent` vs `protocol_only` vs `runtime_full`, `>=10` paired tasks per arm across 4 task categories).
3. Real-world weak-network latency measurement for `docs/version.json` end-to-end timeout behavior.
