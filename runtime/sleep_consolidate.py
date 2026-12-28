#!/usr/bin/env python3
"""Offline Sleep Consolidation & Pure-Stdlib MinHash Near-Duplicate Deduplication (v4.0.0).

Pure Python 3 stdlib N-gram + MinHash engine (<60 lines core):
- Filters near-duplicate OCR / long-document chunks on ingest (saving tokens).
- Consolidates semantically near-duplicate entries in `lessons.md` / text blocks offline.
"""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any


_WORD_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]", re.IGNORECASE)
_PRIME_MOD = (1 << 61) - 1


def _shingles(text: str, n: int = 3) -> set[str]:
    tokens = _WORD_RE.findall((text or "").lower())
    if not tokens:
        return set()
    if len(tokens) < n:
        return {" ".join(tokens)}
    return {" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def minhash_signature(text: str, *, num_hashes: int = 64, ngram: int = 3) -> tuple[int, ...]:
    """Compute a deterministic pure-stdlib MinHash signature over word/CJK n-grams."""
    shingles = _shingles(text, n=ngram)
    if not shingles:
        return tuple(0 for _ in range(num_hashes))
    base_hashes = [
        int.from_bytes(hashlib.blake2b(s.encode("utf-8"), digest_size=8).digest(), "big")
        for s in shingles
    ]
    sig: list[int] = []
    for k in range(num_hashes):
        a = (k * 6364136223846793005 + 1442695040888963407) | 1
        b = (k * 2862933555777941757 + 3037000493) % _PRIME_MOD
        sig.append(min(((a * h + b) % _PRIME_MOD) for h in base_hashes))
    return tuple(sig)


def minhash_jaccard(sig_a: tuple[int, ...], sig_b: tuple[int, ...]) -> float:
    """Estimate Jaccard similarity from two equal-length MinHash signatures."""
    if not sig_a or len(sig_a) != len(sig_b):
        return 0.0
    matches = sum(1 for x, y in zip(sig_a, sig_b) if x == y)
    return round(matches / len(sig_a), 4)


def deduplicate_texts(
    items: list[str],
    *,
    threshold: float = 0.75,
    num_hashes: int = 64,
    ngram: int = 3,
) -> dict[str, Any]:
    """Keep first occurrence and drop near-duplicates whose MinHash Jaccard >= threshold."""
    kept: list[str] = []
    kept_sigs: list[tuple[int, ...]] = []
    dropped_indices: list[int] = []

    for idx, text in enumerate(items):
        sig = minhash_signature(text, num_hashes=num_hashes, ngram=ngram)
        is_dup = any(minhash_jaccard(sig, prev) >= threshold for prev in kept_sigs)
        if is_dup:
            dropped_indices.append(idx)
        else:
            kept.append(text)
            kept_sigs.append(sig)

    total = len(items)
    dedup_ratio = round(len(dropped_indices) / total, 4) if total else 0.0
    return {
        "schema_version": "4.0",
        "input_count": total,
        "kept_count": len(kept),
        "dropped_count": len(dropped_indices),
        "dedup_ratio": dedup_ratio,
        "kept": kept,
        "dropped_indices": dropped_indices,
    }


def consolidate_lessons_file(lessons_path: str, *, threshold: float = 0.75) -> dict[str, Any]:
    """Offline sleep consolidation for a `lessons.md` file (merges near-duplicate bullets)."""
    if not os.path.isfile(lessons_path):
        return {"status": "skipped", "reason": "file_not_found", "kept_count": 0, "dropped_count": 0}
    with open(lessons_path, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    headers: list[str] = []
    bullets: list[str] = []
    for ln in lines:
        if ln.lstrip().startswith(("- ", "* ")):
            bullets.append(ln)
        else:
            headers.append(ln)

    res = deduplicate_texts(bullets, threshold=threshold)
    merged_lines = headers + res["kept"]
    tmp = f"{lessons_path}.sleep.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(merged_lines).rstrip() + "\n")
    os.replace(tmp, lessons_path)
    return {
        "status": "consolidated",
        "path": lessons_path,
        "kept_count": res["kept_count"],
        "dropped_count": res["dropped_count"],
        "dedup_ratio": res["dedup_ratio"],
    }
