import hashlib
import importlib.util
import json
import os
import sqlite3
import time
import tempfile
import shutil
from pathlib import Path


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
    def __init__(self, project_root, auto_reconcile=True, lock_timeout_sec=30.0, stale_lock_sec=300.0, db_timeout_sec=30.0, *, read_only=False):
        self.root = os.path.abspath(project_root)
        self.b2b = os.path.join(self.root, ".b2b")
        self.events_path = os.path.join(self.b2b, "events.jsonl")
        self.db_path = os.path.join(self.b2b, "runtime.db")
        self.ledger_lock = os.path.join(self.b2b, ".ledger.lock")
        self.lock_timeout_sec = float(lock_timeout_sec)
        self.stale_lock_sec = float(stale_lock_sec)
        self.db_timeout_sec = float(db_timeout_sec)
        self.read_only = read_only
        if read_only:
            return
        for sub in ("events", "contexts", "checkpoints", "evidence"):
            os.makedirs(os.path.join(self.b2b, sub), exist_ok=True)
        for sub in ("release", "cache", "artifacts"):
            # Never create an empty release over a pending recovery.
            if sub == "release" and os.path.lexists(os.path.join(self.b2b, "rollback.previous")):
                continue
            os.makedirs(os.path.join(self.root, sub), exist_ok=True)
        with self._lock():
            self._init_db()
        if auto_reconcile:
            self.reconcile_projection()

    def _lock(self):
        if self.read_only:
            raise PermissionError("read-only ledger")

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

    def _check_log_length(self, verified_count):
        """A shorter log may be a lost or truncated source. Preserve the projection."""
        con = sqlite3.connect(self.db_path, timeout=self.db_timeout_sec)
        try:
            tail = con.execute("SELECT COALESCE(MAX(seq),0) FROM events").fetchone()[0]
            has_bricks = not verified_count and con.execute("SELECT 1 FROM bricks LIMIT 1").fetchone()
            if tail > verified_count or has_bricks:
                raise RuntimeError("LEDGER_BEHIND_PROJECTION: preserve both stores and restore the complete events.jsonl")
        finally:
            con.close()

    def append_event(self, event_type, brick_id="GLOBAL", state_from="", state_to="",
                     payload=None, idempotency_key=None, redact=True):
        return self._append_record(event_type, brick_id, state_from, state_to,
                                   payload, idempotency_key, redact)

    def _append_record(
        self,
        event_type,
        brick_id="GLOBAL",
        state_from="",
        state_to="",
        payload=None,
        idempotency_key=None,
        redact=True,
        *, management=None,
    ):
        with self._lock():
            return self._append_locked(event_type, brick_id, state_from, state_to, payload,
                                       idempotency_key, redact, management=management)

    def _append_locked(self, event_type, brick_id="GLOBAL", state_from="", state_to="",
                       payload=None, idempotency_key=None, redact=True, *, management=None):
        """Caller must hold the project ledger lock for the entire operation."""
        payload = payload or {}
        if redact and payload:
            payload, _red_count = redact_obj(payload)
        idem = (idempotency_key or "").strip() if idempotency_key is not None else ""
        existing = actual = None
        prev_hash = GENESIS_HASH

        def observe(event):
            nonlocal prev_hash, actual, existing
            prev_hash = event["event_hash"]
            if event["brick_id"] == brick_id and event["state_to"]:
                actual = event["state_to"]
            if idem and event.get("idempotency_key") == idem:
                existing = event

        ok, seq, reason = self._scan_chain(observe)
        if not ok:
            raise RuntimeError(f"Cannot append to inconsistent ledger at seq={seq}: {reason}")
        self._check_log_length(seq)
        if idem:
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
                # A previous append may have persisted the ledger but failed
                # before projection. Retry must converge both stores.
                if not self._projection_consistent_unlocked():
                    self._rebuild_projection_unlocked()
                res = dict(existing)
                res["deduplicated"] = True
                return res

        # Only a matching idempotent replay may return before this check.
        # The verified log stays authoritative even after a failed projection.
        if state_to or state_from or event_type == "STATE_TRANSITION":
            if management == "baseline":
                valid = brick_id == "T00_BASELINE" and state_to == "COMMITTED" and actual in (None, "COMMITTED")
            elif management == "recipe":
                valid = brick_id == "GLOBAL" and state_to == "ORIGIN_FROZEN"
            elif management == "replan":
                valid = actual == state_from and state_to == "READY"
            else:
                initial = state_from in ("READY", "PROJECT_CREATED")
                matches = initial if actual is None else state_from == actual
                if event_type == "HUMAN_GATE_PAUSED" and not state_to:
                    valid = matches and payload.get("blocked_target_state") in ALLOWED_TRANSITIONS.get(state_from, ())
                elif not state_from and state_to == "READY" and actual is None:
                    valid = True
                else:
                    valid = matches and state_to in ALLOWED_TRANSITIONS.get(state_from, ())
            if not valid:
                raise ValueError(f"State conflict for {brick_id}: stored={actual}, requested={state_from}->{state_to}")

        if management is None and state_to in ("COMMIT_ALLOWED", "COMMITTED"):
            from gate_state import validate_latest
            validate_latest(self.root, brick_id)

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
        with open(self.events_path, "a+b") as f:
            # A complete final JSON record may lack its trailing line break.
            if f.tell():
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    f.write(b"\n")
            f.write((line + "\n").encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        self._project_event(rec, raw_payload)
        return rec

    def _project_event(self, rec, raw_payload, db_path=None, journal_mode="WAL"):
        con = self._connect_db(db_path=db_path, journal_mode=journal_mode)
        try:
            cur = con.cursor()
            cur.execute("BEGIN IMMEDIATE")
            tail = cur.execute("SELECT seq, event_hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
            expected = (rec["seq"] - 1, rec["prev_hash"]) if rec["seq"] > 1 else None
            if tail != expected:
                # A prior writer exited after fsync but before SQLite commit.
                con.rollback()
                self._rebuild_projection_unlocked()
                return
            cur.execute(
                "INSERT INTO events (seq, ts, event_type, brick_id, state_from, state_to, prev_hash, event_hash, payload_json, idempotency_key) "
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
        return self._scan_chain()

    def _scan_chain(self, visit=None):
        """Visit each validated record once. Discard accumulated results on failure."""
        if not os.path.exists(self.events_path):
            return True, 0, "EMPTY"
        expected_seq = 1
        prev_hash = GENESIS_HASH
        with open(self.events_path, "rb") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeError):
                    return False, expected_seq, "JSON_CORRUPT"
                if not isinstance(rec, dict) or rec.get("seq") != expected_seq:
                    return False, expected_seq, "SEQ_MISMATCH"
                if rec.get("prev_hash") != prev_hash:
                    return False, expected_seq, "PREV_HASH_MISMATCH"
                if not all(k in rec for k in ("ts", "event_type", "brick_id", "state_from", "state_to")) or not isinstance(rec.get("payload", {}), dict):
                    return False, expected_seq, "MALFORMED_EVENT"
                canonical = json.dumps(_canonical_event_dict(rec), sort_keys=True, ensure_ascii=False)
                calc = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                if calc != rec.get("event_hash"):
                    return False, expected_seq, "HASH_MISMATCH"
                if visit is not None:
                    visit(rec)
                prev_hash = rec["event_hash"]
                expected_seq += 1
        return True, expected_seq - 1, "OK"

    def read_events(self):
        """Return all persisted ledger events in sequence order."""
        if not os.path.exists(self.events_path):
            return []
        events = []
        with open(self.events_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                events.append(json.loads(line))
        return events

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

    @staticmethod
    def _expected_projection(records):
        rows = []
        bricks = {}
        for rec in records:
            payload = rec.get("payload", {})
            rows.append((rec["seq"], rec["ts"], rec["event_type"], rec["brick_id"],
                         rec["state_from"], rec["state_to"], rec["prev_hash"],
                         rec["event_hash"], json.dumps(payload, sort_keys=True, ensure_ascii=False),
                         rec.get("idempotency_key", "")))
            if rec["state_to"]:
                bid = rec["brick_id"]
                evidence = payload.get("evidence_id")
                if evidence is None and bid in bricks:
                    evidence = bricks[bid][2]
                bricks[bid] = (bid, rec["state_to"], evidence, rec["ts"])
        return rows, [bricks[k] for k in sorted(bricks)]

    def _projection_consistent_unlocked(self, records=None):
        if records is None:
            records = []
            if not self._scan_chain(records.append)[0]:
                return False
        expected_events, expected_bricks = self._expected_projection(records)
        con = self._connect_db()
        try:
            con.execute("BEGIN")
            rows = con.execute("SELECT seq, ts, event_type, brick_id, state_from, state_to, prev_hash, event_hash, payload_json, COALESCE(idempotency_key, '') FROM events ORDER BY seq").fetchall()
            bricks = con.execute("SELECT brick_id, state, evidence_id, updated_ts FROM bricks ORDER BY brick_id").fetchall()
            return rows == expected_events and bricks == expected_bricks
        finally:
            con.close()

    def inspect_projection(self, expected_head=None):
        """Compare a private DB + WAL copy. Never open the source DB via SQLite."""
        sources = [Path(x) for x in (self.events_path, self.db_path, self.db_path + "-wal",
                                      self.db_path + "-journal", self.ledger_lock)]
        def stamp():
            def identity(p):
                try:
                    st = p.stat()
                    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                except FileNotFoundError:
                    return None
            return tuple(identity(p) for p in sources)
        try:
            before = stamp()
            if not before[1] or before[3] or before[4]:
                return False, {}
            with tempfile.TemporaryDirectory(prefix="b2b-audit-") as tmp:
                for src in sources[:3]:
                    if src.exists():
                        shutil.copyfile(src, Path(tmp) / src.name)
                if stamp() != before:
                    return False, {}
                copy = LedgerRuntime(tmp, read_only=True)
                copy.events_path = str(Path(tmp) / "events.jsonl")
                copy.db_path = str(Path(tmp) / "runtime.db")
                parity = copy._projection_consistent_unlocked()
                con = sqlite3.connect(copy.db_path)
                try:
                    states = dict(con.execute("SELECT brick_id, state FROM bricks"))
                    if expected_head is not None:
                        tail = con.execute("SELECT seq, event_hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
                        parity = parity and (tail or (0, GENESIS_HASH)) == expected_head
                finally:
                    con.close()
                return (parity, states) if stamp() == before else (False, {})
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
            return False, {}

    def projection_consistent(self):
        if self.read_only:
            return self.inspect_projection()[0]
        with self._lock():
            return self._projection_consistent_unlocked()

    def reconcile_projection(self):
        with self._lock():
            records = []
            ok, bad_seq, reason = self._scan_chain(records.append)
            if not ok:
                raise RuntimeError(f"Cannot reconcile corrupted ledger chain at seq={bad_seq}: {reason}")
            if not self._projection_consistent_unlocked(records):
                return self._rebuild_projection_unlocked(records)
            return -1

    def rebuild_projection(self):
        with self._lock():
            return self._rebuild_projection_unlocked()

    def _rebuild_projection_unlocked(self, records=None):
        if records is None:
            records = []
            ok, bad_seq, reason = self._scan_chain(records.append)
            if not ok:
                raise RuntimeError(f"Cannot rebuild projection from corrupted ledger chain at seq={bad_seq}: {reason}")
        self._check_log_length(len(records))
        expected_events, expected_bricks = self._expected_projection(records)
        # SQLite owns its WAL sidecars. Rebuild inside one database transaction;
        # existing readers retain their old consistent snapshot until commit.
        con = self._connect_db()
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute("DELETE FROM events")
            con.execute("DELETE FROM bricks")
            con.executemany("INSERT INTO events (seq, ts, event_type, brick_id, state_from, state_to, prev_hash, event_hash, payload_json, idempotency_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", expected_events)
            con.executemany("INSERT INTO bricks (brick_id, state, evidence_id, updated_ts) VALUES (?, ?, ?, ?)", expected_bricks)
            con.commit()
        finally:
            con.close()
        count = len(expected_events)
        state_md = os.path.join(self.b2b, "B2B_STATE.md")
        lines = [
            "# B2B_STATE.md (Projected from .b2b/events.jsonl — DO NOT EDIT MANUALLY)",
            f"- EVENTS_REPLAYED: {count}", "",
            "| BRICK_ID | STATE | EVIDENCE_ID |",
            "| :--- | :--- | :--- |",
        ]
        for bid, st, ev, _ in expected_bricks:
            lines.append(f"| {bid} | {st} | {ev or '-'} |")
        tmp_state = f"{state_md}.tmp.{os.getpid()}"
        with open(tmp_state, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        win_safe_replace(tmp_state, state_md)
        return count
