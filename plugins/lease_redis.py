#!/usr/bin/env python3
"""Optional Redis Distributed Lease Plugin with Automatic LocalFile Fallback (v3.4.0).

Implements `LeaseBackend` ABC with exact Liskov-compatible signatures:
- `acquire(...) -> tuple[bool, dict[str, Any] | None]`
- `release(...) -> tuple[str, str]`

When `redis` is not installed or the Redis server cannot be reached, automatically
degrades to `LocalFileLeaseBackend` without errors.
"""

from __future__ import annotations

import os
import sys
from typing import Any

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from lease_backend import LeaseBackend, LocalFileLeaseBackend  # noqa: E402


class RedisLeaseBackend(LeaseBackend):
    """Multi-host Redis NX+EX lease backend with 100% automatic LocalFile fallback."""

    def __init__(
        self,
        project_root: str,
        *,
        redis_url: str = "redis://localhost:6379/0",
        key_prefix: str = "b2b:lease:",
    ) -> None:
        self.project_root = os.path.abspath(project_root)
        self.redis_url = redis_url
        self.key_prefix = key_prefix
        self._fallback = LocalFileLeaseBackend(self.project_root)
        self._client = None
        self.degraded_to_lite = False
        self.fallback_reason = ""
        self._try_connect()

    def _try_connect(self) -> None:
        try:
            import redis  # type: ignore

            client = redis.Redis.from_url(self.redis_url, socket_connect_timeout=1.0, socket_timeout=1.0)
            client.ping()
            self._client = client
            self.degraded_to_lite = False
            self.fallback_reason = ""
        except Exception as exc:
            self._client = None
            self.degraded_to_lite = True
            self.fallback_reason = f"Redis unavailable ({exc.__class__.__name__}); degraded to LocalFileLeaseBackend"

    def acquire(
        self,
        resource_key: str,
        owner_id: str,
        ttl_sec: float = 300.0,
        timeout_sec: float = 0.0,
    ) -> tuple[bool, dict[str, Any] | None]:
        if self._client is not None:
            try:
                full_key = f"{self.key_prefix}{resource_key}"
                ok = bool(self._client.set(full_key, owner_id, nx=True, ex=max(1, int(ttl_sec))))
                if ok:
                    return True, {
                        "resource_key": resource_key,
                        "owner_id": owner_id,
                        "ttl_sec": float(ttl_sec),
                        "backend": "redis",
                        "degraded_to_lite": False,
                    }
                return False, None
            except Exception as exc:
                self._client = None
                self.degraded_to_lite = True
                self.fallback_reason = f"Redis acquire failed ({exc.__class__.__name__}); degraded to LocalFile"

        granted, meta = self._fallback.acquire(
            resource_key,
            owner_id,
            ttl_sec=float(ttl_sec),
            timeout_sec=float(timeout_sec),
        )
        if granted and isinstance(meta, dict):
            meta = dict(meta)
            meta["backend"] = "local_file_fallback"
            meta["degraded_to_lite"] = True
            meta["fallback_reason"] = self.fallback_reason
        return granted, meta

    def release(
        self,
        resource_key: str,
        owner_id: str | None = None,
        token: str | None = None,
    ) -> tuple[str, str]:
        if self._client is not None:
            try:
                full_key = f"{self.key_prefix}{resource_key}"
                cur = self._client.get(full_key)
                if cur is not None and (owner_id is None or cur.decode("utf-8", errors="ignore") == owner_id):
                    self._client.delete(full_key)
                    return "RELEASED", f"redis:{resource_key}"
                return "NOT_OWNER", f"redis:{resource_key}"
            except Exception:
                self._client = None
                self.degraded_to_lite = True

        return self._fallback.release(resource_key, owner_id=owner_id, token=token)
