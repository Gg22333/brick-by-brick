#!/usr/bin/env python3
"""Mode C: Zero-Dependency Long-Horizon Same-Identity Conversational Memory Engine (v2.8.0).

Implements a modular MemoryBackend ABC with a built-in zero-dependency Lite default
(StdlibMemoryBackend) designed for multi-turn same-identity conversations:
1. Bi-Temporal Fact Ledger (.b2b/facts.jsonl): valid_from / valid_to / superseded_by
   + Cascade Invalidation (derived_from -> needs_review) to prevent contradictions.
2. 3-Tier Epistemic Write Gate:
   - CONFIRMED: persisted & authoritative (supersedes conflicting active facts)
   - INFERRED: quarantined as PENDING_CONFIRMATION until explicitly confirmed
   - HYPOTHETICAL: rejected from persistent storage (zero joke/what-if poisoning)
3. Zero-Embedding Associative Retrieval:
   - Entity Alias Map (.b2b/aliases.json)
   - Pure-stdlib BM25 (CJK + Latin tokenization) + ACT-R recency/frequency boost
   - SillyTavern-style Scan Depth + Inclusion Group mutual exclusion + char budget
   - A-MEM Zettelkasten 1-hop bidirectional link expansion
4. Dynamic Session Blackboard & Thread Stack (.b2b/session_state.json):
   - Fast variables (communication mode, tone notes) + push/pop topic threads
5. Deterministic Near-End Re-Anchor Trigger & Cross-Task Lessons (.b2b/lessons.md).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from abc import ABC, abstractmethod
from typing import Any

from ledger_runtime import LedgerRuntime, win_safe_replace
from redaction import redact_obj, redact_text

MEMORY_ENGINE_VERSION = "2.8.0"
VALID_TIERS = {"CONFIRMED", "INFERRED", "HYPOTHETICAL"}


def _tokenize(text: str) -> list[str]:
    """Tokenize mixed Latin/numeric words and CJK unigrams + bigrams (zero-dep)."""
    low = (text or "").lower()
    latin = re.findall(r"[a-z0-9_+-]{2,}", low)
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", low)
    cjk_tokens: list[str] = []
    for run in cjk_runs:
        for ch in run:
            cjk_tokens.append(ch)
        for i in range(len(run) - 1):
            cjk_tokens.append(run[i : i + 2])
    return latin + cjk_tokens


class MemoryBackend(ABC):
    """Abstract interface for Lite (stdlib) and Heavy (vector/graph) Mode C memory backends."""

    @abstractmethod
    def write_fact(
        self,
        subject: str,
        predicate: str,
        value: str,
        tier: str = "CONFIRMED",
        source_turn: int = 0,
        keywords: list[str] | None = None,
        tags: list[str] | None = None,
        links: list[str] | None = None,
        inclusion_group: str | None = None,
        priority: int = 1,
        derived_from: list[str] | None = None,
    ) -> dict[str, Any]:
        """Persist or gate a fact according to epistemic tier and bi-temporal rules."""

    @abstractmethod
    def confirm_fact(self, fact_id: str, source_turn: int = 0) -> dict[str, Any]:
        """Promote a PENDING_CONFIRMATION (INFERRED) fact to CONFIRMED."""

    @abstractmethod
    def retrieve(
        self,
        recent_messages: list[str],
        scan_depth: int = 3,
        max_items: int = 5,
        max_chars: int = 1500,
        expand_1hop: bool = True,
        current_turn: int | None = None,
        min_score: float = 0.25,
        record_access: bool = True,
    ) -> dict[str, Any]:
        """Retrieve relevant active CONFIRMED facts using bounded budget & anti-contradiction rules."""


class StdlibMemoryBackend(MemoryBackend):
    """Zero-dependency Python stdlib Mode C memory engine (Lite default)."""

    def __init__(self, project_root: str):
        self.root = os.path.abspath(project_root)
        self.b2b = os.path.join(self.root, ".b2b")
        os.makedirs(self.b2b, exist_ok=True)
        self.facts_path = os.path.join(self.b2b, "facts.jsonl")
        self.aliases_path = os.path.join(self.b2b, "aliases.json")
        self.session_path = os.path.join(self.b2b, "session_state.json")
        self.lessons_jsonl_path = os.path.join(self.b2b, "lessons.jsonl")
        self.lessons_md_path = os.path.join(self.b2b, "lessons.md")

    # ---- Entity Alias Map ----

    def load_aliases(self) -> dict[str, str]:
        if not os.path.isfile(self.aliases_path):
            return {}
        with open(self.aliases_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {str(k).lower(): str(v) for k, v in (data or {}).items()}

    def register_alias(self, alias: str, canonical: str) -> dict[str, Any]:
        al = (alias or "").strip().lower()
        ca = (canonical or "").strip()
        if not al or not ca:
            raise ValueError("alias and canonical must be non-empty")
        aliases = self.load_aliases()
        aliases[al] = ca
        tmp = f"{self.aliases_path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(aliases, f, indent=2, ensure_ascii=False, sort_keys=True)
        win_safe_replace(tmp, self.aliases_path)
        return {"alias": al, "canonical": ca, "total_aliases": len(aliases)}

    def _expand_aliases(self, text: str, aliases: dict[str, str]) -> str:
        if not aliases or not text:
            return text
        out = text
        low = text.lower()
        extras: list[str] = []
        for al, ca in aliases.items():
            if al in low:
                extras.append(ca)
        if extras:
            out = out + " " + " ".join(extras)
        return out

    # ---- Bi-Temporal Fact Ledger ----

    def _load_facts(self) -> list[dict[str, Any]]:
        if not os.path.isfile(self.facts_path):
            return []
        facts: list[dict[str, Any]] = []
        with open(self.facts_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    facts.append(json.loads(line))
        return facts

    def _save_facts(self, facts: list[dict[str, Any]]) -> None:
        tmp = f"{self.facts_path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            for rec in facts:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        win_safe_replace(tmp, self.facts_path)

    def _normalize_subject(self, subject: str) -> str:
        aliases = self.load_aliases()
        s = (subject or "").strip()
        return aliases.get(s.lower(), s)

    def write_fact(
        self,
        subject: str,
        predicate: str,
        value: str,
        tier: str = "CONFIRMED",
        source_turn: int = 0,
        keywords: list[str] | None = None,
        tags: list[str] | None = None,
        links: list[str] | None = None,
        inclusion_group: str | None = None,
        priority: int = 1,
        derived_from: list[str] | None = None,
    ) -> dict[str, Any]:
        tier_up = str(tier or "CONFIRMED").upper()
        if tier_up not in VALID_TIERS:
            raise ValueError(f"Invalid epistemic tier: {tier_up} (expected one of {sorted(VALID_TIERS)})")

        # Tier 3 gate: HYPOTHETICAL is never persisted to long-term memory
        if tier_up == "HYPOTHETICAL":
            return {
                "persisted": False,
                "tier": "HYPOTHETICAL",
                "reason": "HYPOTHETICAL_NOT_PERSISTED",
                "fact_id": None,
            }

        subj = self._normalize_subject(redact_text(str(subject).strip())[0])
        pred = redact_text(str(predicate).strip())[0]
        val = redact_text(str(value).strip())[0]
        kw_clean = [redact_text(str(k).strip())[0] for k in (keywords or []) if str(k).strip()]
        tag_clean = [redact_text(str(t).strip())[0] for t in (tags or []) if str(t).strip()]
        link_clean = [str(l).strip() for l in (links or []) if str(l).strip()]
        deriv_clean = [str(d).strip() for d in (derived_from or []) if str(d).strip()]
        inc_group = str(inclusion_group).strip() if inclusion_group else None

        now_ts = round(time.time(), 3)
        facts = self._load_facts()
        fid = "F" + hashlib.sha256(
            f"{subj}|{pred}|{val}|{source_turn}|{len(facts)}|{now_ts}".encode("utf-8")
        ).hexdigest()[:10]

        superseded_ids: list[str] = []
        cascade_flagged_ids: list[str] = []

        status = "ACTIVE" if tier_up == "CONFIRMED" else "PENDING_CONFIRMATION"

        if tier_up == "CONFIRMED":
            # Close valid_to on any conflicting active CONFIRMED fact (same subject+predicate or same inclusion_group)
            for existing in facts:
                if existing.get("status") != "ACTIVE" or existing.get("valid_to") is not None:
                    continue
                same_sp = (
                    existing.get("subject", "").lower() == subj.lower()
                    and existing.get("predicate", "").lower() == pred.lower()
                )
                same_group = bool(inc_group) and existing.get("inclusion_group") == inc_group
                if same_sp or same_group:
                    existing["valid_to"] = now_ts
                    existing["status"] = "SUPERSEDED"
                    existing["superseded_by"] = fid
                    superseded_ids.append(existing["fact_id"])

            # Cascade Invalidation: flag downstream derived facts for review
            if superseded_ids:
                sup_set = set(superseded_ids)
                for existing in facts:
                    if existing.get("status") == "ACTIVE":
                        deps = set(existing.get("derived_from") or [])
                        if deps & sup_set:
                            existing["needs_review"] = True
                            cascade_flagged_ids.append(existing["fact_id"])

        new_rec = {
            "fact_id": fid,
            "subject": subj,
            "predicate": pred,
            "value": val,
            "tier": tier_up,
            "status": status,
            "valid_from": now_ts,
            "valid_to": None,
            "ingested_at": now_ts,
            "superseded_by": None,
            "source_turn": int(source_turn),
            "keywords": kw_clean,
            "tags": tag_clean,
            "links": link_clean,
            "inclusion_group": inc_group,
            "priority": int(priority),
            "derived_from": deriv_clean,
            "needs_review": False,
            "access_count": 0,
            "last_accessed_turn": int(source_turn),
        }
        facts.append(new_rec)
        self._save_facts(facts)

        return {
            "persisted": True,
            "fact_id": fid,
            "tier": tier_up,
            "status": status,
            "superseded_ids": superseded_ids,
            "cascade_flagged_ids": cascade_flagged_ids,
            "fact": new_rec,
        }

    def confirm_fact(self, fact_id: str, source_turn: int = 0) -> dict[str, Any]:
        facts = self._load_facts()
        target = next((f for f in facts if f.get("fact_id") == fact_id), None)
        if target is None:
            raise ValueError(f"Unknown fact_id: {fact_id}")
        if target.get("status") == "ACTIVE" and target.get("tier") == "CONFIRMED":
            return {"confirmed": True, "already_confirmed": True, "fact_id": fact_id}

        now_ts = round(time.time(), 3)
        subj = target["subject"]
        pred = target["predicate"]
        inc_group = target.get("inclusion_group")
        superseded_ids: list[str] = []

        for existing in facts:
            if existing["fact_id"] == fact_id:
                continue
            if existing.get("status") != "ACTIVE" or existing.get("valid_to") is not None:
                continue
            same_sp = (
                existing.get("subject", "").lower() == subj.lower()
                and existing.get("predicate", "").lower() == pred.lower()
            )
            same_group = bool(inc_group) and existing.get("inclusion_group") == inc_group
            if same_sp or same_group:
                existing["valid_to"] = now_ts
                existing["status"] = "SUPERSEDED"
                existing["superseded_by"] = fact_id
                superseded_ids.append(existing["fact_id"])

        target["tier"] = "CONFIRMED"
        target["status"] = "ACTIVE"
        target["valid_from"] = now_ts
        target["valid_to"] = None
        if source_turn:
            target["last_accessed_turn"] = int(source_turn)
        self._save_facts(facts)
        return {
            "confirmed": True,
            "already_confirmed": False,
            "fact_id": fact_id,
            "superseded_ids": superseded_ids,
        }

    def retrieve(
        self,
        recent_messages: list[str],
        scan_depth: int = 3,
        max_items: int = 5,
        max_chars: int = 1500,
        expand_1hop: bool = True,
        current_turn: int | None = None,
        min_score: float = 0.25,
        record_access: bool = True,
    ) -> dict[str, Any]:
        facts = self._load_facts()
        active = [
            f for f in facts if f.get("tier") == "CONFIRMED" and f.get("status") == "ACTIVE" and f.get("valid_to") is None
        ]
        if not active or not recent_messages:
            return {"items": [], "expanded_1hop": [], "total_chars": 0, "abstained": True}

        aliases = self.load_aliases()
        depth = max(1, int(scan_depth))
        window_text = "\n".join(str(m) for m in recent_messages[-depth:])
        expanded_query = self._expand_aliases(window_text, aliases)
        q_tokens = set(_tokenize(expanded_query))
        if not q_tokens:
            return {"items": [], "expanded_1hop": [], "total_chars": 0, "abstained": True}

        # Build corpus doc texts & DF for pure-stdlib BM25
        docs_tokens: list[list[str]] = []
        df: dict[str, int] = {}
        for f in active:
            doc_str = " ".join(
                [
                    f.get("subject", ""),
                    f.get("predicate", ""),
                    f.get("value", ""),
                    " ".join(f.get("keywords") or []),
                    " ".join(f.get("tags") or []),
                ]
            )
            doc_str = self._expand_aliases(doc_str, aliases)
            toks = _tokenize(doc_str)
            docs_tokens.append(toks)
            for t in set(toks):
                df[t] = df.get(t, 0) + 1

        n_docs = len(active)
        avgdl = sum(len(t) for t in docs_tokens) / max(1, n_docs)
        k1, b = 1.5, 0.75
        cur_t = current_turn if current_turn is not None else max((f.get("source_turn", 0) for f in active), default=0)

        scored: list[tuple[float, dict[str, Any]]] = []
        for idx, f in enumerate(active):
            toks = docs_tokens[idx]
            dl = len(toks)
            tf_map: dict[str, int] = {}
            for t in toks:
                tf_map[t] = tf_map.get(t, 0) + 1
            bm25 = 0.0
            for qt in q_tokens:
                tf = tf_map.get(qt, 0)
                if tf == 0:
                    continue
                idf = math.log(1.0 + (n_docs - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5))
                bm25 += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / max(1.0, avgdl)))
            if bm25 <= 0.0:
                continue
            # ACT-R lightweight recency + access frequency + priority bonus
            age = max(0, cur_t - int(f.get("last_accessed_turn", f.get("source_turn", 0))))
            recency_boost = 0.15 / (1.0 + 0.1 * age)
            freq_boost = 0.05 * math.log1p(int(f.get("access_count", 0)))
            prio_boost = 0.05 * int(f.get("priority", 1))
            total_score = bm25 + recency_boost + freq_boost + prio_boost
            if total_score >= min_score:
                scored.append((round(total_score, 4), f))

        scored.sort(key=lambda x: (-x[0], -int(x[1].get("priority", 1)), -int(x[1].get("source_turn", 0))))

        # Inclusion group mutual exclusion + char budget enforcement
        selected: list[dict[str, Any]] = []
        used_groups: set[str] = set()
        selected_ids: set[str] = set()
        total_chars = 0

        for sc, f in scored:
            if len(selected) >= max_items:
                break
            grp = f.get("inclusion_group")
            if grp and grp in used_groups:
                continue
            line_repr = f"[{f['fact_id']}] {f['subject']}.{f['predicate']} = {f['value']}"
            if total_chars + len(line_repr) + 1 > max_chars:
                continue
            item = dict(f)
            item["_score"] = sc
            selected.append(item)
            selected_ids.add(f["fact_id"])
            if grp:
                used_groups.add(grp)
            total_chars += len(line_repr) + 1

        # A-MEM Zettelkasten 1-hop link expansion (bidirectional)
        expanded_1hop: list[dict[str, Any]] = []
        if expand_1hop and selected:
            active_by_id = {f["fact_id"]: f for f in active}
            neighbor_ids: list[str] = []
            for item in selected:
                for lid in item.get("links") or []:
                    if lid in active_by_id and lid not in selected_ids and lid not in neighbor_ids:
                        neighbor_ids.append(lid)
            # Also check reverse links pointing into selected cards
            for f in active:
                if f["fact_id"] in selected_ids or f["fact_id"] in neighbor_ids:
                    continue
                if any(lid in selected_ids for lid in (f.get("links") or [])):
                    neighbor_ids.append(f["fact_id"])

            for nid in neighbor_ids:
                if len(selected) + len(expanded_1hop) >= max_items:
                    break
                nf = active_by_id[nid]
                grp = nf.get("inclusion_group")
                if grp and grp in used_groups:
                    continue
                line_repr = f"[{nf['fact_id']}] {nf['subject']}.{nf['predicate']} = {nf['value']}"
                if total_chars + len(line_repr) + 1 > max_chars:
                    continue
                n_item = dict(nf)
                n_item["_score"] = 0.0
                n_item["_via_1hop"] = True
                expanded_1hop.append(n_item)
                selected_ids.add(nid)
                if grp:
                    used_groups.add(grp)
                total_chars += len(line_repr) + 1

        # Refresh ACT-R access metadata for retrieved facts
        if record_access and selected_ids:
            for orig in facts:
                if orig["fact_id"] in selected_ids:
                    orig["access_count"] = int(orig.get("access_count", 0)) + 1
                    orig["last_accessed_turn"] = cur_t
            self._save_facts(facts)

        return {
            "items": selected,
            "expanded_1hop": expanded_1hop,
            "total_chars": total_chars,
            "abstained": len(selected) == 0,
        }

    # ---- Dynamic Session Blackboard & Thread Stack ----

    def load_session_state(self) -> dict[str, Any]:
        if not os.path.isfile(self.session_path):
            return {
                "mode": "default",
                "tone_notes": "",
                "active_thread": None,
                "suspended_threads": [],
                "turn_count": 0,
            }
        with open(self.session_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save_session_state(self, state: dict[str, Any]) -> None:
        tmp = f"{self.session_path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
        win_safe_replace(tmp, self.session_path)

    def update_session_blackboard(
        self,
        mode: str | None = None,
        tone_notes: str | None = None,
        turn_count: int | None = None,
    ) -> dict[str, Any]:
        st = self.load_session_state()
        if mode is not None:
            st["mode"] = redact_text(str(mode).strip())[0]
        if tone_notes is not None:
            st["tone_notes"] = redact_text(str(tone_notes).strip())[0]
        if turn_count is not None:
            st["turn_count"] = int(turn_count)
        self._save_session_state(st)
        return st

    def push_thread(
        self,
        topic: str,
        anchor_summary: str = "",
        turn_num: int = 0,
    ) -> dict[str, Any]:
        """Suspend current active thread (if any) onto the stack and open a new tangent thread."""
        st = self.load_session_state()
        if st.get("active_thread"):
            st.setdefault("suspended_threads", []).append(st["active_thread"])
        tid = "TH-" + hashlib.sha256(f"{topic}:{turn_num}:{time.time()}".encode("utf-8")).hexdigest()[:8]
        st["active_thread"] = {
            "thread_id": tid,
            "topic": redact_text(str(topic).strip())[0],
            "anchor_summary": redact_text(str(anchor_summary).strip())[0],
            "started_turn": int(turn_num),
        }
        self._save_session_state(st)
        return st

    def pop_thread(self) -> dict[str, Any]:
        """Close current tangent thread and restore the most recently suspended thread."""
        st = self.load_session_state()
        closed = st.get("active_thread")
        stack = st.get("suspended_threads") or []
        restored = stack.pop() if stack else None
        st["active_thread"] = restored
        st["suspended_threads"] = stack
        self._save_session_state(st)
        return {"closed_thread": closed, "active_thread": restored, "suspended_depth": len(stack)}

    # ---- Cross-Task Lessons Playbook (.b2b/lessons.md) ----

    def record_lesson(
        self,
        rule: str,
        context: str = "",
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        clean_rule = redact_text(str(rule).strip())[0]
        clean_ctx = redact_text(str(context).strip())[0]
        if not clean_rule:
            raise ValueError("Lesson rule must be non-empty")
        rule_hash = hashlib.sha256(clean_rule.lower().encode("utf-8")).hexdigest()[:12]

        lessons: list[dict[str, Any]] = []
        if os.path.isfile(self.lessons_jsonl_path):
            with open(self.lessons_jsonl_path, "r", encoding="utf-8") as f:
                for ln in f:
                    ln = ln.strip()
                    if ln:
                        lessons.append(json.loads(ln))

        for ex in lessons:
            if ex.get("rule_hash") == rule_hash:
                return {"recorded": True, "deduplicated": True, "lesson_id": ex["lesson_id"], "lessons_md": self.lessons_md_path}

        lid = f"L-{rule_hash[:8]}"
        rec = {
            "lesson_id": lid,
            "rule_hash": rule_hash,
            "rule": clean_rule,
            "context": clean_ctx,
            "tags": [str(t).strip() for t in (tags or []) if str(t).strip()],
            "ts": round(time.time(), 3),
        }
        lessons.append(rec)

        tmp_j = f"{self.lessons_jsonl_path}.tmp.{os.getpid()}"
        with open(tmp_j, "w", encoding="utf-8", newline="\n") as f:
            for item in lessons:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
        win_safe_replace(tmp_j, self.lessons_jsonl_path)

        # Render human-auditable .b2b/lessons.md
        md_lines = ["# B2B Cross-Task Lessons Playbook", ""]
        for item in lessons:
            tag_str = f" [{', '.join(item['tags'])}]" if item.get("tags") else ""
            md_lines.append(f"- **{item['lesson_id']}**{tag_str}: {item['rule']}")
            if item.get("context"):
                md_lines.append(f"  - Context: {item['context']}")
        tmp_m = f"{self.lessons_md_path}.tmp.{os.getpid()}"
        with open(tmp_m, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(md_lines) + "\n")
        win_safe_replace(tmp_m, self.lessons_md_path)

        return {"recorded": True, "deduplicated": False, "lesson_id": lid, "lessons_md": self.lessons_md_path}

    def load_lessons(self, tags: list[str] | None = None, max_items: int = 10) -> list[dict[str, Any]]:
        if not os.path.isfile(self.lessons_jsonl_path):
            return []
        out: list[dict[str, Any]] = []
        tag_filter = {t.lower() for t in (tags or []) if t}
        with open(self.lessons_jsonl_path, "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                rec = json.loads(ln)
                if tag_filter:
                    rec_tags = {t.lower() for t in (rec.get("tags") or [])}
                    if not (rec_tags & tag_filter):
                        continue
                out.append(rec)
        return out[-max_items:]

    # ---- Deterministic Near-End Re-Anchor (Author's Note) ----

    def render_near_end_anchor(
        self,
        recent_messages: list[str],
        turn_num: int,
        reanchor_interval: int = 8,
        correction_detected: bool = False,
        post_compaction: bool = False,
        max_chars: int = 1800,
    ) -> dict[str, Any]:
        """Deterministically decide whether near-end re-anchoring is due and compile bounded anchor text."""
        reasons: list[str] = []
        if post_compaction:
            reasons.append("post_compaction")
        if correction_detected:
            reasons.append("user_correction")
        if turn_num > 0 and reanchor_interval > 0 and (turn_num % reanchor_interval == 0):
            reasons.append(f"interval_{reanchor_interval}")

        triggered = len(reasons) > 0
        origin_path = os.path.join(self.b2b, "B2B_ORIGIN.md")
        origin_excerpt = ""
        if os.path.isfile(origin_path):
            with open(origin_path, "r", encoding="utf-8", errors="ignore") as f:
                origin_excerpt = f.read().strip()[:450]

        sess = self.load_session_state()
        ret = self.retrieve(recent_messages, scan_depth=3, max_items=5, max_chars=700, current_turn=turn_num)
        lessons = self.load_lessons(max_items=3)

        parts: list[str] = [f"<<<B2B_MODE_C_REANCHOR turn={turn_num} reasons={','.join(reasons) or 'manual'}>>>"]
        if origin_excerpt:
            parts.append("[IDENTITY_ORIGIN]\n" + origin_excerpt)
        if sess.get("active_thread") or sess.get("mode") != "default":
            at = sess.get("active_thread") or {}
            parts.append(
                f"[SESSION_STATE] mode={sess.get('mode', 'default')} "
                f"topic={at.get('topic', 'none')} anchor={at.get('anchor_summary', '')}"
            )
        all_facts = ret["items"] + ret["expanded_1hop"]
        if all_facts:
            flines = [
                f"- {f['subject']}.{f['predicate']} = {f['value']}"
                + (" [NEEDS_REVIEW]" if f.get("needs_review") else "")
                for f in all_facts
            ]
            parts.append("[ACTIVE_CONFIRMED_FACTS]\n" + "\n".join(flines))
        if lessons:
            llines = [f"- {l['rule']}" for l in lessons]
            parts.append("[CROSS_TASK_LESSONS]\n" + "\n".join(llines))
        parts.append("<<<END_B2B_MODE_C_REANCHOR>>>")

        anchor_text = "\n".join(parts)
        if len(anchor_text) > max_chars:
            anchor_text = anchor_text[: max_chars - 30] + "\n<<<END_B2B_MODE_C_REANCHOR>>>"

        return {
            "triggered": triggered,
            "reasons": reasons,
            "turn_num": turn_num,
            "retrieved_count": len(all_facts),
            "lessons_count": len(lessons),
            "anchor_chars": len(anchor_text),
            "anchor_text": anchor_text,
        }


def get_memory_backend(project_root: str) -> MemoryBackend:
    """Return active Mode C memory backend (Lite stdlib default; Heavy adapters fall back gracefully)."""
    return StdlibMemoryBackend(project_root)
