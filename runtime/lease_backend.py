#!/usr/bin/env python3
"""Pluggable LeaseBackend abstraction with zero-dependency LocalFileLeaseBackend default.

Allows future distributed/remote lease backends (e.g. object-storage conditional writes,
Redis/etcd plugins) to be plugged into brick-by-brick without modifying scheduler or ledger logic.
"""

from __future__ import annotations

import abc
import importlib.util
import os
from typing import Any


def _load_lock_guard():
    runtime_dir = os.path.dirname(os.path.abspath(__file__))
    lock_guard_path = os.path.join(os.path.dirname(runtime_dir), "scripts", "lock_guard.py")
    spec = importlib.util.spec_from_file_location("_b2b_lock_guard_backend", lock_guard_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load lock_guard from {lock_guard_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_LG = _load_lock_guard()


class LeaseBackend(abc.ABC):
    """Abstract interface for brick/ledger mutual-exclusion lease backends."""

    @abc.abstractmethod
    def acquire(self, resource_key: str, owner_id: str, ttl_sec: float = 300.0, timeout_sec: float = 0.0) -> tuple[bool, dict[str, Any] | None]:
        """Acquire a lease for resource_key; return (granted, lease_meta_or_None)."""

    @abc.abstractmethod
    def release(self, resource_key: str, owner_id: str | None = None, token: str | None = None) -> tuple[str, str]:
        """Release a previously acquired lease; return (status, detail)."""


class LocalFileLeaseBackend(LeaseBackend):
    """Default zero-dependency local filesystem lease backend backed by scripts/lock_guard.py."""

    def __init__(self, lock_dir: str):
        self.lock_dir = os.path.abspath(lock_dir)
        os.makedirs(self.lock_dir, exist_ok=True)

    def _path_for(self, resource_key: str) -> str:
        safe_name = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in str(resource_key))
        return os.path.join(self.lock_dir, f".{safe_name}.lease.lock")

    def acquire(self, resource_key: str, owner_id: str, ttl_sec: float = 300.0, timeout_sec: float = 0.0) -> tuple[bool, dict[str, Any] | None]:
        return _LG.acquire_lock(
            self._path_for(resource_key),
            owner_id=owner_id,
            stale_sec=float(ttl_sec),
            timeout_sec=float(timeout_sec),
            process_bound=False,
        )

    def release(self, resource_key: str, owner_id: str | None = None, token: str | None = None) -> tuple[str, str]:
        return _LG.release_lock(
            self._path_for(resource_key),
            owner_id=owner_id,
            token=token,
        )
