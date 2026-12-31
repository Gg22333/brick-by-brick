"""Construct historical v5.1.6 logs offline for tests of downstream readers only."""
import hashlib
import json
import time


def legacy_record(rt, event_type, brick_id, state_from, state_to,
                  payload=None, idempotency_key=None, redact=True):
    from ledger_runtime import GENESIS_HASH, redact_obj
    events = rt.read_events()
    payload = payload or {}
    if redact:
        payload, _ = redact_obj(payload)
    rec = dict(seq=len(events) + 1, ts=time.time(), event_type=event_type, brick_id=brick_id,
               state_from=state_from, state_to=state_to, payload=payload,
               prev_hash=events[-1]["event_hash"] if events else GENESIS_HASH)
    if idempotency_key:
        rec["idempotency_key"] = idempotency_key
    rec["event_hash"] = hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    with open(rt.events_path, "a", encoding="utf-8") as out:
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
    rt.reconcile_projection()
    return rec
