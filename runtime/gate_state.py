"""Local verification receipts. Writers cooperate with the ledger lock.

Only the most recent attempt for a brick may grant a commit. Hashes detect
changes within this workspace, and carry no identity or signature guarantees.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from functools import wraps
from pathlib import Path

from ledger_runtime import FileLock, win_safe_replace


def local_path(root, name):
    root = Path(root).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("File outside project")
    return path


def atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".b2b-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        win_safe_replace(tmp, str(path))
    finally:
        Path(tmp).unlink(missing_ok=True)


def atomic_json(path, data):
    atomic_bytes(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


def gate_lock(root):
    base = local_path(root, ".b2b")
    base.mkdir(exist_ok=True, parents=True)
    return FileLock(base / ".ledger.lock", owner_id=f"verification:{os.getpid()}")


def serialized(func):
    @wraps(func)
    def update(project_root, *args, **kwargs):
        with gate_lock(project_root):
            return func(project_root, *args, **kwargs)
    return update


def digest(path):
    if not path.is_file():
        return "missing"
    with path.open("rb") as stream:
        sha = hashlib.sha256()
        for block in iter(lambda: stream.read(131072), b""):
            sha.update(block)
    return sha.hexdigest()


def _hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _reviews(base, brick):
    path = base / "independent_reviews.jsonl"
    if not path.exists():
        return None
    lines = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or not row.get("brick_id"):
                raise ValueError("Invalid review log")
            if row["brick_id"] == brick:
                lines.append(row)
    return _hash(lines) if lines else None


def plan_policy(root, brick):
    """Only explicit opt-ins apply. A brick can strengthen project defaults."""
    path = Path(root) / ".b2b" / "plan.json"
    if not path.is_file():
        return {}
    plan = json.loads(path.read_text(encoding="utf-8"))
    layers = [plan] + [b for b in plan.get("bricks", []) if isinstance(b, dict) and b.get("id") == brick]
    return {key: True for key in ("strict_integrity", "strict_review")
            if any(layer.get(key) is True for layer in layers)}


def snapshot(root, brick, paths):
    """Bind all observed inputs, including protected files outside target_files."""
    base = local_path(root, ".b2b")
    contract = base / "acceptance_contract.json"
    pointer = base / "active_charter_index.json"
    deps = set(paths)
    meta = [base / "B2B_ORIGIN.md", contract, pointer]
    if contract.is_file():
        deps.update(json.loads(contract.read_text(encoding="utf-8"))["protected_files"])
    if pointer.is_file():
        from charter_bundle import _charter_dir
        cid = json.loads(pointer.read_text(encoding="utf-8"))["active_charter_id"]
        folder = _charter_dir(root, cid)
        bundle = folder / "index_bundle.json"
        meta.extend(folder / n for n in ("project_plan.json", "execution_plan.json",
                                          "implementation_charter.json", "index_bundle.json"))
        if bundle.is_file():
            gates = json.loads(bundle.read_text(encoding="utf-8"))["hard_gates"]
            deps.update(gates.get("required_deliverables", []))
            deps.update(gates.get("protected_files", []))
    files = {str(name): digest(local_path(root, name)) for name in deps}
    policy = [digest(local_path(root, path)) for path in meta]
    return _hash([brick, policy, _reviews(base, brick), files, plan_policy(root, brick)]), files


def receipt_path(root, brick):
    return local_path(root, ".b2b/evidence") / ("decision_" + _hash(brick) + ".json")


def begin(root, brick):
    token = uuid.uuid4().hex
    with gate_lock(root):
        atomic_json(receipt_path(root, brick), {"attempt": token, "commit_allowed": False})
    return token


def validate_latest(root, brick, *, required=False):
    """Caller holds the ledger lock. Legacy bricks without gates remain usable."""
    path = receipt_path(root, brick)
    base = Path(root) / ".b2b"
    if not path.exists():
        if (required or plan_policy(root, brick) or (base / "acceptance_contract.json").exists()
                or (base / "active_charter_index.json").exists() or _reviews(base, brick)):
            raise ValueError("Verification required for this brick")
        return None
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("commit_allowed") is not True or state.get("brick_id") != brick:
        raise ValueError("Latest verification is pending or rejected")
    evidence = path.parent / (state["evidence_id"] + ".json")
    if digest(evidence) != state["evidence_digest"]:
        raise ValueError("Verification evidence changed or missing")
    if snapshot(root, brick, state["paths"])[0] != state["snapshot"]:
        raise ValueError("Verification is stale, verify the current inputs again")
    return state
