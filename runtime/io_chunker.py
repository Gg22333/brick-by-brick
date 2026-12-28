#!/usr/bin/env python3
"""Zero-dependency Large-I/O Chunker, Manifest Pointer Store, Map-Reduce Assembler & Budget Gate.

Implements pure Python 3 stdlib primitives for large inputs and large outputs:
  - Resumable cursor-based input slicing (.b2b/io/<manifest_id>/io_manifest.json)
  - Logical paragraph/line boundary splitting with configurable overlap
  - Idempotent per-chunk output materialization with SHA-256 verification
  - Fail-Closed Map-Reduce output assembly (blocks incomplete or tampered chunks)
  - In-flight Budget-as-Control admission & backpressure gate (ADMIT / BACKPRESSURE_WARN / REJECT_OVER_BUDGET)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

from ledger_runtime import LedgerRuntime


def _safe_resolve(root: str, rel: str) -> str:
    real_root = os.path.realpath(root)
    target = os.path.realpath(os.path.join(real_root, rel))
    if os.path.commonpath([real_root, target]) != real_root:
        raise ValueError(f"Path escapes project root: {rel}")
    return target


def _safe_id(raw: str, label: str = "id") -> str:
    val = str(raw or "").strip()
    if not val or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", val):
        raise ValueError(f"Invalid {label}: {raw!r}")
    return val


def _manifest_dir(project_root: str, manifest_id: str) -> str:
    mid = _safe_id(manifest_id, "manifest_id")
    return os.path.join(os.path.abspath(project_root), ".b2b", "io", mid)


def _manifest_path(project_root: str, manifest_id: str) -> str:
    return os.path.join(_manifest_dir(project_root, manifest_id), "io_manifest.json")


def _atomic_write_json(path: str, data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _atomic_write_text(path: str, text: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    raw = text.encode("utf-8")
    with open(tmp, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return hashlib.sha256(raw).hexdigest()


def _split_text_logical(text: str, max_chars: int, overlap_chars: int) -> list[tuple[int, int, str]]:
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be >= 0 and < max_chars")
    n = len(text)
    if n == 0:
        raise ValueError("Cannot slice empty input file")

    chunks: list[tuple[int, int, str]] = []
    start = 0
    while start < n:
        hard_end = min(start + max_chars, n)
        end = hard_end
        if hard_end < n:
            # Prefer paragraph boundary, then newline boundary, within the back half of the window
            min_cut = start + max(1, max_chars // 2)
            para = text.rfind("\n\n", min_cut, hard_end)
            if para != -1:
                end = para + 2
            else:
                nl = text.rfind("\n", min_cut, hard_end)
                if nl != -1:
                    end = nl + 1
        chunks.append((start, end, text[start:end]))
        if end >= n:
            break
        next_start = max(start + 1, end - overlap_chars)
        start = next_start
    return chunks


def slice_input(
    project_root: str,
    source_path: str,
    manifest_id: str,
    max_chars: int = 8000,
    overlap_chars: int = 200,
) -> dict[str, Any]:
    """Slice a large input file into bounded chunks and create an io_manifest.json pointer file."""
    root = os.path.abspath(project_root)
    mid = _safe_id(manifest_id, "manifest_id")
    src_abs = _safe_resolve(root, source_path)
    if not os.path.isfile(src_abs):
        raise FileNotFoundError(f"Source file not found: {source_path}")

    with open(src_abs, "rb") as f:
        raw_bytes = f.read()
    source_sha = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8")

    segments = _split_text_logical(text, max_chars=max_chars, overlap_chars=overlap_chars)
    mdir = _manifest_dir(root, mid)
    chunks_dir = os.path.join(mdir, "chunks")
    os.makedirs(chunks_dir, exist_ok=True)

    chunk_entries: list[dict[str, Any]] = []
    for idx, (s_off, e_off, seg_text) in enumerate(segments, start=1):
        cid = f"chunk_{idx:04d}"
        cpath = os.path.join(chunks_dir, f"{cid}.txt")
        csha = _atomic_write_text(cpath, seg_text)
        chunk_entries.append(
            {
                "chunk_id": cid,
                "index": idx,
                "start_offset": s_off,
                "end_offset": e_off,
                "char_len": len(seg_text),
                "sha256": csha,
                "chunk_path": os.path.relpath(cpath, root).replace("\\", "/"),
                "status": "PENDING",
                "output_path": None,
                "output_sha256": None,
                "output_bytes": 0,
            }
        )

    manifest = {
        "manifest_id": mid,
        "source_path": os.path.relpath(src_abs, root).replace("\\", "/"),
        "source_sha256": source_sha,
        "source_chars": len(text),
        "max_chars": max_chars,
        "overlap_chars": overlap_chars,
        "total_chunks": len(chunk_entries),
        "completed_chunks": 0,
        "chunks": chunk_entries,
    }
    mpath = _manifest_path(root, mid)
    _atomic_write_json(mpath, manifest)

    rt = LedgerRuntime(root)
    rt.append_event(
        "IO_MANIFEST_CREATED",
        brick_id=mid,
        payload={
            "manifest_id": mid,
            "source_path": manifest["source_path"],
            "source_sha256": source_sha[:12],
            "total_chunks": len(chunk_entries),
        },
    )

    return {
        "manifest_id": mid,
        "manifest_path": mpath,
        "source_sha256": source_sha,
        "total_chunks": len(chunk_entries),
        "completed_chunks": 0,
    }


def load_manifest(project_root: str, manifest_id: str) -> dict[str, Any]:
    mpath = _manifest_path(project_root, manifest_id)
    if not os.path.isfile(mpath):
        raise FileNotFoundError(f"Manifest not found: {mpath}")
    with open(mpath, "r", encoding="utf-8") as f:
        return json.load(f)


def next_chunk(project_root: str, manifest_id: str) -> dict[str, Any]:
    """Return pointer metadata for the next PENDING chunk (resumable cursor)."""
    manifest = load_manifest(project_root, manifest_id)
    for ch in manifest["chunks"]:
        if ch["status"] != "DONE":
            return {
                "done": False,
                "manifest_id": manifest["manifest_id"],
                "remaining": manifest["total_chunks"] - manifest["completed_chunks"],
                "total_chunks": manifest["total_chunks"],
                "chunk": ch,
            }
    return {
        "done": True,
        "manifest_id": manifest["manifest_id"],
        "remaining": 0,
        "total_chunks": manifest["total_chunks"],
        "chunk": None,
    }


def commit_chunk_output(
    project_root: str,
    manifest_id: str,
    chunk_id: str,
    output_content: str | None = None,
    output_file: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Persist processed output for one chunk, advance cursor watermark, and log to ledger."""
    if output_content is None and output_file is None:
        raise ValueError("Provide either output_content or output_file")
    root = os.path.abspath(project_root)
    mid = _safe_id(manifest_id, "manifest_id")
    cid = _safe_id(chunk_id, "chunk_id")
    manifest = load_manifest(root, mid)

    target_entry = None
    for ch in manifest["chunks"]:
        if ch["chunk_id"] == cid:
            target_entry = ch
            break
    if target_entry is None:
        raise ValueError(f"Unknown chunk_id {cid} in manifest {mid}")

    if output_file is not None:
        src_out = _safe_resolve(root, output_file)
        if not os.path.isfile(src_out):
            raise FileNotFoundError(f"Output file not found: {output_file}")
        with open(src_out, "r", encoding="utf-8") as f:
            text_out = f.read()
    else:
        text_out = str(output_content)

    out_dir = os.path.join(_manifest_dir(root, mid), "outputs")
    os.makedirs(out_dir, exist_ok=True)
    out_abs = os.path.join(out_dir, f"{cid}.out")
    out_sha = _atomic_write_text(out_abs, text_out)
    out_bytes = len(text_out.encode("utf-8"))

    target_entry["status"] = "DONE"
    target_entry["output_path"] = os.path.relpath(out_abs, root).replace("\\", "/")
    target_entry["output_sha256"] = out_sha
    target_entry["output_bytes"] = out_bytes
    manifest["completed_chunks"] = sum(1 for c in manifest["chunks"] if c["status"] == "DONE")
    _atomic_write_json(_manifest_path(root, mid), manifest)

    rt = LedgerRuntime(root)
    ev = rt.append_event(
        "IO_CHUNK_COMMITTED",
        brick_id=f"{mid}:{cid}",
        payload={
            "manifest_id": mid,
            "chunk_id": cid,
            "output_sha256": out_sha[:12],
            "output_bytes": out_bytes,
        },
        idempotency_key=idempotency_key,
    )

    return {
        "manifest_id": mid,
        "chunk_id": cid,
        "output_path": target_entry["output_path"],
        "output_sha256": out_sha,
        "output_bytes": out_bytes,
        "completed_chunks": manifest["completed_chunks"],
        "total_chunks": manifest["total_chunks"],
        "event_seq": ev["seq"],
    }


