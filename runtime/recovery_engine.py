import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from ledger_runtime import LedgerRuntime

EXCLUDED_NAMES = {"B2B_ORIGIN.md", "B2B_STATE.md", "B2B_INDEX.md", ".b2b.lock", ".DS_Store", "Thumbs.db"}
EXCLUDED_DIRS = {"__pycache__", ".pytest_cache", "cache", "snapshots", "control", ".b2b"}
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
            target = os.path.realpath(os.path.join(real_dest, member))
            if os.path.commonpath([real_dest, target]) != real_dest:
                raise ValueError(f"Zip Slip path escape in checkpoint: {member}")
            with zf.open(info, "r") as member_fp:
                while member_fp.read(65536):
                    pass
        zf.extractall(real_dest)


def save_brick_checkpoint(project_root, brick_id):
    bid = _validate_brick_id(brick_id)
    root = os.path.abspath(project_root)
    release_dir = os.path.join(root, "release")
    if not os.path.isdir(release_dir):
        raise FileNotFoundError(f"Release directory not found: {release_dir}")

    ckpt_dir = os.path.join(root, ".b2b", "checkpoints")
    os.makedirs(ckpt_dir, exist_ok=True)
    brick_zip = os.path.join(ckpt_dir, f"ckpt_{bid}.zip")
    latest_zip = os.path.join(ckpt_dir, "ckpt_latest.zip")
    tmp_zip = f"{brick_zip}.tmp.{os.getpid()}"

    count = 0
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for cur_root, dirs, files in os.walk(release_dir):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
            for fn in sorted(files):
                if fn in EXCLUDED_NAMES:
                    continue
                full = os.path.join(cur_root, fn)
                zf.write(full, os.path.relpath(full, release_dir).replace("\\", "/"))
                count += 1

    with zipfile.ZipFile(tmp_zip, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            os.remove(tmp_zip)
            raise ValueError(f"Corrupt checkpoint entry: {bad}")

    os.replace(tmp_zip, brick_zip)
    tmp_latest = f"{latest_zip}.tmp.{os.getpid()}"
    shutil.copyfile(brick_zip, tmp_latest)
    os.replace(tmp_latest, latest_zip)

    rt = LedgerRuntime(root, auto_reconcile=False)
    rt.append_event(
        "CHECKPOINT_SAVED",
        brick_id=bid,
        payload={"checkpoint_file": f"ckpt_{bid}.zip", "entries": count},
    )
    return {
        "ok": True,
        "brick_id": bid,
        "checkpoint_file": f"ckpt_{bid}.zip",
        "checkpoint_path": brick_zip,
        "entries": count,
    }


def recover_project(project_root, expected_origin_sha256=None, apply_rollback=False, target_brick=None):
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

    rt.reconcile_projection()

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
    should_rollback = apply_rollback and (needs_rollback or (bid is not None))
    if should_rollback:
        if not os.path.isfile(ckpt_zip):
            rollback_error = f"Checkpoint not found: {os.path.basename(ckpt_zip)}"
        else:
            release_dir = os.path.join(root, "release")
            stage_dir = tempfile.mkdtemp(prefix=".rb_stage_", dir=root)
            backup_dir = os.path.join(root, f".rb_backup_{os.getpid()}")
            try:
                _safe_extract_zip(ckpt_zip, stage_dir)
                if os.path.exists(backup_dir):
                    shutil.rmtree(backup_dir, ignore_errors=True)
                if os.path.exists(release_dir):
                    os.replace(release_dir, backup_dir)
                os.replace(stage_dir, release_dir)
                shutil.rmtree(backup_dir, ignore_errors=True)
                rolled_back = True
                if bid is not None:
                    rt.append_event(
                        "TIME_TRAVEL_ROLLBACK",
                        brick_id=bid,
                        payload={"checkpoint_file": os.path.basename(ckpt_zip)},
                    )
            except Exception as e:
                rollback_error = str(e)
                if os.path.exists(backup_dir) and not os.path.exists(release_dir):
                    os.replace(backup_dir, release_dir)
                shutil.rmtree(stage_dir, ignore_errors=True)

    return {
        "mode": "TIME_TRAVEL_RECOVERY" if (bid is not None and rolled_back) else "NORMAL_RECOVERY",
        "steps_executed": [
            "1_detect_interrupt",
            "2_load_checkpoint",
            "3_replay_events",
            "4_verify_chain_and_origin",
            "5_classify_bricks",
            "6_staged_atomic_rollback",
            "7_ready_for_adapter_handoff",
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
