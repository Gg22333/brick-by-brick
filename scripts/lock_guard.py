#!/usr/bin/env python3
"""Unified atomic file lock for Track A (CLI) and Track B (runtime).

Guarantees:
  - Atomic creation via O_CREAT | O_EXCL | O_WRONLY (0o600)
  - Cross-platform PID liveness check (POSIX os.kill + Windows Kernel32 OpenProcess)
  - Process-bound runtime locks and time-bound CLI leases
  - Owner, token, and inode/dev verified release with Windows-safe retry rename-then-unlink
"""

import argparse
import math
from contextlib import contextmanager
import ctypes
import json
import os
import sys
import time
import uuid

_WIN_RETRY_ERRNOS = {5, 32, 33}  # ACCESS_DENIED, SHARING_VIOLATION, LOCK_VIOLATION


def _is_transient_win_error(exc):
    if isinstance(exc, PermissionError):
        return True
    winerr = getattr(exc, "winerror", None)
    return winerr in _WIN_RETRY_ERRNOS


def win_safe_replace(src, dst, retries=8, base_delay=0.015):
    """Cross-platform os.replace with transient Windows sharing/permission retry."""
    for attempt in range(retries):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if attempt < retries - 1 and _is_transient_win_error(exc):
                time.sleep(base_delay * (1.5 ** attempt))
                continue
            raise


def win_safe_unlink(path, retries=8, base_delay=0.015):
    """Cross-platform os.unlink with transient Windows sharing/permission retry."""
    for attempt in range(retries):
        try:
            os.unlink(path)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            if attempt < retries - 1 and _is_transient_win_error(exc):
                time.sleep(base_delay * (1.5 ** attempt))
                continue
            raise


def _read_meta_and_stat(lock_path):
    try:
        with open(lock_path, "r", encoding="utf-8") as f:
            st = os.fstat(f.fileno())
            try:
                meta = json.load(f)
            except Exception:
                meta = {}
            return meta, st
    except FileNotFoundError:
        return None, None
    except Exception:
        return {}, None


def _pid_alive_windows(pid):
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    ERROR_ACCESS_DENIED = 5
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        err = kernel32.GetLastError()
        return err == ERROR_ACCESS_DENIED
    try:
        exit_code = ctypes.c_ulong()
        if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return exit_code.value == STILL_ACTIVE
        return False
    finally:
        kernel32.CloseHandle(handle)


def _pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        try:
            return _pid_alive_windows(pid)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False