def reduce_outputs(
    project_root: str,
    manifest_id: str,
    target_output_path: str,
    separator: str = "\n\n",
    require_complete: bool = True,
) -> dict[str, Any]:
    """Fail-Closed Map-Reduce assembly of verified chunk outputs into one target artifact."""
    root = os.path.abspath(project_root)
    mid = _safe_id(manifest_id, "manifest_id")
    manifest = load_manifest(root, mid)
    target_abs = _safe_resolve(root, target_output_path)

    pending = [c["chunk_id"] for c in manifest["chunks"] if c["status"] != "DONE"]
    if require_complete and pending:
        raise ValueError(f"Cannot reduce incomplete manifest {mid}; pending chunks: {pending}")

    parts: list[str] = []
    for ch in manifest["chunks"]:
        if ch["status"] != "DONE":
            continue
        out_rel = ch.get("output_path")
        if not out_rel:
            raise ValueError(f"Missing output_path for chunk {ch['chunk_id']}")
        out_abs = _safe_resolve(root, out_rel)
        if not os.path.isfile(out_abs):
            raise FileNotFoundError(f"Chunk output file missing: {out_rel}")
        with open(out_abs, "rb") as f:
            raw = f.read()
        actual_sha = hashlib.sha256(raw).hexdigest()
        if actual_sha != ch.get("output_sha256"):
            raise ValueError(
                f"FAIL_CLOSED: Chunk output tampered for {ch['chunk_id']} "
                f"(expected={str(ch.get('output_sha256'))[:12]}, actual={actual_sha[:12]})"
            )
        parts.append(raw.decode("utf-8"))

    assembled = separator.join(parts)
    final_sha = _atomic_write_text(target_abs, assembled)
    final_bytes = len(assembled.encode("utf-8"))

    rt = LedgerRuntime(root)
    ev = rt.append_event(
        "IO_REDUCED",
        brick_id=mid,
        payload={
            "manifest_id": mid,
            "target_output_path": os.path.relpath(target_abs, root).replace("\\", "/"),
            "chunks_assembled": len(parts),
            "output_bytes": final_bytes,
            "output_sha256": final_sha[:12],
        },
    )

    return {
        "manifest_id": mid,
        "target_output_path": os.path.relpath(target_abs, root).replace("\\", "/"),
        "chunks_assembled": len(parts),
        "output_bytes": final_bytes,
        "output_sha256": final_sha,
        "event_seq": ev["seq"],
    }


