# Heavy Reference Plugins, Elastic Context Compression & Base+Delta Snapshots (`v3.4.0`)

`brick-by-brick v3.4.0` completes all four optional Heavy reference plugins under `plugins/` (with 100% automatic Lite fallback) and upgrades the zero-dependency core with elastic context compression and compact Base+Delta snapshots.

## 1. Optional Heavy Plugins (`plugins/`)

- **`plugins/verifier_cdp.py`**: Runs headless Chromium/Playwright console & overflow checks when installed; automatically falls back to zero-dep static HTML hygiene checks (`degraded_to_lite=True`) when absent.
- **`plugins/memory_hybrid.py`**: Implements `MemoryBackend` with pure-stdlib **1-bit binary semantic fingerprints** (`int` bitmask + `.bit_count()` Hamming similarity, zero NumPy) and **Matryoshka (MRL) 64/128/256-bit prefix truncation** (32x smaller than float32), plus optional external embedder hook with automatic fallback.
- **`plugins/lease_redis.py`**: Implements multi-host Redis `SET NX EX` locks with 100% automatic fallback to `LocalFileLeaseBackend` when `redis` is not installed or unreachable.
- **`plugins/routing_telemetry.py`**: Adapts model tier from `.b2b/events.jsonl` historical failure rates while enforcing **minimum dwell-time Hysteresis** (`min_dwell_steps=2`) to prevent tier oscillation.

## 2. Elastic Prefix Compression & Base+Delta Snapshots

- **`context_gateway.build_elastic_prefix_package()`**: Locks `B2B_ORIGIN.md` as an immutable **Attention Sink** at prefix index 0, prioritizes Heavy Hitters + active sliding window, compresses older bricks to 1-line SHA-256 summaries, and supports `raw_context=True` bypass.
- **`snapshot_backend.BaseDeltaSnapshotBackend`**: Freezes the initial workspace into content-addressed SHA-256 blobs and stores subsequent snapshots as compact JSON deltas (`get_snapshot_backend(root, mode="base_delta")`).
