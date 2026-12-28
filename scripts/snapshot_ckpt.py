#!/usr/bin/env python3
"""Heavy Armor Gate 4: Atomic Snapshot Swap & Clean Single-Slot Packager.

Eliminates hand-written zip/copy code by providing deterministic:
  - commit <release_dir> <snapshots_dir> : Atomic swap of snapshots/committed/
  - rollback <snapshots_dir> <release_dir> : Restore release/ from snapshots/committed/
  - pack <release_dir> <out_zip> : Clean zip packaging (strictly excludes control/lock/cache)
Exit 0 on success, Exit 1 on error.
"""

import argparse
import os
import shutil
import sys
import zipfile

EXCLUDED_NAMES = {"B2B_ORIGIN.md", "B2B_STATE.md", "B2B_INDEX.md", ".b2b.lock", ".DS_Store", "Thumbs.db"}
EXCLUDED_DIRS = {"__pycache__", ".pytest_cache", "cache", "snapshots", "control", ".b2b"}


def cmd_commit(release_dir: str, snapshots_dir: str) -> int:
    if not os.path.isdir(release_dir):
        print(f"SNAPSHOT: ERROR (release_dir not found: {release_dir})")
        return 1
    os.makedirs(snapshots_dir, exist_ok=True)
    committed = os.path.join(snapshots_dir, "committed")
    nxt = os.path.join(snapshots_dir, "committed.next")
    old = os.path.join(snapshots_dir, "committed.old")

    for p in (nxt, old):
        if os.path.exists(p):
            shutil.rmtree(p)

    shutil.copytree(release_dir, nxt)
    if os.path.exists(committed):
        os.rename(committed, old)
    os.rename(nxt, committed)
    if os.path.exists(old):
        shutil.rmtree(old)
    print(f"SNAPSHOT: COMMITTED_ATOMIC ({committed})")
    return 0


def cmd_rollback(snapshots_dir: str, release_dir: str) -> int:
    committed = os.path.join(snapshots_dir, "committed")
    if not os.path.isdir(committed):
        print(f"SNAPSHOT: ERROR (committed snapshot not found: {committed})")
        return 1
    if os.path.exists(release_dir):
        shutil.rmtree(release_dir)
    shutil.copytree(committed, release_dir)
    print(f"SNAPSHOT: ROLLED_BACK ({committed} -> {release_dir})")
    return 0


def cmd_pack(release_dir: str, out_zip: str) -> int:
    if not os.path.isdir(release_dir):
        print(f"PACK: ERROR (release_dir not found: {release_dir})")
        return 1
    tmp_zip = out_zip + ".tmp"
    count = 0
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(release_dir):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
            for fn in sorted(files):
                if fn in EXCLUDED_NAMES:
                    continue
                full = os.path.join(root, fn)
                zf.write(full, os.path.relpath(full, release_dir).replace("\\", "/"))
                count += 1
    with zipfile.ZipFile(tmp_zip, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            os.remove(tmp_zip)
            print(f"PACK: ERROR (corrupt zip entry: {bad})")
            return 1
    os.replace(tmp_zip, out_zip)
    print(f"PACK: OK ({out_zip}, entries={count}, bytes={os.path.getsize(out_zip)})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="brick-by-brick atomic snapshot & packager")
    sub = parser.add_subparsers(dest="action", required=True)

    p_c = sub.add_parser("commit")
    p_c.add_argument("release_dir")
    p_c.add_argument("snapshots_dir")

    p_r = sub.add_parser("rollback")
    p_r.add_argument("snapshots_dir")
    p_r.add_argument("release_dir")

    p_p = sub.add_parser("pack")
    p_p.add_argument("release_dir")
    p_p.add_argument("out_zip")

    args = parser.parse_args()
    if args.action == "commit":
        return cmd_commit(args.release_dir, args.snapshots_dir)
    if args.action == "rollback":
        return cmd_rollback(args.snapshots_dir, args.release_dir)
    if args.action == "pack":
        return cmd_pack(args.release_dir, args.out_zip)
    return 1


if __name__ == "__main__":
    sys.exit(main())