@contextmanager
def _metadata_guard(directory):
    """Serialize create, stale takeover and release on a stable OS lock object (POSIX + Windows)."""
    if os.name == "nt":
        import errno
        import msvcrt
        fd = os.open(os.path.join(directory, ".b2b.metadata.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        locked = False
        try:
            if os.fstat(fd).st_size == 0:
                try:
                    os.write(fd, b"\0")
                except PermissionError:
                    # Another process holds the msvcrt lock on byte 0 while this
                    # handle still observes a zero-length file: treat as contention.
                    pass
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                locked = True
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    yield False
                    return
                raise
            yield True
        finally:
            if locked:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            os.close(fd)
        return
    import fcntl
    fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def _try_acquire(path, owner, ttl, bound):
    meta, st = _read_meta_and_stat(path)
    if meta is not None:
        if not isinstance(meta, dict) or st is None:
            return None
        holder = meta.get("pid")
        if meta.get("process_bound", True) and holder is not None:
            reclaim = not _pid_alive(holder)
        else:
            # A competitor cannot shorten a lease by asking for a smaller TTL.
            expires = meta.get("expires_at", st.st_mtime + ttl)
            reclaim = isinstance(expires, (int, float)) and time.time() >= expires
        if not reclaim:
            return None
        win_safe_unlink(path)
    now = time.time()
    info = dict(owner=owner, token=uuid.uuid4().hex, pid=os.getpid(),
                ts=now, process_bound=bound)
    if not bound:
        info["expires_at"] = now + ttl
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(info, stream)
            stream.flush()
            st = os.fstat(stream.fileno())
    except BaseException:
        win_safe_unlink(path)
        raise
    return dict(info, dev=st.st_dev, inode=st.st_ino)


def acquire_lock(lock_path, owner_id="b2b", stale_sec=3600.0, timeout_sec=0.0, poll_interval=0.01, process_bound=True):
    path = os.path.abspath(lock_path)
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    ttl = float(stale_sec)
    if not math.isfinite(ttl) or ttl < 0:
        raise ValueError("Invalid lease lifetime")
    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    while True:
        with _metadata_guard(directory) as held:
            if held:
                info = _try_acquire(path, owner_id, ttl, process_bound)
                if info:
                    return True, info
        if time.monotonic() >= deadline:
            return False, None
        time.sleep(poll_interval)


def release_lock(lock_path, owner_id=None, token=None, expected_inode=None, expected_dev=None):
    directory = os.path.dirname(os.path.abspath(lock_path))
    if not os.path.isdir(directory):
        return "ABSENT", ""
    deadline = time.monotonic() + 10
    while True:
        with _metadata_guard(directory) as held:
            if held:
                return _release_locked(lock_path, owner_id, token, expected_inode, expected_dev)
        if time.monotonic() >= deadline:
            raise TimeoutError("Timed out waiting to release lock")
        time.sleep(0.01)


def _release_locked(lock_path, owner_id=None, token=None, expected_inode=None, expected_dev=None):
    abs_lock = os.path.abspath(lock_path)
    lock_dir = os.path.dirname(abs_lock)
    meta, st = _read_meta_and_stat(abs_lock)
    if meta is None:
        return "ABSENT", ""
    if owner_id is not None and meta.get("owner") != owner_id:
        return "OWNER_MISMATCH", f"expected={meta.get('owner')} got={owner_id}"
    if not token or meta.get("token") != token:
        return "TOKEN_MISMATCH", lock_path
    if expected_inode is not None and st is not None and st.st_ino != expected_inode:
        return "INODE_MISMATCH", lock_path
    if expected_dev is not None and st is not None and st.st_dev != expected_dev:
        return "INODE_MISMATCH", lock_path

    rel_tmp = os.path.join(lock_dir, f".releasing.{os.getpid()}.{uuid.uuid4().hex}.lock")
    try:
        if st is not None:
            cur_st = os.stat(abs_lock)
            if cur_st.st_ino != st.st_ino or cur_st.st_dev != st.st_dev:
                return "INODE_MISMATCH", lock_path
        win_safe_replace(abs_lock, rel_tmp)
        try:
            win_safe_unlink(rel_tmp)
        except OSError:
            pass
        return "RELEASED", ""
    except FileNotFoundError:
        return "ABSENT", ""


class FileLock:
    """Context manager wrapper around acquire_lock / release_lock."""

    def __init__(self, lock_path, owner_id="ledger", timeout_sec=30.0, stale_sec=300.0, poll_interval=0.01):
        self.lock_path = os.path.abspath(lock_path)
        self.owner_id = owner_id
        self.timeout_sec = timeout_sec
        self.stale_sec = stale_sec
        self.poll_interval = poll_interval
        self.token = None
        self.inode = None
        self.dev = None

    def __enter__(self):
        ok, info = acquire_lock(
            self.lock_path,
            owner_id=self.owner_id,
            stale_sec=self.stale_sec,
            timeout_sec=self.timeout_sec,
            poll_interval=self.poll_interval,
        )
        if not ok:
            raise TimeoutError(f"Lock timeout: {self.lock_path}")
        self.release_status = None
        self.token = info["token"]
        self.inode = info["inode"]
        self.dev = info["dev"]
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.token is None:
            return
        try:
            status, _ = release_lock(
                self.lock_path,
                owner_id=self.owner_id,
                token=self.token,
                expected_inode=self.inode,
                expected_dev=self.dev,
            )
            self.release_status = status
        except Exception:
            if exc_type is None:
                raise
        finally:
            self.token = None
            self.inode = None
            self.dev = None


def acquire(lock_path, owner_id, stale_sec=3600):
    ok, info = acquire_lock(lock_path, owner_id=owner_id, stale_sec=stale_sec, timeout_sec=0.0, process_bound=False)
    if ok:
        print(f"LOCK_ACQUIRED: {lock_path} owner={owner_id} token={info['token']}")
        return 0
    print(f"LOCK_BUSY: {lock_path}", file=sys.stderr)
    return 2


def release(lock_path, owner_id=None, token=None):
    status, detail = release_lock(lock_path, owner_id=owner_id, token=token)
    if status == "ABSENT":
        print(f"LOCK_ABSENT: {lock_path}")
        return 0
    if status == "RELEASED":
        print(f"LOCK_RELEASED: {lock_path}")
        return 0
    if status == "OWNER_MISMATCH":
        print(f"LOCK_OWNER_MISMATCH: {detail}", file=sys.stderr)
        return 3
    if status == "TOKEN_MISMATCH":
        print(f"LOCK_TOKEN_MISMATCH: {lock_path}", file=sys.stderr)
        return 3
    print(f"LOCK_INODE_MISMATCH: {lock_path}", file=sys.stderr)
    return 3


def check(lock_path):
    if os.path.exists(lock_path):
        print(f"LOCK_EXISTS: {lock_path}")
        return 1
    print(f"LOCK_FREE: {lock_path}")
    return 0


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    p_acq = sub.add_parser("acquire")
    p_acq.add_argument("lock_path")
    p_acq.add_argument("owner_id")
    p_acq.add_argument("--stale-sec", type=int, default=3600)
    p_rel = sub.add_parser("release")
    p_rel.add_argument("lock_path")
    p_rel.add_argument("--owner", default=None)
    p_rel.add_argument("--token", default=None)
    p_chk = sub.add_parser("check")
    p_chk.add_argument("lock_path")
    args = p.parse_args()
    if args.cmd == "acquire":
        sys.exit(acquire(args.lock_path, args.owner_id, stale_sec=args.stale_sec))
    elif args.cmd == "release":
        sys.exit(release(args.lock_path, owner_id=args.owner, token=args.token))
    elif args.cmd == "check":
        sys.exit(check(args.lock_path))


if __name__ == "__main__":
    main()
