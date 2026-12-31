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
import stat
import tempfile
from functools import wraps
import zipfile
try:
    from lock_guard import win_safe_replace as _atomic_replace
except ImportError:
    try:
        from scripts.lock_guard import win_safe_replace as _atomic_replace
    except ImportError:
        _atomic_replace = os.replace

EXCLUDED_NAMES = {"B2B_ORIGIN.md", "B2B_STATE.md", "B2B_INDEX.md", ".b2b.lock", ".DS_Store", "Thumbs.db"}
EXCLUDED_DIRS = {"__pycache__", ".pytest_cache", "cache", "snapshots", "control", ".b2b"}


def reject_link(path):
    if not os.path.lexists(path):
        return
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Links and reparse points are not allowed in snapshots")
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        raise ValueError("Only regular files and directories are allowed")


def check_member(root, relative):
    """Validate an existing or planned member without following links."""
    reject_link(root)
    if not relative or os.path.isabs(relative) or os.path.splitdrive(relative)[0]:
        raise ValueError("Expected a relative snapshot member")
    path = root
    for part in relative.replace(os.sep, "/").split("/"):
        if part in ("", ".", "..") or "\\" in part or ":" in part:
            raise ValueError("Invalid snapshot member")
        path = os.path.join(path, part)
        reject_link(path)
    return path


def check_tree(path):
    reject_link(path)
    if not os.path.isdir(path):
        raise ValueError("Snapshot source is not a directory")
    with os.scandir(path) as entries:
        for entry in entries:
            reject_link(entry.path)
            if entry.is_dir(follow_symlinks=False):
                check_tree(entry.path)


def separate(source, dest):
    a, b = (os.path.normcase(os.path.realpath(x)) for x in (source, dest))
    if os.path.splitdrive(a)[0] == os.path.splitdrive(b)[0] and os.path.commonpath((a, b)) in (a, b):
        raise ValueError("Snapshot and release must not overlap")


def _guard(fn):
    @wraps(fn)
    def checked(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, OSError, zipfile.BadZipFile) as exc:
            print(f"SNAPSHOT: ERROR ({exc})")
            return 1
    return checked


@_guard
def cmd_commit(release_dir: str, snapshots_dir: str) -> int:
    if not os.path.isdir(release_dir):
        print(f"SNAPSHOT: ERROR (release_dir not found: {release_dir})")
        return 1
    separate(release_dir, snapshots_dir)
    check_tree(release_dir)
    reject_link(snapshots_dir)
    os.makedirs(snapshots_dir, exist_ok=True)
    committed = os.path.join(snapshots_dir, "committed")
    nxt = os.path.join(snapshots_dir, "committed.next")
    old = os.path.join(snapshots_dir, "committed.old")

    for path in (committed, nxt, old):
        reject_link(path)
    # Recover the old committed directory left by an interrupted swap.
    if not os.path.exists(committed) and os.path.isdir(old):
        _atomic_replace(old, committed)
    for p in (nxt, old):
        if os.path.exists(p):
            shutil.rmtree(p)

    try:
        shutil.copytree(release_dir, nxt, symlinks=True)
        check_tree(nxt)
        if os.path.exists(committed):
            _atomic_replace(committed, old)
        _atomic_replace(nxt, committed)
    except (OSError, ValueError) as exc:
        if not os.path.exists(committed) and os.path.isdir(old):
            _atomic_replace(old, committed)
        if os.path.isdir(nxt):
            shutil.rmtree(nxt, ignore_errors=True)
        print(f"SNAPSHOT: ERROR ({exc})")
        return 1
    if os.path.exists(old):
        shutil.rmtree(old)
    print(f"SNAPSHOT: COMMITTED_ATOMIC ({committed})")
    return 0


@_guard
def cmd_rollback(snapshots_dir: str, release_dir: str) -> int:
    committed = os.path.join(snapshots_dir, "committed")
    old = os.path.join(snapshots_dir, "committed.old")
    separate(release_dir, snapshots_dir)
    for path in (snapshots_dir, committed, old, release_dir):
        reject_link(path)
    check_tree(committed if os.path.isdir(committed) else old)
    if not os.path.isdir(committed) and os.path.isdir(old):
        _atomic_replace(old, committed)
    if not os.path.isdir(committed):
        print(f"SNAPSHOT: ERROR (committed snapshot not found: {committed})")
        return 1
    # Complete the copy before moving the current release out of the way.
    release_dir = os.path.abspath(release_dir)
    stage = release_dir + ".b2b_restore_next"
    backup = release_dir + ".b2b_restore_old"
    reject_link(stage)
    reject_link(backup)
    if not os.path.exists(release_dir) and os.path.isdir(backup):
        _atomic_replace(backup, release_dir)
    if os.path.exists(stage):
        shutil.rmtree(stage)
    if os.path.exists(backup):
        print("SNAPSHOT: ERROR (prior rollback backup exists; inspect before retry)")
        return 1
    try:
        shutil.copytree(committed, stage, symlinks=True)
        check_tree(stage)
        if os.path.exists(release_dir):
            _atomic_replace(release_dir, backup)
        _atomic_replace(stage, release_dir)
    except (OSError, ValueError) as exc:
        if not os.path.exists(release_dir) and os.path.isdir(backup):
            _atomic_replace(backup, release_dir)
        shutil.rmtree(stage, ignore_errors=True)
        print(f"SNAPSHOT: ERROR ({exc})")
        return 1
    if os.path.exists(backup):
        shutil.rmtree(backup)
    print(f"SNAPSHOT: ROLLED_BACK ({committed} -> {release_dir})")
    return 0


def write_archive(release_dir, out_zip):
    """Build a checked ZIP beside the destination without touching prior output on failure."""
    separate(release_dir, out_zip)
    check_tree(release_dir)
    reject_link(out_zip)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(out_zip)), suffix=".zip")
    count = 0
    def fail(error):
        raise error
    try:
        with os.fdopen(fd, "wb") as fp, zipfile.ZipFile(fp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for root, dirs, files in os.walk(release_dir, onerror=fail):
                dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
                for fn in sorted(files):
                    if fn in EXCLUDED_NAMES:
                        continue
                    full = os.path.join(root, fn)
                    reject_link(full)
                    archive.write(full, os.path.relpath(full, release_dir).replace(os.sep, "/"))
                    count += 1
        with zipfile.ZipFile(tmp) as archive:
            if archive.testzip() is not None:
                raise ValueError("Invalid archive CRC")
        _atomic_replace(tmp, out_zip)
        return count
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@_guard
def cmd_pack(release_dir: str, out_zip: str) -> int:
    count = write_archive(release_dir, out_zip)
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
