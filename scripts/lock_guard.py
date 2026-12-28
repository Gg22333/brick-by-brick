#!/usr/bin/env python3
"""Unified atomic file lock for Track A (CLI) and Track B (runtime).

Guarantees:
  - Atomic creation via O_CREAT | O_EXCL | O_WRONLY (0o600)
  - PID liveness check + mtime expiry stale-lock atomic takeover
  - Owner, token, and inode/dev verified release with atomic rename-then-unlink
"""

import argparse
import json
import os
import sys
import time
import uuid


def _replace_with_retry(src, dst, timeout_sec=2.0, poll_interval=0.002):
    """Retry transient sharing violations (notably Windows open readers)."""
    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    while True:
        try:
            os.replace(src, dst)
            return
        except FileNotFoundError:
            raise
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(poll_interval)


def _unlink_with_retry(path, timeout_sec=2.0, poll_interval=0.002):
    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    while True:
        try:
            os.unlink(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(poll_interval)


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


def _pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        # Never use os.kill(pid, 0) on Windows: signal 0 is CTRL_C_EVENT,
        # which can broadcast Ctrl+C to the console process group.
        import ctypes
        from ctypes import wintypes

        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(process_query_limited_information, False, int(pid))
        if not handle:
            # Access denied still means the process exists; unknown errors
            # are treated as not-alive so stale locks can be reclaimed.
            return ctypes.get_last_error() == 5
        try:
            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False


def acquire_lock(lock_path, owner_id="b2b", stale_sec=3600.0, timeout_sec=0.0, poll_interval=0.01):
    abs_lock = os.path.abspath(lock_path)
    lock_dir = os.path.dirname(abs_lock)
    os.makedirs(lock_dir, exist_ok=True)
    token = uuid.uuid4().hex
    pid = os.getpid()
    deadline = time.monotonic() + max(0.0, float(timeout_sec))

    while True:
        ts = time.time()
        payload = json.dumps({
            "owner": owner_id,
            "token": token,
            "pid": pid,
            "ts": ts,
        }).encode("utf-8")
        try:
            fd = os.open(abs_lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                os.write(fd, payload)
                st = os.fstat(fd)
            finally:
                os.close(fd)
            return True, {
                "owner": owner_id,
                "token": token,
                "pid": pid,
                "ts": ts,
                "dev": st.st_dev,
                "inode": st.st_ino,
            }
        except FileExistsError:
            meta, st = _read_meta_and_stat(abs_lock)
            if meta is None:
                continue
            holder_pid = meta.get("pid")
            dead_pid = (holder_pid is not None) and (not _pid_alive(holder_pid))
            expired = (st is not None) and ((time.time() - st.st_mtime) > stale_sec)
            if dead_pid or expired:
                stale_tmp = os.path.join(lock_dir, f".stale.{pid}.{uuid.uuid4().hex}.lock")
                try:
                    if st is not None:
                        cur_st = os.stat(abs_lock)
                        if cur_st.st_ino != st.st_ino or cur_st.st_dev != st.st_dev:
                            continue
                    _replace_with_retry(abs_lock, stale_tmp, timeout_sec=0.2)
                    try:
                        _unlink_with_retry(stale_tmp, timeout_sec=0.2)
                    except OSError:
                        pass
                    continue
                except FileNotFoundError:
                    continue
                except OSError:
                    pass
            if timeout_sec <= 0 or time.monotonic() >= deadline:
                return False, None
            time.sleep(poll_interval)


def release_lock(lock_path, owner_id=None, token=None, expected_inode=None, expected_dev=None):
    abs_lock = os.path.abspath(lock_path)
    lock_dir = os.path.dirname(abs_lock)
    meta, st = _read_meta_and_stat(abs_lock)
    if meta is None:
        return "ABSENT", ""
    if owner_id is not None and meta.get("owner") != owner_id:
        return "OWNER_MISMATCH", f"expected={meta.get('owner')} got={owner_id}"
    if token is not None and meta.get("token") != token:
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
        _replace_with_retry(abs_lock, rel_tmp)
        try:
            _unlink_with_retry(rel_tmp)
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
        self.token = info["token"]
        self.inode = info["inode"]
        self.dev = info["dev"]
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.token is None:
            return
        release_exc = None
        try:
            release_lock(
                self.lock_path,
                owner_id=self.owner_id,
                token=self.token,
                expected_inode=self.inode,
                expected_dev=self.dev,
            )
        except Exception as exc:
            release_exc = exc
        finally:
            self.token = None
            self.inode = None
            self.dev = None
        if exc_type is None and release_exc is not None:
            raise release_exc


def acquire(lock_path, owner_id, stale_sec=3600):
    ok, info = acquire_lock(lock_path, owner_id=owner_id, stale_sec=stale_sec, timeout_sec=0.0)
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
