"""Physical Memory-Task Separation Architecture (brick-by-brick v5.2.2).

Memory Integrity & Trust Boundary Closure Guarantees:
  1. Full-Field Fact Integrity Digest (`compute_fact_integrity_sha256`):
     Covers ALL semantic and retrieval-affecting fields (`fact_id`, `namespace`,
     `subject`, `predicate`, `value`, `tier`, `keywords`, `tags`, `links`,
     `priority`, `status`, `valid_to`, `needs_review`, `inclusion_group`,
     `source_turn`). Tampering `keywords` or any retrieval metadata fails closed.
  2. HMAC-Signed Audit Chain + External Key Boundary (`B2B_AUTHORITY_KEY_HEX` / `authority_key_path`):
     Every `promotion_audit.jsonl` entry carries BOTH a 256-bit SHA-256 chain hash
     AND a 256-bit HMAC-SHA256 `audit_hmac_sha256` keyed by the authority secret.
     Modifying BOTH `facts.jsonl` and `promotion_audit.jsonl` without the authority
     key fails closed and logs a security event to `security_events.jsonl`.
  3. Structured Claim-to-Evidence Verification + Anti-Fiction/Negation Guard:
     Bare word co-occurrence is rejected. Evidence must either pass a trusted
     server-side `verifier_fn` or contain a structured assertion binding
     `subject`, `predicate`, and `value` with zero fiction/negation markers.
  4. Server-Side Fail-Closed ACL & Workspace-Bound Task Capability Tokens:
     Unregistered tasks default to zero permissions. Capability tokens bind
     `(task_id, workspace_id, token_version)` via canonical JSON HMAC-SHA256.
  5. Atomic Locked Reads & Crash-Proof 2-Phase Commit WAL (`promotion_wal.jsonl`):
     `retrieve_namespace()` holds `FileLock` across WAL recovery, integrity check,
     and retrieval. Receipt paths use collision-free canonical JSON hashing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any, Callable

from ledger_runtime import FileLock, LedgerRuntime, win_safe_replace, win_safe_unlink
from memory_engine import StdlibMemoryBackend, VALID_TIERS
from redaction import redact_text
from verify_gate import verify_brick

MEMORY_SEPARATION_SCHEMA = "5.2.2"
GENESIS_AUDIT_HASH = "0" * 64
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERIFIED_LEDGER_EVENT_TYPES = frozenset({"MEMORY_CANDIDATE_VERIFIED", "VERIFY_PASSED"})

# Explicit fiction, negation, or non-evidentiary disclaimer markers that invalidate plain-text evidence
_ANTI_EVIDENCE_PATTERNS = (
    re.compile(r"\bfictional\b", re.IGNORECASE),
    re.compile(r"\bno\s+observational\s+support\b", re.IGNORECASE),
    re.compile(r"\bjust\s+words\b", re.IGNORECASE),
    re.compile(r"\bnot\s+verified\b", re.IGNORECASE),
    re.compile(r"\bunverified\b", re.IGNORECASE),
    re.compile(r"\bfalse\s+claim\b", re.IGNORECASE),
    re.compile(r"\bhypothetical\s+only\b", re.IGNORECASE),
    re.compile(r"\bfake\s+evidence\b", re.IGNORECASE),
    re.compile(r"\bdummy\s+evidence\b", re.IGNORECASE),
)


def _validate_identifier(value: str, label: str) -> str:
    v = (value or "").strip()
    if not v or ".." in v or "\\" in v or not _SAFE_ID_RE.match(v):
        raise ValueError(f"Invalid {label}: {value!r}")
    return v


def encode_namespace_dirname(namespace: str) -> str:
    ns = _validate_identifier(namespace, "namespace")
    return "ns_" + ns.encode("utf-8").hex()


def decode_namespace_dirname(dirname: str) -> str | None:
    if not dirname.startswith("ns_"):
        return None
    hex_part = dirname[3:]
    if not hex_part or len(hex_part) % 2 != 0:
        return None
    try:
        return bytes.fromhex(hex_part).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def encode_task_dirname(task_id: str) -> str:
    tid = _validate_identifier(task_id, "task_id")
    return "task_" + tid.encode("utf-8").hex()


def decode_task_dirname(dirname: str) -> str | None:
    if not dirname.startswith("task_"):
        return None
    hex_part = dirname[5:]
    if not hex_part or len(hex_part) % 2 != 0:
        return None
    try:
        return bytes.fromhex(hex_part).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def compute_candidate_content_sha256(
    *,
    target_namespace: str,
    subject: str,
    predicate: str,
    value: str,
    tier: str,
) -> str:
    canonical = json.dumps(
        {
            "target_namespace": target_namespace,
            "subject": subject,
            "predicate": predicate,
            "value": value,
            "tier": tier,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_fact_integrity_sha256(namespace: str, fact_record: dict[str, Any]) -> str:
    """Canonical 256-bit SHA-256 over ALL semantic & retrieval-affecting fields of a persisted fact."""
    canonical = json.dumps(
        {
            "namespace": namespace,
            "fact_id": str(fact_record.get("fact_id", "")),
            "subject": str(fact_record.get("subject", "")),
            "predicate": str(fact_record.get("predicate", "")),
            "value": str(fact_record.get("value", "")),
            "tier": str(fact_record.get("tier", "")),
            "keywords": list(fact_record.get("keywords") or []),
            "tags": list(fact_record.get("tags") or []),
            "links": list(fact_record.get("links") or []),
            "priority": fact_record.get("priority", 0),
            "status": str(fact_record.get("status", "")),
            "valid_to": fact_record.get("valid_to"),
            "needs_review": bool(fact_record.get("needs_review", False)),
            "inclusion_group": fact_record.get("inclusion_group"),
            "source_turn": int(fact_record.get("source_turn", 0) or 0),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_promotion_receipt_hmac(
    authority_key: bytes,
    *,
    task_id: str,
    candidate_id: str,
    event_seq: int,
    ledger_hash: str,
    content_sha256: str,
    evidence_sha256: str,
    verifier_id: str,
    verdict: str = "VERIFIED",
) -> str:
    material = json.dumps(
        [
            "b2b_promotion_receipt",
            task_id,
            candidate_id,
            int(event_seq),
            ledger_hash,
            content_sha256,
            evidence_sha256,
            verifier_id,
            verdict,
        ],
        ensure_ascii=False,
    ).encode("utf-8")
    return hmac.new(authority_key, material, hashlib.sha256).hexdigest()


def compute_task_capability_token(
    authority_key: bytes,
    task_id: str,
    token_version: int = 1,
    workspace_scope: str = "",
) -> str:
    """Server-side 256-bit HMAC-SHA256 capability token binding task_id + workspace scope."""
    tid = _validate_identifier(task_id, "task_id")
    eff_scope = workspace_scope or encode_task_dirname(tid)
    material = json.dumps(
        ["b2b_task_token", int(token_version), tid, eff_scope],
        ensure_ascii=False,
    ).encode("utf-8")
    return hmac.new(authority_key, material, hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class TaskMemoryPolicy:
    """Least-privilege Fail-Closed ACL & retrieval budget for a single task."""

    task_id: str
    read_namespaces: tuple[str, ...] = ()
    write_namespaces: tuple[str, ...] = ()
    can_promote: bool = False
    max_retrieve_items: int = 8
    max_retrieve_chars: int = 2400
    token_version: int = 1

    def __post_init__(self) -> None:
        _validate_identifier(self.task_id, "task_id")
        for ns in self.read_namespaces:
            _validate_identifier(ns, "read_namespace")
        for ns in self.write_namespaces:
            _validate_identifier(ns, "write_namespace")

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "read_namespaces": list(self.read_namespaces),
            "write_namespaces": list(self.write_namespaces),
            "can_promote": bool(self.can_promote),
            "max_retrieve_items": int(self.max_retrieve_items),
            "max_retrieve_chars": int(self.max_retrieve_chars),
            "token_version": int(self.token_version),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskMemoryPolicy":
        return cls(
            task_id=str(data["task_id"]),
            read_namespaces=tuple(data.get("read_namespaces") or ()),
            write_namespaces=tuple(data.get("write_namespaces") or ()),
            can_promote=bool(data.get("can_promote", False)),
            max_retrieve_items=int(data.get("max_retrieve_items", 8)),
            max_retrieve_chars=int(data.get("max_retrieve_chars", 2400)),
            token_version=int(data.get("token_version", 1)),
        )


def _fsync_write_text(path: str, text: str) -> None:
    tmp = f"{path}.tmp.{os.getpid()}.{secrets.token_hex(4)}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    win_safe_replace(tmp, path)


def _fsync_append_jsonl(path: str, record: dict[str, Any]) -> None:
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _evidence_substantiates_claim(
    task_dir: str,
    evidence_files: list[str],
    *,
    subject: str,
    predicate: str,
    value: str,
) -> tuple[bool, str]:
    """Structured assertion & anti-fiction verification (rejects bare keyword co-occurrence)."""
    combined_parts: list[str] = []
    for rel in evidence_files:
        full = os.path.abspath(os.path.join(task_dir, rel))
        if not full.startswith(os.path.abspath(task_dir) + os.sep) and full != os.path.abspath(task_dir):
            return False, f"evidence path outside task workspace: {rel}"
        if os.path.commonpath([os.path.realpath(task_dir), os.path.realpath(full)]) != os.path.realpath(task_dir):
            return False, "evidence outside task workspace"
        if not os.path.isfile(full):
            return False, f"evidence file missing: {rel}"
        try:
            with open(full, "r", encoding="utf-8") as fh:
                text = fh.read(256 * 1024 + 1)
                if len(text) > 256 * 1024:
                    return False, "evidence exceeds size limit"
                combined_parts.append(text)
        except (OSError, UnicodeError) as exc:
            return False, f"evidence file unreadable: {exc}"

    raw_corpus = "\n".join(combined_parts)
    # 1. Anti-fiction / anti-negation guard
    for pat in _ANTI_EVIDENCE_PATTERNS:
        if pat.search(raw_corpus):
            return False, f"evidence rejected by anti-fiction/negation guard ({pat.pattern})"

    subj = (subject or "").strip()
    pred = (predicate or "").strip()
    val = (value or "").strip()
    if not subj or not pred or not val:
        return False, "candidate subject, predicate, and value must be non-empty"

    # Whole documents only. Text is a local assertion, never an independent observation.
    target = (subj, pred, val)
    matched = False
    for part in combined_parts:
        lines = [part.strip()] if part.strip().startswith("{") else part.splitlines()
        for line in lines:
            if not line.strip():
                continue
            if line.lstrip().startswith("{"):
                try:
                    records = [json.loads(line)]
                except ValueError:
                    try:
                        records = [json.loads(row) for row in line.splitlines() if row.strip()]
                    except ValueError:
                        return False, "invalid structured evidence"
                for record in records:
                    if not isinstance(record, dict) or set(record) != {"subject", "predicate", "value"}:
                        return False, "expected only subject, predicate and value"
                    if any(type(v) not in (str, int, float, bool) for v in record.values()):
                        return False, "evidence fields must be scalar"
                    assertion = tuple(str(record[k]).strip() for k in ("subject", "predicate", "value"))
                    if assertion[:2] == target[:2] and assertion != target:
                        return False, "conflicting evidence"
                    matched |= assertion == target
            elif re.fullmatch(rf"{re.escape(subj)}[.]{re.escape(pred)}\s*=\s*{re.escape(val)}", line.strip()):
                matched = True
            else:
                return False, "unstructured or ambiguous evidence"
    return matched, "structured local assertion" if matched else "claim not present"


def check_authority_config(memory_root, key_path=None):
    """Validate operator configuration before touching storage. Do not rotate keys."""
    raw = os.environ.get("B2B_AUTHORITY_KEY_HEX")
    if raw is not None:
        if not re.fullmatch(r"[0-9a-fA-F]{64}", raw.strip()):
            raise ValueError("Invalid external authority key")
        return
    if os.environ.get("B2B_MCP_STRICT_ROOTS") != "1":
        return
    path = key_path or os.environ.get("B2B_AUTHORITY_KEY_PATH")
    if not path or not os.path.isabs(path) or not os.path.isfile(path):
        raise ValueError("Strict mode requires a provisioned external authority key")
    for root in (memory_root, os.environ.get("B2B_TASKS_ROOT"), os.environ.get("B2B_PROJECT_ROOT")):
        if not root:
            continue
        base, key = [os.path.normcase(os.path.realpath(x)) for x in (root, path)]
        if os.path.splitdrive(base)[0] == os.path.splitdrive(key)[0] and os.path.commonpath((base, key)) == base:
            raise ValueError("Strict mode requires a key outside data roots")
    with open(path, encoding="utf-8") as fh:
        if not re.fullmatch(r"[0-9a-fA-F]{64}", fh.read(128).strip()):
            raise ValueError("Invalid external authority key")


def requires_independent_evidence(namespace):
    configured = {n.strip() for n in os.getenv("B2B_TRUSTED_NAMESPACES", "").split(",")}
    return namespace in configured or "*" in configured or os.getenv("B2B_MCP_STRICT_ROOTS") == "1"


class GlobalMemoryStore:
    """Shared long-term memory store with full-field integrity, HMAC audit chain & atomic locked reads."""

    def __init__(self, memory_root: str, *, authority_key_path: str | None = None, read_only: bool = False):
        authority_key_path = authority_key_path or os.environ.get("B2B_AUTHORITY_KEY_PATH")
        check_authority_config(memory_root, authority_key_path)
        self.memory_root = os.path.abspath(memory_root)
        self.read_only = bool(read_only) or (os.path.isdir(self.memory_root) and not os.access(self.memory_root, os.W_OK))
        self.namespaces_dir = os.path.join(self.memory_root, "namespaces")
        self.receipts_dir = os.path.join(self.memory_root, "receipts")
        self.wal_backups_dir = os.path.join(self.memory_root, "wal_backups")
        self.audit_path = os.path.join(self.memory_root, "promotion_audit.jsonl")
        self.wal_path = os.path.join(self.memory_root, "promotion_wal.jsonl")
        self.security_events_path = os.path.join(self.memory_root, "security_events.jsonl")
        self.acl_path = os.path.join(self.memory_root, "acl_policies.json")
        self.authority_key_path = os.path.abspath(authority_key_path) if authority_key_path else os.path.join(self.memory_root, ".authority_key")
        self.lock_path = os.path.join(self.memory_root, ".global_memory.lock")

        if not self.read_only:
            for d in (self.memory_root, self.namespaces_dir, self.receipts_dir, self.wal_backups_dir):
                os.makedirs(d, exist_ok=True)
        self._authority_key = self._ensure_authority_key()
        if not self.read_only:
            self.recover_pending_promotions()

    def _lock(self) -> FileLock:
        return FileLock(
            self.lock_path,
            owner_id=f"global_memory:{os.getpid()}",
            timeout_sec=10.0,
            stale_sec=30.0,
        )

    def _ensure_authority_key(self) -> bytes:
        env_key = (os.environ.get("B2B_AUTHORITY_KEY_HEX") or "").strip()
        if len(env_key) == 64:
            try:
                return bytes.fromhex(env_key)
            except ValueError:
                pass
        if self.read_only:
            if not os.path.exists(self.authority_key_path):
                raise ValueError("Authority key missing. Restore the original key before opening this store.")
            with open(self.authority_key_path, "r", encoding="utf-8") as fh:
                raw = fh.read().strip()
            if not re.fullmatch(r"[0-9a-fA-F]{64}", raw):
                raise ValueError("Invalid stored authority key")
            return bytes.fromhex(raw)
        with self._lock():
            if os.path.exists(self.authority_key_path):
                with open(self.authority_key_path, "r", encoding="utf-8") as fh:
                    raw = fh.read().strip()
                if not re.fullmatch(r"[0-9a-fA-F]{64}", raw):
                    raise ValueError("Invalid stored authority key")
                return bytes.fromhex(raw)
            if self.read_only or os.getenv("B2B_MCP_STRICT_ROOTS") == "1" or any(
                    os.path.isfile(p) for p in (self.audit_path, self.acl_path, self.wal_path)):
                raise ValueError("Authority key missing. Restore the original key before opening this store.")
            os.makedirs(os.path.dirname(self.authority_key_path), exist_ok=True)
            key_hex = secrets.token_hex(32)
            _fsync_write_text(self.authority_key_path, key_hex + "\n")
            try:
                os.chmod(self.authority_key_path, 0o600)
            except OSError:
                pass
            return bytes.fromhex(key_hex)

    def _get_authority_key(self) -> bytes:
        return self._authority_key

    def _log_security_event(self, event_type: str, details: dict[str, Any]) -> None:
        try:
            _fsync_append_jsonl(self.security_events_path, {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "event_type": event_type,
                "details": details,
            })
        except OSError:
            pass

    def issue_task_token(self, task_id: str, token_version: int | None = None) -> str:
        tid = _validate_identifier(task_id, "task_id")
        if token_version is None:
            pol = self.get_acl_policy(tid)
            token_version = pol.token_version if pol is not None else 1
        return compute_task_capability_token(self._get_authority_key(), tid, token_version=token_version)

    def verify_task_token(self, task_id: str, task_token: str | None) -> bool:
        if not task_token or not _SHA256_RE.match(str(task_token)):
            return False
        tid = _validate_identifier(task_id, "task_id")
        pol = self.get_acl_policy(tid)
        ver = pol.token_version if pol is not None else 1
        expected = compute_task_capability_token(self._get_authority_key(), tid, token_version=ver)
        return hmac.compare_digest(str(task_token), expected)

    def save_acl_policy(self, policy: TaskMemoryPolicy) -> dict[str, Any]:
        with self._lock():
            policies = self._read_acl_unlocked()
            policies[policy.task_id] = policy.to_dict()
            _fsync_write_text(
                self.acl_path,
                json.dumps({"schema_version": MEMORY_SEPARATION_SCHEMA, "policies": policies}, indent=2, ensure_ascii=False) + "\n",
            )
            out = dict(policies[policy.task_id])
            out["task_token"] = compute_task_capability_token(
                self._get_authority_key(), policy.task_id, token_version=policy.token_version
            )
            return out

    def _read_acl_unlocked(self) -> dict[str, dict[str, Any]]:
        if not os.path.exists(self.acl_path):
            return {}
        with open(self.acl_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return dict(data.get("policies") or {})

    def load_acl_policies(self) -> dict[str, TaskMemoryPolicy]:
        raw = self._read_acl_unlocked()
        return {tid: TaskMemoryPolicy.from_dict(cfg) for tid, cfg in raw.items()}

    def get_acl_policy(self, task_id: str) -> TaskMemoryPolicy | None:
        tid = _validate_identifier(task_id, "task_id")
        raw = self._read_acl_unlocked().get(tid)
        return TaskMemoryPolicy.from_dict(raw) if raw else None

    def namespace_dir(self, namespace: str, *, create: bool = True) -> str:
        ns_dir = os.path.join(self.namespaces_dir, encode_namespace_dirname(namespace))
        if create and not self.read_only:
            os.makedirs(ns_dir, exist_ok=True)
        return ns_dir

    def _backend(self, namespace: str, *, create: bool = True) -> StdlibMemoryBackend:
        return StdlibMemoryBackend(self.namespace_dir(namespace, create=create))

    def list_namespaces(self) -> list[str]:
        if not os.path.exists(self.namespaces_dir):
            return []
        result: list[str] = []
        for entry in sorted(os.listdir(self.namespaces_dir)):
            full = os.path.join(self.namespaces_dir, entry)
            if os.path.isdir(full):
                decoded = decode_namespace_dirname(entry)
                if decoded is not None:
                    result.append(decoded)
        return result

    def _facts_path_for_namespace(self, namespace: str) -> str:
        return os.path.join(self.namespace_dir(namespace), ".b2b", "facts.jsonl")

    def _read_audit_records_unlocked(self) -> list[dict[str, Any]]:
        if not os.path.exists(self.audit_path):
            return []
        records: list[dict[str, Any]] = []
        with open(self.audit_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
        return records

    def _last_audit_hash(self) -> str:
        if not os.path.exists(self.audit_path):
            return GENESIS_AUDIT_HASH
        last_hash = GENESIS_AUDIT_HASH
        with open(self.audit_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rec = json.loads(line)
                    last_hash = rec.get("entry_hash", GENESIS_AUDIT_HASH)
        return last_hash

    def _compute_audit_hmac(self, body_with_hash: dict[str, Any]) -> str:
        canonical = json.dumps(body_with_hash, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hmac.new(self._get_authority_key(), canonical, hashlib.sha256).hexdigest()

    def _append_audit(self, entry: dict[str, Any]) -> dict[str, Any]:
        prev = self._last_audit_hash()
        body = dict(entry)
        body["prev_hash"] = prev
        canonical = json.dumps(body, sort_keys=True, ensure_ascii=False)
        body["entry_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        body["audit_hmac_sha256"] = self._compute_audit_hmac(body)
        _fsync_append_jsonl(self.audit_path, body)
        return body

    def verify_audit_chain(self) -> tuple[bool, int, str]:
        """Verify BOTH 256-bit SHA-256 chain AND keyed HMAC-SHA256 signatures on `promotion_audit.jsonl`."""
        if not os.path.exists(self.audit_path):
            return True, 0, "empty_audit_chain"
        prev = GENESIS_AUDIT_HASH
        count = 0
        with open(self.audit_path, "r", encoding="utf-8") as fh:
            for idx, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as exc:
                    msg = f"corrupt json at line {idx}: {exc}"
                    self._log_security_event("AUDIT_CHAIN_TAMPER", {"line": idx, "reason": msg})
                    return False, count, msg
                if rec.get("prev_hash") != prev:
                    msg = f"prev_hash mismatch at line {idx}"
                    self._log_security_event("AUDIT_CHAIN_TAMPER", {"line": idx, "reason": msg})
                    return False, count, msg
                claimed_hash = str(rec.get("entry_hash", ""))
                if not _SHA256_RE.match(claimed_hash):
                    msg = f"invalid entry_hash format at line {idx}"
                    self._log_security_event("AUDIT_CHAIN_TAMPER", {"line": idx, "reason": msg})
                    return False, count, msg
                body_no_sig = {k: v for k, v in rec.items() if k not in ("entry_hash", "audit_hmac_sha256")}
                expected_hash = hashlib.sha256(
                    json.dumps(body_no_sig, sort_keys=True, ensure_ascii=False).encode("utf-8")
                ).hexdigest()
                if claimed_hash != expected_hash:
                    msg = f"entry_hash mismatch at line {idx}"
                    self._log_security_event("AUDIT_CHAIN_TAMPER", {"line": idx, "reason": msg})
                    return False, count, msg

                claimed_hmac = str(rec.get("audit_hmac_sha256", ""))
                body_with_hash = {k: v for k, v in rec.items() if k != "audit_hmac_sha256"}
                expected_hmac = self._compute_audit_hmac(body_with_hash)
                if not _SHA256_RE.match(claimed_hmac) or not hmac.compare_digest(claimed_hmac, expected_hmac):
                    msg = f"audit_hmac_sha256 mismatch at line {idx}"
                    self._log_security_event("AUDIT_HMAC_FORGERY", {"line": idx, "reason": msg})
                    return False, count, msg

                prev = claimed_hash
                count += 1
        return True, count, "ok"

    def verify_namespace_integrity(self, namespace: str) -> tuple[bool, str]:
        """Verify ALL semantic & retrieval-affecting fields of `facts.jsonl` against HMAC-signed `promotion_audit.jsonl`."""
        ns = _validate_identifier(namespace, "namespace")
        ok, _, msg = self.verify_audit_chain()
        if not ok:
            return False, f"CORRUPTED_AUDIT_CHAIN:{msg}"

        # Each promotion signs the new fact and any lawful temporal updates to prior
        # facts in the same namespace. Replay the latest expected digest without
        # changing historical audit entries or relaxing the original integrity gate.
        expected_digests: dict[str, str] = {}
        for rec in self._read_audit_records_unlocked():
            if rec.get("status") != "PROMOTED" or rec.get("namespace") != ns:
                continue
            fid = str(rec.get("fact_id", ""))
            digest = str(rec.get("fact_integrity_sha256", ""))
            if not fid or fid in expected_digests or not _SHA256_RE.fullmatch(digest):
                return False, "INVALID_AUDITED_FACT_RECORD"
            for update in rec.get("fact_updates", []):
                old_id = str(update.get("fact_id", ""))
                new_digest = str(update.get("after_sha256", ""))
                if (old_id not in expected_digests
                        or expected_digests[old_id] != update.get("before_sha256")
                        or not _SHA256_RE.fullmatch(new_digest)):
                    return False, "INVALID_AUDITED_FACT_UPDATE"
                expected_digests[old_id] = new_digest
            expected_digests[fid] = digest

        facts_path = self._facts_path_for_namespace(ns)
        if not os.path.exists(facts_path):
            if expected_digests:
                self._log_security_event("MISSING_FACTS_PROJECTION", {"namespace": ns})
                return False, "MISSING_FACTS_PROJECTION_FOR_AUDITED_RECORDS"
            return True, "ok"

        seen_ids: set[str] = set()
        with open(facts_path, "r", encoding="utf-8") as fh:
            for idx, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    fact = json.loads(line)
                except json.JSONDecodeError as exc:
                    self._log_security_event("CORRUPT_FACT_JSON", {"namespace": ns, "line": idx})
                    return False, f"CORRUPT_FACT_JSON_LINE_{idx}:{exc}"
                fid = str(fact.get("fact_id", ""))
                if fid in seen_ids:
                    return False, f"DUPLICATE_FACT_ID:{fid}"
                expected_full_sha = expected_digests.get(fid)
                if expected_full_sha is None:
                    self._log_security_event("UNAUDITED_FACT_DETECTED", {"namespace": ns, "fact_id": fid})
                    return False, f"UNAUDITED_FACT_DETECTED:{fid}"

                actual_full_sha = compute_fact_integrity_sha256(ns, fact)
                if not _SHA256_RE.match(expected_full_sha) or actual_full_sha != expected_full_sha:
                    self._log_security_event("TAMPERED_MEMORY_FACT_DETECTED", {"namespace": ns, "fact_id": fid})
                    return False, f"TAMPERED_MEMORY_FACT_DETECTED:{fid}"
                seen_ids.add(fid)

        for fid in expected_digests:
            if fid not in seen_ids:
                self._log_security_event("MISSING_AUDITED_FACT", {"namespace": ns, "fact_id": fid})
                return False, f"MISSING_AUDITED_FACT_IN_PROJECTION:{fid}"
        return True, "ok"

    def _is_already_promoted(self, source_task_id: str, candidate_id: str) -> bool:
        for rec in self._read_audit_records_unlocked():
            if (
                rec.get("source_task_id") == source_task_id
                and rec.get("candidate_id") == candidate_id
                and rec.get("status") == "PROMOTED"
            ):
                return True
        return False

    def _restore_facts_snapshot(self, facts_path: str, backup_path: str, had_file: bool) -> None:
        if had_file:
            if not os.path.isfile(backup_path):
                raise ValueError("MISSING_PROMOTION_BACKUP")
            with open(backup_path, "rb") as src:
                raw = src.read()
            tmp = f"{facts_path}.rollback.{os.getpid()}.{secrets.token_hex(4)}"
            os.makedirs(os.path.dirname(facts_path), exist_ok=True)
            with open(tmp, "wb") as dst:
                dst.write(raw)
                dst.flush()
                os.fsync(dst.fileno())
            win_safe_replace(tmp, facts_path)
        elif (not had_file) and os.path.exists(facts_path):
            win_safe_unlink(facts_path)

    @staticmethod
    def _discard_backup(backup_path: str) -> None:
        if backup_path and os.path.isfile(backup_path):
            try:
                win_safe_unlink(backup_path)
            except OSError:
                pass

    def recover_pending_promotions(self) -> dict[str, Any]:
        with self._lock():
            return self._recover_pending_unlocked()

    def _inspect_pending_unlocked(self) -> dict[str, Any]:
        """Read-only inspection of promotion_wal.jsonl without acquiring write locks or mutating files."""
        if not os.path.exists(self.wal_path):
            return {"recovered": 0, "rolled_back": [], "finalized": [], "pending": [], "read_only": True}
        audit_ok, _, reason = self.verify_audit_chain()
        if not audit_ok:
            return {
                "recovered": 0, "rolled_back": [], "finalized": [], "pending": [],
                "blocked": True, "reason": f"CORRUPTED_AUDIT_CHAIN:{reason}", "read_only": True,
            }
        tx_states: dict[str, set[str]] = {}
        try:
            with open(self.wal_path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    tx_id = rec.get("tx_id")
                    if tx_id:
                        tx_states.setdefault(str(tx_id), set()).add(str(rec.get("stage") or ""))
        except (OSError, ValueError) as exc:
            return {
                "recovered": 0, "rolled_back": [], "finalized": [], "pending": [],
                "blocked": True, "reason": f"CORRUPTED_WAL:{exc}", "read_only": True,
            }
        pending = [
            tx_id for tx_id, stages in tx_states.items()
            if "PROMOTION_FINALIZED" not in stages and "PROMOTION_ROLLED_BACK" not in stages
        ]
        res: dict[str, Any] = {
            "recovered": 0, "rolled_back": [], "finalized": [],
            "pending": pending, "read_only": True,
        }
        if pending:
            res["blocked"] = True
            res["reason"] = "PENDING_WAL_REQUIRES_WRITABLE_RECOVERY"
        return res

    def _audit_status_body(self, recovery: dict[str, Any], *, read_only: bool) -> dict[str, Any]:
        chain_ok, count, reason = self.verify_audit_chain()
        namespaces = set(self.list_namespaces())
        if chain_ok:
            namespaces.update(
                rec["namespace"] for rec in self._read_audit_records_unlocked()
                if rec.get("status") == "PROMOTED" and rec.get("namespace")
            )
        checks = {}
        if chain_ok and not recovery.get("blocked"):
            for ns in sorted(namespaces):
                ok, message = self.verify_namespace_integrity(ns)
                checks[ns] = {"ok": ok, "status": message}
        healthy = chain_ok and not recovery.get("blocked") and all(
            result["ok"] for result in checks.values()
        )
        if recovery.get("blocked"):
            reason = recovery["reason"]
        elif chain_ok and not healthy:
            reason = "MEMORY_PROJECTION_INTEGRITY_FAILED"
        return {
            "ok": healthy, "chain_ok": chain_ok, "records_verified": count,
            "status": reason, "namespaces": sorted(namespaces),
            "namespace_checks": checks, "wal_recovery": recovery,
            "read_only": read_only,
        }

    def audit_status(self, *, apply_recovery: bool = False) -> dict[str, Any]:
        """Check the audit chain, recovery state and every namespace projection (read-only by default)."""
        if self.read_only or not apply_recovery:
            recovery = self._inspect_pending_unlocked()
            return self._audit_status_body(recovery, read_only=True)
        with self._lock():
            recovery = self._recover_pending_unlocked()
            return self._audit_status_body(recovery, read_only=False)

    def _recover_pending_unlocked(self) -> dict[str, Any]:
        if not os.path.exists(self.wal_path):
            return {"recovered": 0, "rolled_back": [], "finalized": []}

        audit_ok, _, reason = self.verify_audit_chain()
        if not audit_ok:
            return {"recovered": 0, "rolled_back": [], "finalized": [],
                    "blocked": True, "reason": f"CORRUPTED_AUDIT_CHAIN:{reason}"}
        audit_by_tx: dict[str, dict[str, Any]] = {}
        for rec in self._read_audit_records_unlocked():
            tx = rec.get("tx_id")
            if tx and rec.get("status") == "PROMOTED":
                audit_by_tx[str(tx)] = rec

        tx_states: dict[str, dict[str, Any]] = {}
        with open(self.wal_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                tx_id = rec.get("tx_id")
                if not tx_id:
                    continue
                entry = tx_states.setdefault(tx_id, {"stages": set(), "meta": {}})
                entry["stages"].add(rec.get("stage"))
                if rec.get("stage") == "PROMOTION_PREPARED":
                    entry["meta"] = rec

        rolled_back: list[str] = []
        finalized: list[str] = []
        for tx_id, info in tx_states.items():
            stages = info["stages"]
            if "PROMOTION_FINALIZED" in stages or "PROMOTION_ROLLED_BACK" in stages:
                continue
            meta = info["meta"]
            ns = meta.get("namespace")
            backup_path = meta.get("backup_path", "")
            had_file = bool(meta.get("had_file", False))

            audit_rec = audit_by_tx.get(tx_id)
            if audit_rec is not None or "AUDIT_COMMITTED" in stages:
                # A commit marker alone is not sufficient. A missing committed
                # post-image cannot be reconstructed with a new fact ID: preserve
                # all recovery evidence and require operator intervention instead.
                valid, reason = (self.verify_namespace_integrity(ns)
                                 if audit_rec is not None and ns == audit_rec.get("namespace")
                                 else (False, "MISSING_OR_INCONSISTENT_AUDIT_COMMIT"))
                if not valid:
                    return {"recovered": len(rolled_back) + len(finalized),
                            "rolled_back": rolled_back, "finalized": finalized,
                            "blocked": True, "reason": reason, "tx_id": tx_id}
                if "AUDIT_COMMITTED" not in stages:
                    _fsync_append_jsonl(self.wal_path, {
                        "tx_id": tx_id,
                        "stage": "AUDIT_COMMITTED",
                        "audit_hash": audit_rec.get("entry_hash", "") if audit_rec else "",
                        "recovered": True,
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    })
                _fsync_append_jsonl(self.wal_path, {
                    "tx_id": tx_id,
                    "stage": "PROMOTION_FINALIZED",
                    "recovered": True,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                })
                self._discard_backup(backup_path)
                finalized.append(tx_id)
            elif ns:
                facts_path = self._facts_path_for_namespace(ns)
                try:
                    self._restore_facts_snapshot(facts_path, backup_path, had_file)
                except ValueError as exc:
                    return {"recovered": len(rolled_back) + len(finalized),
                            "rolled_back": rolled_back, "finalized": finalized,
                            "blocked": True, "reason": str(exc), "tx_id": tx_id}
                _fsync_append_jsonl(self.wal_path, {
                    "tx_id": tx_id,
                    "stage": "PROMOTION_ROLLED_BACK",
                    "recovered": True,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                })
                self._discard_backup(backup_path)
                rolled_back.append(tx_id)

        return {
            "recovered": len(rolled_back) + len(finalized),
            "rolled_back": rolled_back,
            "finalized": finalized,
        }

    def write_verified_fact(
        self,
        *,
        namespace: str,
        source_task_id: str,
        candidate_id: str,
        subject: str,
        predicate: str,
        value: str,
        evidence_hash: str,
        ledger_hash: str,
        event_seq: int,
        verifier_id: str,
        evidence_sha256: str,
        keywords: list[str] | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        ns = _validate_identifier(namespace, "namespace")
        tid = _validate_identifier(source_task_id, "source_task_id")
        if requires_independent_evidence(ns) and not verifier_id.startswith("trusted_callback:"):
            return {"status": "REJECTED_INDEPENDENT_VERIFIER_REQUIRED", "namespace": ns}

        with self._lock():
            recovery = self._recover_pending_unlocked()
            if recovery.get("blocked"):
                return {"status": "REJECTED_MEMORY_RECOVERY_REQUIRED",
                        "namespace": ns, "source_task_id": tid,
                        "candidate_id": candidate_id, "reason": recovery["reason"]}

            ok, _, chain_msg = self.verify_audit_chain()
            if not ok:
                return {
                    "status": "REJECTED_CORRUPTED_AUDIT_CHAIN",
                    "namespace": ns,
                    "source_task_id": tid,
                    "candidate_id": candidate_id,
                    "reason": chain_msg,
                }

            valid, integrity_reason = self.verify_namespace_integrity(ns)
            if not valid:
                return {
                    "status": "REJECTED_CORRUPTED_MEMORY_PROJECTION",
                    "namespace": ns,
                    "source_task_id": tid,
                    "candidate_id": candidate_id,
                    "reason": integrity_reason,
                }

            if self._is_already_promoted(tid, candidate_id):
                return {
                    "status": "SKIPPED_ALREADY_PROMOTED",
                    "namespace": ns,
                    "source_task_id": tid,
                    "candidate_id": candidate_id,
                }

            clean_subject = redact_text(subject)[0]
            clean_predicate = redact_text(predicate)[0]
            clean_value = redact_text(value)[0]
            content_sha256 = compute_candidate_content_sha256(
                target_namespace=ns,
                subject=clean_subject,
                predicate=clean_predicate,
                value=clean_value,
                tier="CONFIRMED",
            )

            tx_id = f"tx_{secrets.token_hex(8)}"
            facts_path = self._facts_path_for_namespace(ns)
            had_file = os.path.exists(facts_path)
            backup_path = os.path.join(self.wal_backups_dir, f"{tx_id}.facts.bak")

            before_digests: dict[str, str] = {}
            if had_file:
                with open(facts_path, "rb") as src:
                    raw_before = src.read()
                before_digests = {
                    str(fact["fact_id"]): compute_fact_integrity_sha256(ns, fact)
                    for line in raw_before.decode("utf-8").splitlines() if line.strip()
                    for fact in [json.loads(line)]
                }
                with open(backup_path, "wb") as dst:
                    dst.write(raw_before)
                    dst.flush()
                    os.fsync(dst.fileno())

            _fsync_append_jsonl(self.wal_path, {
                "tx_id": tx_id,
                "stage": "PROMOTION_PREPARED",
                "namespace": ns,
                "source_task_id": tid,
                "candidate_id": candidate_id,
                "had_file": had_file,
                "backup_path": backup_path,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            })

            try:
                backend = self._backend(ns)
                written = backend.write_fact(
                    subject=clean_subject,
                    predicate=clean_predicate,
                    value=clean_value,
                    tier="CONFIRMED",
                    keywords=list(keywords or []),
                    source_turn=int(event_seq),
                )
                # Derive a signed temporal delta from the verified pre-image and
                # persisted post-image. The audit therefore describes supersession
                # and review-flag updates as well as the new fact.
                with open(facts_path, "r", encoding="utf-8") as fh:
                    persisted = [json.loads(line) for line in fh if line.strip()]
                after_digests = {
                    str(fact["fact_id"]): compute_fact_integrity_sha256(ns, fact)
                    for fact in persisted
                }
                fact_id = written["fact_id"]
                if (len(after_digests) != len(persisted)
                        or fact_id in before_digests
                        or set(after_digests) != set(before_digests) | {fact_id}):
                    raise ValueError("Unexpected fact projection change")
                fact_integrity_sha256 = after_digests[fact_id]
                fact_updates = [
                    {"fact_id": fid, "before_sha256": digest,
                     "after_sha256": after_digests[fid]}
                    for fid, digest in sorted(before_digests.items())
                    if after_digests[fid] != digest
                ]

                _fsync_append_jsonl(self.wal_path, {
                    "tx_id": tx_id,
                    "stage": "FACT_PERSISTED",
                    "fact_id": written.get("fact_id"),
                    "fact_integrity_sha256": fact_integrity_sha256,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                })

                audit_entry = self._append_audit({
                    "schema_version": MEMORY_SEPARATION_SCHEMA,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "tx_id": tx_id,
                    "status": "PROMOTED",
                    "namespace": ns,
                    "source_task_id": tid,
                    "candidate_id": candidate_id,
                    "fact_id": written.get("fact_id"),
                    "subject": clean_subject,
                    "predicate": clean_predicate,
                    "value": clean_value,
                    "content_sha256": content_sha256,
                    "fact_integrity_sha256": fact_integrity_sha256,
                    "fact_updates": fact_updates,
                    "keywords": list(keywords or []),
                    "evidence_hash": evidence_hash,
                    "evidence_sha256": evidence_sha256,
                    "verifier_id": verifier_id,
                    "ledger_hash": ledger_hash,
                    "event_seq": int(event_seq),
                    "tags": list(tags or []),
                })
                _fsync_append_jsonl(self.wal_path, {
                    "tx_id": tx_id,
                    "stage": "AUDIT_COMMITTED",
                    "audit_hash": audit_entry["entry_hash"],
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                })
            except Exception:
                # A successfully appended audit record is the commit point. Leave
                # the post-image and WAL intact when acknowledgement/marker I/O
                # fails; startup recovery can finish the committed transaction.
                chain_ok, _, _ = self.verify_audit_chain()
                if not chain_ok or any(
                    rec.get("tx_id") == tx_id and rec.get("status") == "PROMOTED"
                    for rec in self._read_audit_records_unlocked()
                ):
                    raise
                self._restore_facts_snapshot(facts_path, backup_path, had_file)
                _fsync_append_jsonl(self.wal_path, {
                    "tx_id": tx_id,
                    "stage": "PROMOTION_ROLLED_BACK",
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                })
                self._discard_backup(backup_path)
                raise

            _fsync_append_jsonl(self.wal_path, {
                "tx_id": tx_id,
                "stage": "PROMOTION_FINALIZED",
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            })
            self._discard_backup(backup_path)
            return {
                "status": "PROMOTED",
                "tx_id": tx_id,
                "namespace": ns,
                "fact_id": written.get("fact_id"),
                "content_sha256": content_sha256,
                "fact_integrity_sha256": fact_integrity_sha256,
                "audit_hash": audit_entry["entry_hash"],
                "audit_hmac_sha256": audit_entry["audit_hmac_sha256"],
                "source_task_id": tid,
                "candidate_id": candidate_id,
            }

    def _retrieve_namespace_unlocked(
        self,
        ns: str,
        recent_messages: list[str],
        *,
        max_items: int,
        max_chars: int,
        recovery: dict[str, Any],
    ) -> dict[str, Any]:
        if recovery.get("blocked"):
            return {"integrity_ok": False, "reason": recovery["reason"],
                    "items": [], "abstained": True}
        integrity_ok, integrity_msg = self.verify_namespace_integrity(ns)
        if not integrity_ok:
            return {
                "integrity_ok": False,
                "reason": integrity_msg,
                "items": [],
                "abstained": True,
            }
        facts_path = self._facts_path_for_namespace(ns)
        if self.read_only and not os.path.exists(facts_path):
            return {"items": [], "abstained": True, "chars_used": 0, "integrity_ok": True, "read_only": True}
        backend = self._backend(ns, create=not self.read_only)
        res = backend.retrieve(
            recent_messages=recent_messages,
            max_items=max_items,
            max_chars=max_chars,
            record_access=False,
        )
        res["integrity_ok"] = True
        return res

    def retrieve_namespace(
        self,
        namespace: str,
        recent_messages: list[str],
        *,
        max_items: int = 8,
        max_chars: int = 2400,
    ) -> dict[str, Any]:
        """Atomic locked read (or lock-free read-only retrieval when memory_root is read-only)."""
        ns = _validate_identifier(namespace, "namespace")
        if self.read_only:
            recovery = self._inspect_pending_unlocked()
            return self._retrieve_namespace_unlocked(
                ns, recent_messages, max_items=max_items, max_chars=max_chars, recovery=recovery
            )
        with self._lock():
            recovery = self._recover_pending_unlocked()
            return self._retrieve_namespace_unlocked(
                ns, recent_messages, max_items=max_items, max_chars=max_chars, recovery=recovery
            )


class TaskWorkspace:
    """Isolated per-task execution workspace using collision-free hex task directory encoding."""

    def __init__(self, tasks_root: str, task_id: str):
        self.tasks_root = os.path.abspath(tasks_root)
        self.task_id = _validate_identifier(task_id, "task_id")
        self.task_dir = os.path.join(self.tasks_root, encode_task_dirname(self.task_id))
        os.makedirs(self.task_dir, exist_ok=True)
        self.ledger = LedgerRuntime(self.task_dir)
        self.candidates_path = os.path.join(self.task_dir, ".b2b", "candidate_memory.jsonl")
        self.origin_path = os.path.join(self.task_dir, "B2B_ORIGIN.md")
        self.state_path = os.path.join(self.task_dir, "B2B_STATE.md")

    def stage_candidate(
        self,
        *,
        subject: str,
        predicate: str,
        value: str,
        target_namespace: str = "global",
        tier: str = "INFERRED",
        keywords: list[str] | None = None,
        tags: list[str] | None = None,
        candidate_id: str | None = None,
    ) -> dict[str, Any]:
        norm_tier = (tier or "INFERRED").upper()
        if norm_tier not in VALID_TIERS:
            raise ValueError(f"Unsupported epistemic tier: {tier!r}")
        ns = _validate_identifier(target_namespace, "namespace")
        clean_subject = redact_text(subject)[0]
        clean_predicate = redact_text(predicate)[0]
        clean_value = redact_text(value)[0]
        content_sha256 = compute_candidate_content_sha256(
            target_namespace=ns,
            subject=clean_subject,
            predicate=clean_predicate,
            value=clean_value,
            tier=norm_tier,
        )
        cid = candidate_id or hashlib.sha256(
            json.dumps([self.task_id, ns, content_sha256], ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        record = {
            "candidate_id": cid,
            "source_task_id": self.task_id,
            "target_namespace": ns,
            "subject": clean_subject,
            "predicate": clean_predicate,
            "value": clean_value,
            "tier": norm_tier,
            "content_sha256": content_sha256,
            "verified": False,
            "evidence_hash": "",
            "evidence_sha256": "",
            "verifier_id": "",
            "ledger_hash": "",
            "event_seq": 0,
            "keywords": list(keywords or []),
            "tags": list(tags or []),
            "staged_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        _fsync_append_jsonl(self.candidates_path, record)
        return record

    def stage_and_verify_candidate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise PermissionError(
            "SELF_CERTIFICATION_FORBIDDEN: TaskWorkspace cannot self-verify candidates. "
            "Use TaskWorkspace.stage_candidate() followed by MemoryVerificationAuthority.verify_and_attest()."
        )

    def list_candidates(self) -> list[dict[str, Any]]:
        if not os.path.exists(self.candidates_path):
            return []
        by_id: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        with open(self.candidates_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                cid = str(rec.get("candidate_id", ""))
                if cid not in by_id:
                    order.append(cid)
                by_id[cid] = rec
        return [by_id[c] for c in order]

    def get_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        for rec in self.list_candidates():
            if rec.get("candidate_id") == candidate_id:
                return rec
        return None


class MemoryVerificationAuthority:
    """Independent verification authority enforcing structured evidence substantiation and HMAC receipts."""

    def __init__(self, global_store: GlobalMemoryStore):
        self.global_store = global_store

    def _receipt_path(self, task_id: str, candidate_id: str) -> str:
        # Collision-free canonical JSON encoding (zero delimiter ambiguity)
        key = hashlib.sha256(json.dumps([task_id, candidate_id], ensure_ascii=False).encode("utf-8")).hexdigest()[:32]
        return os.path.join(self.global_store.receipts_dir, f"rcpt_{key}.json")

    def load_receipt(self, task_id: str, candidate_id: str) -> dict[str, Any] | None:
        path = self._receipt_path(task_id, candidate_id)
        if not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def verify_and_attest(
        self,
        task_workspace: TaskWorkspace,
        candidate_id: str,
        *,
        evidence_files: list[str] | None = None,
        brick_id: str = "T01",
        forbid_regex: str | None = None,
        verifier_id: str = "verify_gate",
        verifier_fn: Callable[[dict[str, Any], TaskWorkspace], tuple[bool, dict[str, Any]]] | None = None,
        require_claim_evidence_match: bool = True,
        task_token: str | None = None,
        require_task_token: bool = False,
    ) -> dict[str, Any]:
        if require_task_token and not self.global_store.verify_task_token(task_workspace.task_id, task_token):
            return {
                "attested": False,
                "reason": "ACCESS_DENIED_INVALID_TASK_TOKEN",
                "candidate_id": candidate_id,
            }

        cand = task_workspace.get_candidate(candidate_id)
        if cand is None:
            return {"attested": False, "reason": "CANDIDATE_NOT_FOUND", "candidate_id": candidate_id}

        ns = str(cand["target_namespace"])
        confirmed_content_sha256 = compute_candidate_content_sha256(
            target_namespace=ns,
            subject=str(cand["subject"]),
            predicate=str(cand["predicate"]),
            value=str(cand["value"]),
            tier="CONFIRMED",
        )

        evidence_payload: dict[str, Any]
        if evidence_files and (requires_independent_evidence(ns) or not require_claim_evidence_match):
            return {"attested": False, "reason": "INDEPENDENT_VERIFIER_REQUIRED", "candidate_id": candidate_id}
        if evidence_files:
            vg = verify_brick(
                task_workspace.task_dir,
                brick_id,
                evidence_files,
                forbid_regex=forbid_regex,
                check_cmd=None,
                allow_shell=False,
            )
            if not vg.get("commit_allowed") or vg.get("verdict") != "VERIFIED":
                return {
                    "attested": False,
                    "reason": "VERIFY_GATE_FAILED",
                    "candidate_id": candidate_id,
                    "verify_gate_receipt": vg,
                }
            if require_claim_evidence_match:
                sub_ok, sub_msg = _evidence_substantiates_claim(
                    task_workspace.task_dir,
                    evidence_files,
                    subject=str(cand["subject"]),
                    predicate=str(cand["predicate"]),
                    value=str(cand["value"]),
                )
                if not sub_ok:
                    return {
                        "attested": False,
                        "reason": "EVIDENCE_DOES_NOT_SUBSTANTIATE_CLAIM",
                        "detail": sub_msg,
                        "candidate_id": candidate_id,
                    }
            evidence_payload = {
                "verifier": "verify_gate_structured_claim",
                "brick_id": brick_id,
                "file_hashes": vg.get("file_hashes", {}),
                "claim_substantiated": bool(require_claim_evidence_match),
                "verdict": vg.get("verdict"),
            }
            eff_verifier_id = "verify_gate_structured_claim"
        elif verifier_fn is not None:
            ok, details = verifier_fn(cand, task_workspace)
            if not ok:
                return {
                    "attested": False,
                    "reason": "VERIFIER_FN_REJECTED",
                    "candidate_id": candidate_id,
                    "details": details,
                }
            evidence_payload = {"verifier": verifier_id, "details": details}
            eff_verifier_id = _validate_identifier("trusted_callback:" + verifier_id, "verifier_id")
        else:
            return {
                "attested": False,
                "reason": "NO_INDEPENDENT_VERIFIER_EVIDENCE",
                "candidate_id": candidate_id,
            }

        evidence_sha256 = hashlib.sha256(
            json.dumps(evidence_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

        ev = task_workspace.ledger.append_event(
            event_type="MEMORY_CANDIDATE_VERIFIED",
            brick_id=brick_id,
            idempotency_key=f"auth_verify:{task_workspace.task_id}:{candidate_id}:{evidence_sha256[:16]}",
            payload={
                "candidate_id": candidate_id,
                "target_namespace": ns,
                "content_sha256": confirmed_content_sha256,
                "evidence_sha256": evidence_sha256,
                "verifier_id": eff_verifier_id,
                "verdict": "VERIFIED",
            },
        )
        event_seq = int(ev["seq"])
        ledger_hash = str(ev["event_hash"])

        authority_key = self.global_store._get_authority_key()
        sig_hmac = compute_promotion_receipt_hmac(
            authority_key,
            task_id=task_workspace.task_id,
            candidate_id=candidate_id,
            event_seq=event_seq,
            ledger_hash=ledger_hash,
            content_sha256=confirmed_content_sha256,
            evidence_sha256=evidence_sha256,
            verifier_id=eff_verifier_id,
            verdict="VERIFIED",
        )

        receipt = {
            "schema_version": MEMORY_SEPARATION_SCHEMA,
            "task_id": task_workspace.task_id,
            "candidate_id": candidate_id,
            "target_namespace": ns,
            "event_seq": event_seq,
            "ledger_hash": ledger_hash,
            "content_sha256": confirmed_content_sha256,
            "evidence_sha256": evidence_sha256,
            "verifier_id": eff_verifier_id,
            "verdict": "VERIFIED",
            "evidence_class": "trusted_callback" if eff_verifier_id.startswith("trusted_callback:") else "local_assertion",
            "signature_hmac_sha256": sig_hmac,
            "attested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        _fsync_write_text(
            self._receipt_path(task_workspace.task_id, candidate_id),
            json.dumps(receipt, indent=2, ensure_ascii=False) + "\n",
        )

        updated_cand = dict(cand)
        updated_cand.update({
            "tier": "CONFIRMED",
            "content_sha256": confirmed_content_sha256,
            "verified": True,
            "evidence_hash": sig_hmac,
            "evidence_sha256": evidence_sha256,
            "verifier_id": eff_verifier_id,
            "ledger_hash": ledger_hash,
            "event_seq": event_seq,
        })
        _fsync_append_jsonl(task_workspace.candidates_path, updated_cand)
        return {"attested": True, "receipt": receipt, "candidate": updated_cand}


class MemoryGateway:
    """Server-side Fail-Closed ACL, capability token check, tamper-evident read & HMAC promotion gateway."""

    def __init__(
        self,
        global_store: GlobalMemoryStore,
        policies: dict[str, TaskMemoryPolicy] | None = None,
    ):
        self.global_store = global_store
        self.authority = MemoryVerificationAuthority(global_store)
        self._policies: dict[str, TaskMemoryPolicy] = dict(policies or {})

    def register_policy(self, policy: TaskMemoryPolicy, *, persist: bool = True) -> dict[str, Any]:
        self._policies[policy.task_id] = policy
        if persist:
            return self.global_store.save_acl_policy(policy)
        out = policy.to_dict()
        out["task_token"] = self.global_store.issue_task_token(policy.task_id, token_version=policy.token_version)
        return out

    def get_policy(self, task_id: str) -> TaskMemoryPolicy:
        tid = _validate_identifier(task_id, "task_id")
        if tid in self._policies:
            return self._policies[tid]
        stored = self.global_store.get_acl_policy(tid)
        if stored is not None:
            return stored
        return TaskMemoryPolicy(task_id=tid)

    def read_for_task(
        self,
        task_id: str,
        *,
        namespace: str = "global",
        recent_messages: list[str],
        max_items: int | None = None,
        max_chars: int | None = None,
        task_token: str | None = None,
        require_task_token: bool = False,
    ) -> dict[str, Any]:
        policy = self.get_policy(task_id)
        ns = _validate_identifier(namespace, "namespace")
        if require_task_token and not self.global_store.verify_task_token(policy.task_id, task_token):
            return {
                "allowed": False,
                "reason": "ACCESS_DENIED_INVALID_TASK_TOKEN",
                "task_id": policy.task_id,
                "namespace": ns,
                "items": [],
            }
        if ns not in policy.read_namespaces:
            return {
                "allowed": False,
                "reason": "ACCESS_DENIED_READ_NAMESPACE",
                "task_id": policy.task_id,
                "namespace": ns,
                "items": [],
            }
        capped_items = max(0, min(max_items if max_items is not None else policy.max_retrieve_items, policy.max_retrieve_items))
        capped_chars = max(0, min(max_chars if max_chars is not None else policy.max_retrieve_chars, policy.max_retrieve_chars))
        result = self.global_store.retrieve_namespace(
            ns,
            recent_messages,
            max_items=capped_items,
            max_chars=capped_chars,
        )
        if not result.get("integrity_ok", False):
            return {
                "allowed": False,
                "integrity_ok": False,
                "reason": result.get("reason", "MEMORY_INTEGRITY_CHECK_FAILED"),
                "task_id": policy.task_id,
                "namespace": ns,
                "items": [],
            }
        return {
            "allowed": True,
            "integrity_ok": True,
            "task_id": policy.task_id,
            "namespace": ns,
            "budget_items": capped_items,
            "budget_chars": capped_chars,
            "items": result.get("items", []),
            "total_chars": result.get("total_chars", 0),
            "abstained": result.get("abstained", False),
        }

    def promote_verified_candidates(
        self,
        task_workspace: TaskWorkspace,
        *,
        task_token: str | None = None,
        require_task_token: bool = False,
    ) -> dict[str, Any]:
        if require_task_token and not self.global_store.verify_task_token(task_workspace.task_id, task_token):
            return {
                "schema_version": MEMORY_SEPARATION_SCHEMA,
                "task_id": task_workspace.task_id,
                "allowed": False,
                "reason": "ACCESS_DENIED_INVALID_TASK_TOKEN",
                "promoted": [],
                "rejected": [],
                "skipped": [],
            }

        policy = self.get_policy(task_workspace.task_id)
        if not policy.can_promote:
            return {
                "schema_version": MEMORY_SEPARATION_SCHEMA,
                "task_id": task_workspace.task_id,
                "allowed": False,
                "reason": "ACCESS_DENIED_PROMOTE",
                "promoted": [],
                "rejected": [],
                "skipped": [],
            }

        ledger_ok, _, ledger_msg = task_workspace.ledger.verify_chain()
        if not ledger_ok:
            return {
                "schema_version": MEMORY_SEPARATION_SCHEMA,
                "task_id": task_workspace.task_id,
                "allowed": False,
                "reason": f"REJECTED_CORRUPTED_TASK_LEDGER:{ledger_msg}",
                "promoted": [],
                "rejected": [],
                "skipped": [],
            }

        ledger_events_by_seq: dict[int, dict[str, Any]] = {}
        for ev in task_workspace.ledger.read_events():
            ledger_events_by_seq[int(ev.get("seq", 0))] = ev

        authority_key = self.global_store._get_authority_key()
        promoted: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []

        for cand in task_workspace.list_candidates():
            cid = str(cand.get("candidate_id", ""))
            ns = str(cand.get("target_namespace", ""))

            if ns not in policy.write_namespaces:
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "ACCESS_DENIED_WRITE_NAMESPACE"})
                continue
            if cand.get("source_task_id") != task_workspace.task_id:
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "REJECTED_TASK_ID_MISMATCH"})
                continue
            if not cand.get("verified"):
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "REJECTED_UNVERIFIED"})
                continue
            if cand.get("tier") != "CONFIRMED":
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": f"REJECTED_EPISTEMIC_TIER:{cand.get('tier')}"})
                continue

            recomputed_content = compute_candidate_content_sha256(
                target_namespace=ns,
                subject=str(cand.get("subject", "")),
                predicate=str(cand.get("predicate", "")),
                value=str(cand.get("value", "")),
                tier=str(cand.get("tier", "")),
            )
            if cand.get("content_sha256") != recomputed_content:
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "REJECTED_TAMPERED_CANDIDATE_CONTENT"})
                continue

            ev_seq = int(cand.get("event_seq", 0))
            ledger_ev = ledger_events_by_seq.get(ev_seq)
            if ledger_ev is None:
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "REJECTED_LEDGER_EVENT_NOT_FOUND"})
                continue
            if ledger_ev.get("event_type") not in _VERIFIED_LEDGER_EVENT_TYPES:
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "REJECTED_LEDGER_EVENT_NOT_VERIFIED_TYPE"})
                continue
            actual_ledger_hash = str(ledger_ev.get("event_hash", ""))
            if not actual_ledger_hash or cand.get("ledger_hash") != actual_ledger_hash:
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "REJECTED_LEDGER_HASH_MISMATCH"})
                continue
            ev_payload = ledger_ev.get("payload") or {}
            verifier_id = str(ev_payload.get("verifier_id", ""))
            evidence_sha256 = str(ev_payload.get("evidence_sha256", ""))
            if (
                ev_payload.get("candidate_id") != cid
                or ev_payload.get("content_sha256") != recomputed_content
                or ev_payload.get("verdict") != "VERIFIED"
                or not verifier_id
                or not _SHA256_RE.match(evidence_sha256)
            ):
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "REJECTED_LEDGER_PAYLOAD_MISMATCH"})
                continue

            stored_rcpt = self.authority.load_receipt(task_workspace.task_id, cid)
            if stored_rcpt is None:
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "REJECTED_MISSING_AUTHORITY_RECEIPT"})
                continue

            expected_hmac = compute_promotion_receipt_hmac(
                authority_key,
                task_id=task_workspace.task_id,
                candidate_id=cid,
                event_seq=ev_seq,
                ledger_hash=actual_ledger_hash,
                content_sha256=recomputed_content,
                evidence_sha256=evidence_sha256,
                verifier_id=verifier_id,
                verdict="VERIFIED",
            )
            cand_sig = str(cand.get("evidence_hash", ""))
            rcpt_sig = str(stored_rcpt.get("signature_hmac_sha256", ""))
            if (
                not _SHA256_RE.match(cand_sig)
                or not hmac.compare_digest(cand_sig, expected_hmac)
                or not hmac.compare_digest(rcpt_sig, expected_hmac)
            ):
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "REJECTED_FORGED_OR_INVALID_HMAC_RECEIPT"})
                continue

            if requires_independent_evidence(ns) and not verifier_id.startswith("trusted_callback:"):
                rejected.append({"candidate_id": cid, "namespace": ns, "reason": "INDEPENDENT_VERIFIER_REQUIRED"})
                continue
            outcome = self.global_store.write_verified_fact(
                namespace=ns,
                source_task_id=task_workspace.task_id,
                candidate_id=cid,
                subject=str(cand["subject"]),
                predicate=str(cand["predicate"]),
                value=str(cand["value"]),
                evidence_hash=expected_hmac,
                ledger_hash=actual_ledger_hash,
                event_seq=ev_seq,
                verifier_id=verifier_id,
                evidence_sha256=evidence_sha256,
                keywords=cand.get("keywords"),
                tags=cand.get("tags"),
            )
            if outcome["status"] == "SKIPPED_ALREADY_PROMOTED":
                skipped.append(outcome)
            elif outcome["status"] == "PROMOTED":
                promoted.append(outcome)
            else:
                rejected.append(outcome)

        return {
            "schema_version": MEMORY_SEPARATION_SCHEMA,
            "task_id": task_workspace.task_id,
            "allowed": True,
            "promoted": promoted,
            "rejected": rejected,
            "skipped": skipped,
        }
