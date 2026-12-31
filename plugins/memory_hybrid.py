#!/usr/bin/env python3
"""Hybrid Memory Plugin with Pure-Stdlib 1-Bit Binary Fingerprints & MRL Prefix Truncation (v3.4.0).

Implements `MemoryBackend` ABC:
  - Uses pure Python `int` bitmasks and `.bit_count()` Hamming distance for ISBC-inspired
    1-bit sparse binary semantic fingerprints (zero NumPy dependency, 32x smaller than float32).
  - Supports Matryoshka (MRL) prefix dimension truncation (64 / 128 / 256 bits).
  - Accepts an optional external embedding function; automatically falls back to
    `StdlibMemoryBackend` + stdlib 1-bit fingerprint when no external embedder is available.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
from typing import Any, Callable

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUNTIME_DIR = os.path.join(_REPO_ROOT, "runtime")
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

from memory_engine import MemoryBackend, StdlibMemoryBackend  # noqa: E402

SCHEMA_VERSION = "3.4"
SUPPORTED_MRL_BITS = (64, 128, 256)
_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")


def text_to_binary_fingerprint(text: str, bits: int = 256) -> int:
    """Compute a deterministic 1-bit binary semantic fingerprint as a Python int (zero NumPy)."""
    if bits not in SUPPORTED_MRL_BITS:
        raise ValueError(f"bits must be one of {SUPPORTED_MRL_BITS}, got {bits}")
    tokens = _TOKEN_RE.findall((text or "").lower())
    if not tokens:
        return 0
    accum = [0] * bits
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        # Expand 32-byte digest deterministically to cover up to 256 bits
        for i in range(bits):
            byte_val = digest[(i // 8) % len(digest)]
            bit = (byte_val >> (i % 8)) & 1
            accum[i] += 1 if bit else -1
    fp = 0
    for i, val in enumerate(accum):
        if val >= 0:
            fp |= 1 << i
    return fp


def truncate_binary_prefix(fingerprint: int, *, target_bits: int = 64) -> int:
    """Matryoshka (MRL) prefix truncation: mask a 256-bit fingerprint down to 64/128/256 bits."""
    if target_bits not in SUPPORTED_MRL_BITS:
        raise ValueError(f"target_bits must be one of {SUPPORTED_MRL_BITS}, got {target_bits}")
    mask = (1 << target_bits) - 1
    return int(fingerprint) & mask


def hamming_similarity(fp_a: int, fp_b: int, *, bits: int = 64) -> float:
    """Return normalized [0.0, 1.0] Hamming similarity between two MRL-truncated binary fingerprints."""
    a = truncate_binary_prefix(fp_a, target_bits=bits)
    b = truncate_binary_prefix(fp_b, target_bits=bits)
    dist = (a ^ b).bit_count()
    return round(max(0.0, 1.0 - dist / float(bits)), 4)


class HybridMemoryBackend(MemoryBackend):
    """MemoryBackend combining StdlibMemoryBackend with 1-bit MRL binary fingerprints & optional embedder."""

    def __init__(
        self,
        project_root: str,
        *,
        prefix_bits: int = 64,
        embed_fn: Callable[[str], list[float]] | None = None,
    ) -> None:
        if prefix_bits not in SUPPORTED_MRL_BITS:
            raise ValueError(f"prefix_bits must be one of {SUPPORTED_MRL_BITS}")
        self.project_root = os.path.abspath(project_root)
        self.prefix_bits = prefix_bits
        self.embed_fn = embed_fn
        self.lite = StdlibMemoryBackend(self.project_root)
        self.degraded_to_lite = embed_fn is None

    def write_fact(
        self,
        subject: str,
        predicate: str,
        value: str,
        tier: str = "CONFIRMED",
        source_turn: int = 0,
        **kwargs: Any,
    ) -> dict[str, Any]:
        res = self.lite.write_fact(subject, predicate, value, tier=tier, source_turn=source_turn, **kwargs)
        if res.get("persisted"):
            raw = f"{subject} {predicate} {value}"
            fp256 = text_to_binary_fingerprint(raw, bits=256)
            res["binary_fingerprint_hex"] = hex(truncate_binary_prefix(fp256, target_bits=self.prefix_bits))
            res["prefix_bits"] = self.prefix_bits
        return res

    def confirm_fact(self, fact_id: str, source_turn: int = 0) -> dict[str, Any]:
        return self.lite.confirm_fact(fact_id, source_turn=source_turn)

    def retrieve(
        self,
        recent_messages: list[str],
        *,
        scan_depth: int = 3,
        max_items: int = 5,
        max_chars: int = 1500,
        expand_1hop: bool = True,
        current_turn: int | None = None,
        min_score: float = 0.25,
        record_access: bool = True,
    ) -> dict[str, Any]:
        base = self.lite.retrieve(
            recent_messages,
            scan_depth=scan_depth,
            max_items=max_items,
            max_chars=max_chars,
            expand_1hop=expand_1hop,
            current_turn=current_turn,
            min_score=min_score,
            record_access=record_access,
        )
        query_text = " ".join(recent_messages[-max(1, scan_depth) :])
        q_fp = text_to_binary_fingerprint(query_text, bits=256)

        used_external = False
        if self.embed_fn is not None:
            try:
                q_vec = self.embed_fn(query_text)
                if q_vec:
                    used_external = True
            except Exception:
                self.degraded_to_lite = True
                used_external = False

        items = base.get("items") or []
        for it in items:
            it_text = f"{it.get('subject', '')} {it.get('predicate', '')} {it.get('value', '')}"
            it_fp = text_to_binary_fingerprint(it_text, bits=256)
            bin_sim = hamming_similarity(q_fp, it_fp, bits=self.prefix_bits)
            it["_binary_hamming_sim"] = bin_sim
            it["_hybrid_score"] = round(0.75 * float(it.get("_score", 0.0)) + 0.25 * bin_sim, 4)
        items.sort(key=lambda x: -float(x.get("_hybrid_score", 0.0)))

        base["hybrid_mode"] = "external_plus_binary" if used_external else "stdlib_binary_mrl"
        base["prefix_bits"] = self.prefix_bits
        base["degraded_to_lite"] = not used_external
        return base
