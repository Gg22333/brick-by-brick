import hashlib
import importlib.util
import json
import os
import re
import shutil
import tempfile
import zipfile
from ledger_runtime import LedgerRuntime, FileLock

def _snapshot_module():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "snapshot_ckpt.py")
    spec = importlib.util.spec_from_file_location("_b2b_snapshot", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_snapshot = _snapshot_module()
SAFE_BRICK_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _validate_brick_id(brick_id):
    if not isinstance(brick_id, str) or not SAFE_BRICK_RE.match(brick_id):
        raise ValueError(f"Invalid brick_id for checkpoint: {brick_id!r}")
    return brick_id


def _safe_extract_zip(zip_path, dest_dir):
    real_dest = os.path.realpath(dest_dir)
    with zipfile.ZipFile(zip_path, "r") as zf:
        if zf.testzip() is not None:
            raise ValueError("Checkpoint ZIP CRC check failed")
        for info in zf.infolist():
            member = info.filename
            if member.startswith("/") or member.startswith("\\"):
                raise ValueError(f"Unsafe absolute path in checkpoint: {member}")
            try:
                target = _snapshot.check_member(real_dest, member.rstrip("/"))
            except ValueError as exc:
                raise ValueError("Zip Slip or invalid checkpoint member") from exc
            if os.path.commonpath([real_dest, target]) != real_dest:
                raise ValueError(f"Zip Slip path escape in checkpoint: {member}")
            with zf.open(info, "r") as member_fp:
                while member_fp.read(65536):
                    pass
        zf.extractall(real_dest)


def _digest(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _checkpoint_lock(project_root):
    return FileLock(os.path.join(project_root, ".b2b", ".checkpoint.lock"), owner_id="checkpoint")


def save_brick_checkpoint(project_root, brick_id):
    with _checkpoint_lock(project_root):
        if any(os.path.lexists(os.path.join(project_root, ".b2b", marker))
               for marker in ("snapshot.pending", "rollback.previous")):
            raise RuntimeError("Unfinished rollback. Run recovery before saving another checkpoint.")
        return _save_checkpoint(project_root, brick_id)


def _save_checkpoint(project_root, brick_id):
    bid = _validate_brick_id(brick_id)
    root = os.path.abspath(project_root)
    release_dir = os.path.join(root, "release")
    if not os.path.isdir(release_dir):
        raise FileNotFoundError(f"Release directory not found: {release_dir}")

    ckpt_dir = os.path.join(root, ".b2b", "checkpoints")
    _snapshot.check_member(root, ".b2b/checkpoints")
    os.makedirs(ckpt_dir, exist_ok=True)
    brick_zip = os.path.join(ckpt_dir, f"ckpt_{bid}.zip")
    latest_zip = os.path.join(ckpt_dir, "ckpt_latest.zip")
    _snapshot.reject_link(ckpt_dir)
    _snapshot.reject_link(latest_zip)
    if bid.casefold() == "latest":
        raise ValueError("latest is reserved for the rolling checkpoint")
    rt = LedgerRuntime(root, auto_reconcile=False)
    rt.reconcile_projection()
    count = _snapshot.write_archive(release_dir, brick_zip)
    digest = _digest(brick_zip)
    fd, tmp_latest = tempfile.mkstemp(dir=ckpt_dir)
    try:
        with os.fdopen(fd, "wb") as out, open(brick_zip, "rb") as src:
            shutil.copyfileobj(src, out)
        os.replace(tmp_latest, latest_zip)
    finally:
        if os.path.exists(tmp_latest):
            os.unlink(tmp_latest)

    rt.append_event(
        "CHECKPOINT_SAVED",
        brick_id=bid,
        payload={"checkpoint_file": f"ckpt_{bid}.zip", "entries": count, "archive_sha256": digest},
    )
    return {
        "ok": True,
        "brick_id": bid,
        "checkpoint_file": f"ckpt_{bid}.zip",
        "checkpoint_path": brick_zip,
        "entries": count,
    }


def recover_project(project_root, expected_origin_sha256=None, apply_rollback=False, target_brick=None):
    with _checkpoint_lock(project_root):
        return _recover_locked(project_root, expected_origin_sha256, apply_rollback, target_brick)


def _recover_locked(project_root, expected_origin_sha256, apply_rollback, target_brick):
    root = os.path.abspath(project_root)
    b2b = os.path.join(root, ".b2b")
    events_path = os.path.join(b2b, "events.jsonl")
    origin_path = os.path.join(b2b, "B2B_ORIGIN.md")
    ckpt_dir = os.path.join(b2b, "checkpoints")
    if target_brick is not None:
        bid = _validate_brick_id(target_brick)
        ckpt_zip = os.path.join(ckpt_dir, f"ckpt_{bid}.zip")
    else:
        bid = None
        ckpt_zip = os.path.join(ckpt_dir, "ckpt_latest.zip")

    origin_ok = False
    actual_origin_hash = None
    if os.path.isfile(origin_path):
        with open(origin_path, "rb") as f:
            actual_origin_hash = hashlib.sha256(f.read()).hexdigest()[:12]
        origin_ok = True if not expected_origin_sha256 else (actual_origin_hash == expected_origin_sha256)

    rt = LedgerRuntime(root, auto_reconcile=False)
    chain_ok, chain_count, chain_reason = rt.verify_chain()

    if (not chain_ok) or (expected_origin_sha256 and not origin_ok):
        reason = chain_reason if not chain_ok else "ORIGIN_SHA256_MISMATCH"
        return {
            "mode": "FAIL_CLOSED_MANUAL_RECOVERY",
            "steps_executed": ["1_detect_interrupt", "4_verify_chain_and_origin_FAILED_HALT"],
            "origin_ok": origin_ok,
            "origin_sha256": actual_origin_hash,
            "chain_ok": chain_ok,
            "chain_count": chain_count,
            "chain_reason": reason,
            "projection_consistent": rt.projection_consistent() if chain_ok else False,
            "event_count": -1,
            "brick_states": {},
            "recommended_actions": {"GLOBAL": "MANUAL_RECOVERY_REQUIRED"},
            "target_brick": bid,
            "checkpoint_present": os.path.isfile(ckpt_zip),
            "rolled_back": False,
        }

    release_dir = os.path.join(root, "release")
    backup_dir = os.path.join(b2b, "rollback.previous")
    resumed = False
    if os.path.lexists(os.path.join(b2b, "snapshot.pending")):
        return {"mode": "FAIL_CLOSED_MANUAL_RECOVERY", "chain_ok": chain_ok,
                "rolled_back": False, "rollback_error": "PENDING_FILE_RESTORE_REQUIRES_REVIEW"}
    if os.path.lexists(backup_dir):
        _snapshot.reject_link(backup_dir)
        _snapshot.reject_link(release_dir)
        if not apply_rollback or os.path.exists(release_dir) or not os.path.isdir(backup_dir):
            return {"mode": "FAIL_CLOSED_MANUAL_RECOVERY", "rolled_back": False,
                    "chain_ok": True, "rollback_error": "PENDING_BACKUP_REQUIRES_REVIEW",
                    "backup_path": backup_dir}
        os.replace(backup_dir, release_dir)
        resumed = True

    try:
        rt.reconcile_projection()
    except RuntimeError as exc:
        if not str(exc).startswith("LEDGER_BEHIND_PROJECTION"):
            raise
        return {"mode": "FAIL_CLOSED_MANUAL_RECOVERY", "rolled_back": False,
                "chain_ok": chain_ok, "projection_consistent": False,
                "rollback_error": str(exc), "restored_previous_release": resumed}

    events = []
    if os.path.isfile(events_path):
        with open(events_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    events.append(json.loads(line))

    brick_states = {}
    for ev in events:
        ev_bid = ev.get("brick_id", "GLOBAL")
        if ev.get("state_to"):
            brick_states[ev_bid] = ev["state_to"]

    actions = {}
    needs_rollback = False
    for ev_bid, st in brick_states.items():
        if st in ("RUNNING", "VERIFYING", "FAILED"):
            actions[ev_bid] = "ROLLBACK_OR_RETRY"
            needs_rollback = True
        elif st == "COMMIT_ALLOWED":
            actions[ev_bid] = "FINALIZE_COMMIT"
        else:
            actions[ev_bid] = "KEEP"

    rolled_back = False
    rollback_error = None
    should_rollback = apply_rollback and not resumed and (needs_rollback or (bid is not None))
    if should_rollback:
        if not os.path.isfile(ckpt_zip):
            rollback_error = f"Checkpoint not found: {os.path.basename(ckpt_zip)}"
        else:
            stage_dir = tempfile.mkdtemp(prefix=".rb_stage_", dir=root)
            try:
                for path in (ckpt_dir, ckpt_zip, release_dir, backup_dir):
                    _snapshot.reject_link(path)
                saved = next((e for e in reversed(events) if e.get("event_type") == "CHECKPOINT_SAVED"
                              and (bid is None or e.get("brick_id") == bid)), None)
                digest = saved["payload"].get("archive_sha256") if saved else None
                if digest and _digest(ckpt_zip) != digest:
                    raise ValueError("Checkpoint digest differs from recorded commit")
                _safe_extract_zip(ckpt_zip, stage_dir)
                if os.path.exists(backup_dir):
                    raise ValueError("Prior recovery backup requires inspection")
                if os.path.exists(release_dir):
                    os.replace(release_dir, backup_dir)
                os.replace(stage_dir, release_dir)
                rolled_back = True
                if bid is not None:
                    rt.append_event(
                        "TIME_TRAVEL_ROLLBACK",
                        brick_id=bid,
                        payload={"checkpoint_file": os.path.basename(ckpt_zip)},
                    )
                if os.path.isdir(backup_dir):
                    shutil.rmtree(backup_dir)
            except Exception as e:
                rollback_error = str(e)
                if os.path.exists(backup_dir) and not os.path.exists(release_dir):
                    os.replace(backup_dir, release_dir)
                shutil.rmtree(stage_dir, ignore_errors=True)

    return {
        "mode": ("FAIL_CLOSED_MANUAL_RECOVERY" if rollback_error else
                 "RESTORED_PREVIOUS_RELEASE" if resumed else
                 "TIME_TRAVEL_RECOVERY" if bid is not None and rolled_back else "NORMAL_RECOVERY"),
        "restored_previous_release": resumed,
        "steps_executed": [
            "1_detect_interrupt",
            "2_load_checkpoint",
            "3_replay_events",
            "4_verify_chain_and_origin",
            "5_classify_bricks",
            "6_staged_atomic_rollback",
            "7_review_required" if rollback_error else "7_ready_for_adapter_handoff",
        ],
        "origin_ok": origin_ok,
        "origin_sha256": actual_origin_hash,
        "chain_ok": True,
        "chain_count": chain_count,
        "chain_reason": chain_reason,
        "projection_consistent": rt.projection_consistent(),
        "event_count": len(events),
        "brick_states": brick_states,
        "recommended_actions": actions,
        "target_brick": bid,
        "checkpoint_present": os.path.isfile(ckpt_zip),
        "rolled_back": rolled_back,
        "rollback_error": rollback_error,
    }
