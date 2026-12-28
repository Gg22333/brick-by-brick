import hashlib
import importlib.util
import json
import os
import sqlite3
import time


def _load_lock_guard():
    runtime_dir = os.path.dirname(os.path.abspath(__file__))
    lock_guard_path = os.path.join(os.path.dirname(runtime_dir), "scripts", "lock_guard.py")
    spec = importlib.util.spec_from_file_location("_b2b_lock_guard", lock_guard_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load unified lock_guard from {lock_guard_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_LOCK_GUARD = _load_lock_guard()
FileLock = _LOCK_GUARD.FileLock
win_safe_replace = _LOCK_GUARD.win_safe_replace
win_safe_unlink = _LOCK_GUARD.win_safe_unlink

def _load_redaction():
    try:
        import redaction as _red
        return _red
    except ImportError:
        runtime_dir = os.path.dirname(os.path.abspath(__file__))
        red_path = os.path.join(runtime_dir, "redaction.py")
        spec = importlib.util.spec_from_file_location("redaction", red_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Unable to load redaction from {red_path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


_REDACTION = _load_redaction()
redact_obj = _REDACTION.redact_obj


VALID_STATES = {
    "PROJECT_CREATED", "PLANNING", "ORIGIN_FROZEN", "READY",
    "RUNNING", "VERIFYING", "COMMIT_ALLOWED", "COMMITTED",
    "NEXT_BRICK", "COMPLETED", "FAILED", "RECOVERY", "BLOCKED",
}

ALLOWED_TRANSITIONS = {
    "PROJECT_CREATED": {"PLANNING"},
    "PLANNING": {"ORIGIN_FROZEN", "BLOCKED"},
    "ORIGIN_FROZEN": {"READY"},
    "READY": {"RUNNING", "BLOCKED"},
    "RUNNING": {"VERIFYING", "FAILED", "BLOCKED"},
    "VERIFYING": {"COMMIT_ALLOWED", "FAILED"},
    "COMMIT_ALLOWED": {"COMMITTED"},
    "COMMITTED": {"NEXT_BRICK", "COMPLETED"},
    "NEXT_BRICK": {"READY"},
    "FAILED": {"RECOVERY", "BLOCKED"},
    "RECOVERY": {"READY", "COMMITTED", "BLOCKED"},
    "BLOCKED": {"READY", "RECOVERY"},
    "COMPLETED": set(),
}

GENESIS_HASH = "0" * 64


def _norm_rel(path):
    p = str(path or "").replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p.rstrip("/")


def _evaluate_risk_gates(gate_policy, change_stats):
    """Evaluate risk-tiered automatic GATE_POLICY rules against change_stats."""
    reasons = []
    details = {}
    if not isinstance(gate_policy, dict) or not isinstance(change_stats, dict):
        return reasons, details

    max_lines = gate_policy.get("max_lines_changed")
    if max_lines is not None:
        lines_changed = int(change_stats.get("lines_changed", 0) or 0)
        if lines_changed > int(max_lines):
            reasons.append("RISK_LINES_EXCEEDED")
            details["lines_changed"] = lines_changed
            details["max_lines_changed"] = int(max_lines)

    if gate_policy.get("block_deletions"):
        deleted = change_stats.get("files_deleted")
        has_del = False
        if isinstance(deleted, int) and deleted > 0:
            has_del = True
        elif isinstance(deleted, (list, tuple, set)) and len(deleted) > 0:
            has_del = True
        if has_del:
            reasons.append("RISK_FILE_DELETION")
            details["files_deleted"] = list(deleted) if isinstance(deleted, (list, tuple, set)) else deleted

    protected_prefixes = gate_policy.get("protected_prefixes") or []
    touched_paths = change_stats.get("touched_paths") or []
    if protected_prefixes and touched_paths:
        norm_prefixes = [_norm_rel(p) for p in protected_prefixes if _norm_rel(p)]
        hits = []
        for tp in touched_paths:
            ntp = _norm_rel(tp)
            for pref in norm_prefixes:
                if ntp == pref or ntp.startswith(pref + "/"):
                    hits.append(ntp)
                    break
        if hits:
            reasons.append("RISK_PROTECTED_PATH")
            details["protected_hits"] = hits

    return reasons, details


def _canonical_event_dict(rec):
    obj = {
        "seq": rec["seq"],
        "ts": rec["ts"],
        "event_type": rec["event_type"],
        "brick_id": rec["brick_id"],
        "state_from": rec["state_from"],
        "state_to": rec["state_to"],
        "prev_hash": rec["prev_hash"],
        "payload": rec.get("payload", {}),
    }
    if "idempotency_key" in rec:
        obj["idempotency_key"] = rec["idempotency_key"]
    return obj


class LedgerRuntime:
    def __init__(self, project_root, auto_reconcile=True, lock_timeout_sec=30.0, stale_lock_sec=300.0, db_timeout_sec=30.0):
        self.root = os.path.abspath(project_root)
        self.b2b = os.path.join(self.root, ".b2b")
        for sub in ("events", "contexts", "checkpoints", "evidence"):
            os.makedirs(os.path.join(self.b2b, sub), exist_ok=True)
        for sub in ("release", "cache", "artifacts"):
            os.makedirs(os.path.join(self.root, sub), exist_ok=True)
        self.events_path = os.path.join(self.b2b, "events.jsonl")
        self.db_path = os.path.join(self.b2b, "runtime.db")
        self.ledger_lock = os.path.join(self.b2b, ".ledger.lock")
        self.lock_timeout_sec = float(lock_timeout_sec)
        self.stale_lock_sec = float(stale_lock_sec)
        self.db_timeout_sec = float(db_timeout_sec)
        # Serialize initial schema/journal-mode setup with ledger writes.
        # Concurrent PRAGMA journal_mode=WAL can fail immediately with
        # "database is locked" on a fresh database even with busy_timeout.
        with self._lock():
            self._init_db()
        if auto_reconcile:
            self.reconcile_projection()

    def _lock(self):
        return FileLock(
            self.ledger_lock,
            owner_id=f"ledger:{os.getpid()}",
            timeout_sec=self.lock_timeout_sec,
            stale_sec=self.stale_lock_sec,
        )

    def _connect_db(self, db_path=None, journal_mode="WAL"):
        target = db_path or self.db_path
        con = sqlite3.connect(target, timeout=self.db_timeout_sec)
        con.execute(f"PRAGMA busy_timeout={int(self.db_timeout_sec * 1000)}")
        if journal_mode:
            con.execute(f"PRAGMA journal_mode={journal_mode}")
        con.execute("PRAGMA synchronous=NORMAL")
        return con

    def _init_db(self, db_path=None, journal_mode="WAL"):
        con = self._connect_db(db_path=db_path, journal_mode=journal_mode)
        try:
            cur = con.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY,
                    ts REAL,
                    event_type TEXT,
                    brick_id TEXT,
                    state_from TEXT,
                    state_to TEXT,
                    prev_hash TEXT,
                    event_hash TEXT,
                    payload_json TEXT,
                    idempotency_key TEXT DEFAULT ''
                )
            """)
            cols = {row[1] for row in cur.execute("PRAGMA table_info(events)").fetchall()}
            if "idempotency_key" not in cols:
                cur.execute("ALTER TABLE events ADD COLUMN idempotency_key TEXT DEFAULT ''")
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_events_idem
                ON events(idempotency_key)
                WHERE idempotency_key IS NOT NULL AND idempotency_key != ''
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS bricks (
                    brick_id TEXT PRIMARY KEY,
                    state TEXT,
                    evidence_id TEXT,
                    updated_ts REAL
                )
            """)
            con.commit()
        finally:
            con.close()

    def _last_chain_state(self):
        if not os.path.exists(self.events_path):
            return 0, GENESIS_HASH
        last_seq = 0
        last_hash = GENESIS_HASH
        with open(self.events_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                last_seq = int(rec.get("seq", last_seq + 1))
                last_hash = rec.get("event_hash", GENESIS_HASH)
        return last_seq, last_hash

    def _find_by_idempotency_key(self, idempotency_key):
        if not idempotency_key or not os.path.exists(self.events_path):
            return None
        with open(self.events_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("idempotency_key") == idempotency_key:
                    return rec
        return None

    def append_event(
        self,
        event_type,
        brick_id="GLOBAL",
        state_from="",
        state_to="",
        payload=None,
        idempotency_key=None,
        redact=True,
    ):
        payload = payload or {}
        if redact and payload:
            payload, _red_count = redact_obj(payload)
        idem = (idempotency_key or "").strip() if idempotency_key is not None else ""
        with self._lock():
            if idem:
                existing = self._find_by_idempotency_key(idem)
                if existing is not None:
                    same_shape = (
                        existing.get("event_type") == event_type
                        and existing.get("brick_id") == brick_id
                        and existing.get("state_from") == state_from
                        and existing.get("state_to") == state_to
                        and existing.get("payload", {}) == payload
                    )
                    if not same_shape:
                        raise ValueError(f"Idempotency key conflict for key={idem}")
                    res = dict(existing)
                    res["deduplicated"] = True
                    return res

            seq, prev_hash = self._last_chain_state()
            seq += 1
            ts = time.time()
            raw_payload = json.dumps(payload, sort_keys=True, ensure_ascii=False)
            rec = {
                "seq": seq,
                "ts": ts,
                "event_type": event_type,
                "brick_id": brick_id,
                "state_from": state_from,
                "state_to": state_to,
                "prev_hash": prev_hash,
                "payload": payload,
            }
            if idem:
                rec["idempotency_key"] = idem
            canonical = json.dumps(_canonical_event_dict(rec), sort_keys=True, ensure_ascii=False)
            ev_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            rec["event_hash"] = ev_hash

            line = json.dumps(rec, ensure_ascii=False)
            with open(self.events_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
            self._project_event(rec, raw_payload)
            return rec

    def _project_event(self, rec, raw_payload, db_path=None, journal_mode="WAL"):
        con = self._connect_db(db_path=db_path, journal_mode=journal_mode)
        try:
            cur = con.cursor()
            cur.execute("BEGIN IMMEDIATE")
            cur.execute(
                "INSERT OR IGNORE INTO events (seq, ts, event_type, brick_id, state_from, state_to, prev_hash, event_hash, payload_json, idempotency_key) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rec["seq"], rec["ts"], rec["event_type"], rec["brick_id"],
                    rec["state_from"], rec["state_to"], rec["prev_hash"], rec["event_hash"],
                    raw_payload, rec.get("idempotency_key", ""),
                ),
            )
            if rec["state_to"]:
                cur.execute(
                    "INSERT INTO bricks (brick_id, state, evidence_id, updated_ts) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(brick_id) DO UPDATE SET state=excluded.state, "
                    "evidence_id=COALESCE(excluded.evidence_id, bricks.evidence_id), updated_ts=excluded.updated_ts",
                    (rec["brick_id"], rec["state_to"], rec["payload"].get("evidence_id"), rec["ts"]),
                )
            con.commit()
        finally:
            con.close()

    def verify_chain(self):
        if not os.path.exists(self.events_path):
            return True, 0, "EMPTY"
        expected_seq = 1
        prev_hash = GENESIS_HASH
        with open(self.events_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    return False, expected_seq, "JSON_CORRUPT"
                if int(rec.get("seq", -1)) != expected_seq:
                    return False, expected_seq, "SEQ_MISMATCH"
                if rec.get("prev_hash") != prev_hash:
                    return False, expected_seq, "PREV_HASH_MISMATCH"
                canonical = json.dumps(_canonical_event_dict(rec), sort_keys=True, ensure_ascii=False)
                calc = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                if calc != rec.get("event_hash"):
                    return False, expected_seq, "HASH_MISMATCH"
                prev_hash = rec["event_hash"]
                expected_seq += 1
        return True, expected_seq - 1, "OK"

    def transition(
        self,
        brick_id,
        current_state,
        next_state,
        payload=None,
        idempotency_key=None,
        gate_policy=None,
        approved=False,
        change_stats=None,
    ):
        if current_state not in VALID_STATES or next_state not in VALID_STATES:
            raise ValueError(f"Invalid state: {current_state} -> {next_state}")
        if next_state not in ALLOWED_TRANSITIONS.get(current_state, set()):
            raise RuntimeError(f"Illegal transition for {brick_id}: {current_state} -> {next_state}")

        interrupt_set = set()
        if isinstance(gate_policy, dict):
            interrupt_set = set(gate_policy.get("interrupt_before") or [])
        elif isinstance(gate_policy, (list, tuple, set)):
            interrupt_set = set(gate_policy)

        eff_stats = change_stats if change_stats is not None else (payload or {}).get("change_stats")
        gate_reasons = []
        risk_details = {}
        if not approved:
            if next_state in interrupt_set or brick_id in interrupt_set:
                gate_reasons.append("HUMAN_APPROVAL_REQUIRED")
            risk_reasons, risk_details = _evaluate_risk_gates(gate_policy, eff_stats)
            gate_reasons.extend(risk_reasons)

        if (not approved) and gate_reasons:
            pause_payload = dict(payload or {})
            pause_payload["blocked_target_state"] = next_state
            pause_payload["reason"] = gate_reasons[0]
            pause_payload["gate_reasons"] = gate_reasons
            if risk_details:
                pause_payload["risk_details"] = risk_details
            pause_idem = f"{idempotency_key}:gate_pause" if idempotency_key else None
            ev = self.append_event(
                "HUMAN_GATE_PAUSED",
                brick_id=brick_id,
                state_from=current_state,
                state_to="",
                payload=pause_payload,
                idempotency_key=pause_idem,
            )
            res = dict(ev)
            res["gate_paused"] = True
            res["approval_required"] = True
            res["target_state"] = next_state
            res["gate_reason"] = gate_reasons[0]
            res["gate_reasons"] = gate_reasons
            if risk_details:
                res["risk_details"] = risk_details
            return res

        return self.append_event(
            "STATE_TRANSITION",
            brick_id=brick_id,
            state_from=current_state,
            state_to=next_state,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def projection_consistent(self):
        ok, chain_count, _ = self.verify_chain()
        if not ok:
            return False
        con = self._connect_db()
        try:
            count_row = con.execute("SELECT COUNT(*) FROM events").fetchone()
            db_count = int(count_row[0] or 0)
            if db_count != chain_count:
                return False
            if chain_count == 0:
                return True
            last_row = con.execute("SELECT seq, event_hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        finally:
            con.close()
        if last_row is None:
            return False
        last_seq, last_hash = self._last_chain_state()
        return (int(last_row[0]) == last_seq) and (last_row[1] == last_hash)

    def reconcile_projection(self):
        ok, bad_seq, reason = self.verify_chain()
        if not ok:
            raise RuntimeError(f"Cannot reconcile corrupted ledger chain at seq={bad_seq}: {reason}")
        if not self.projection_consistent():
            return self.rebuild_projection()
        return -1

    def rebuild_projection(self):
        with self._lock():
            ok, bad_seq, reason = self.verify_chain()
            if not ok:
                raise RuntimeError(f"Cannot rebuild projection from corrupted ledger chain at seq={bad_seq}: {reason}")
            tmp_db = f"{self.db_path}.tmp.{os.getpid()}"
            for suffix in ("", "-wal", "-shm"):
                p = tmp_db + suffix
                if os.path.exists(p):
                    win_safe_unlink(p)
            self._init_db(db_path=tmp_db, journal_mode="DELETE")
            count = 0
            if os.path.exists(self.events_path):
                with open(self.events_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        rec = json.loads(line)
                        raw_p = json.dumps(rec.get("payload", {}), sort_keys=True, ensure_ascii=False)
                        self._project_event(rec, raw_p, db_path=tmp_db, journal_mode="DELETE")
                        count += 1
            for suffix in ("-wal", "-shm"):
                sidecar = self.db_path + suffix
                if os.path.exists(sidecar):
                    try:
                        win_safe_unlink(sidecar)
                    except OSError:
                        pass
            win_safe_replace(tmp_db, self.db_path)

            state_md = os.path.join(self.b2b, "B2B_STATE.md")
            con = self._connect_db()
            try:
                rows = con.execute("SELECT brick_id, state, evidence_id FROM bricks ORDER BY brick_id").fetchall()
            finally:
                con.close()
            lines = [
                "# B2B_STATE.md (Projected from .b2b/events.jsonl — DO NOT EDIT MANUALLY)",
                f"- EVENTS_REPLAYED: {count}",
                "",
                "| BRICK_ID | STATE | EVIDENCE_ID |",
                "| :--- | :--- | :--- |",
            ]
            for bid, st, ev in rows:
                lines.append(f"| {bid} | {st} | {ev or '-'} |")
            tmp_state = f"{state_md}.tmp.{os.getpid()}"
            with open(tmp_state, "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(lines) + "\n")
            win_safe_replace(tmp_state, state_md)
            return count