def check_budget_admission(
    project_root: str,
    planned_bytes: int = 0,
    planned_retries: int = 0,
    max_bytes: int = 200_000,
    max_retries: int = 5,
    warn_ratio: float = 0.8,
) -> dict[str, Any]:
    """In-flight Budget-as-Control admission & backpressure gate."""
    if max_bytes <= 0 or max_retries <= 0:
        raise ValueError("max_bytes and max_retries must be positive")
    root = os.path.abspath(project_root)
    events_path = os.path.join(root, ".b2b", "events.jsonl")

    used_bytes = 0
    used_retries = 0
    if os.path.isfile(events_path):
        with open(events_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                ev = json.loads(line)
                payload = ev.get("payload") or {}
                if ev.get("event_type") == "IO_CHUNK_COMMITTED":
                    used_bytes += int(payload.get("output_bytes", 0))
                if ev.get("state_to") in ("FAILED", "RECOVERY"):
                    used_retries += 1

    proj_bytes = used_bytes + max(0, int(planned_bytes))
    proj_retries = used_retries + max(0, int(planned_retries))
    byte_ratio = round(proj_bytes / max_bytes, 4)
    retry_ratio = round(proj_retries / max_retries, 4)
    peak_ratio = max(byte_ratio, retry_ratio)

    if proj_bytes > max_bytes or proj_retries > max_retries:
        decision = "REJECT_OVER_BUDGET"
        admitted = False
    elif peak_ratio >= warn_ratio:
        decision = "BACKPRESSURE_WARN"
        admitted = True
    else:
        decision = "ADMIT"
        admitted = True

    return {
        "decision": decision,
        "admitted": admitted,
        "used_bytes": used_bytes,
        "projected_bytes": proj_bytes,
        "max_bytes": max_bytes,
        "byte_ratio": byte_ratio,
        "used_retries": used_retries,
        "projected_retries": proj_retries,
        "max_retries": max_retries,
        "retry_ratio": retry_ratio,
        "warn_ratio": warn_ratio,
    }
