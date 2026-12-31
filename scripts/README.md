# Heavy Armor Scripts (`guard_tier: heavy`, v2.6.0)

Five zero-dependency Python 3 verification & packaging hooks plus `self_test.py`.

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

## 5.2 lock lifecycle

Use `lock_guard.py acquire <lock> <owner>` and retain the returned token privately.
Use `lock_guard.py release <lock> --owner <owner> --token <token>` to release.
The issuing process sets the lease lifetime. All writers must use the same runtime
generation on the same host. Do not use shared network mounts for these locks.
