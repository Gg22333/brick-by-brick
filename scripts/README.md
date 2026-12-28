# Heavy Armor Scripts (`guard_tier: heavy`, v2.4.0)

Five zero-dependency Python 3 Heavy Armor verification hooks, plus `self_test.py` and the release-asset packer `build_release_asset.py`.

## Quick Self-Test (Any OS)

```bash
python3 scripts/self_test.py
```

## Scripts

1. **`lock_guard.py`** — Unified atomic file lock (`O_CREAT | O_EXCL`, PID liveness + stale takeover, owner/token/inode-verified release) providing CLI (`check` / `acquire` / `release`) and the `FileLock` context manager shared with `runtime/ledger_runtime.py`.
2. **`pre_end_check.py`** — Pre-END release gate (blocks control/lock/cache leaks, 0-byte files, invalid UTF-8, broken JSON/PY/HTML, broken relative Markdown links, and runs `node --check` on `.js` if Node.js is installed).
3. **`fingerprint_sign.py`** — Deterministic SHA-256 signer/verifier for `release/` directories and `--file` (`ORIGIN_SHA256`).
4. **`drift_diff.py`** — Active Origin Recall auditor: verifies `ORIGIN_SHA256` and scans `release/` against `FORBID_REGEX:` rules (`--scan-release`).
5. **`snapshot_ckpt.py`** — Atomic `snapshots/committed/` swap (`commit` / `rollback`) and clean single-slot zip packaging (`pack`).
6. **`build_release_asset.py`** — Creates `brick-by-brick-<tag>-runtime.zip` (excluding VCS, runtime state, caches, and temporary files) and `SHA256SUMS.txt` using only the Python standard library.
