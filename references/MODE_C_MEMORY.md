# Mode C: Long-Horizon Same-Identity Conversational Memory (`v2.8.0`)

Load this reference when running multi-turn same-identity chats where there is no upfront task split and anchors emerge gradually.

## 1. Three-Layer Decoupled State
- **Immutable Identity Kernel (`.b2b/B2B_ORIGIN.md`)**: Persona red lines and core behavioral invariants (read-only).
- **Bi-Temporal Fact Ledger (`.b2b/facts.jsonl`)**: Every `CONFIRMED` fact records `valid_from`, `valid_to`, and `superseded_by`. When the user changes preferences, old facts are closed (`SUPERSEDED`) rather than silently overwritten or duplicated, and downstream facts in `derived_from` are automatically flagged `needs_review=True`.
- **Dynamic Session Blackboard & Thread Stack (`.b2b/session_state.json`)**: Fast variables (`mode`, `tone_notes`) plus `push_thread()` / `pop_thread()` so off-topic tangents never pollute the main conversation thread.

## 2. Three-Tier Epistemic Write Gate (Anti-Poisoning)
- `CONFIRMED`: Explicitly stated by the user or verified by tools → persisted as `ACTIVE`.
- `INFERRED`: AI inference → quarantined as `PENDING_CONFIRMATION` until `confirm_fact()` promotes it.
- `HYPOTHETICAL`: Jokes, roleplay, or "what-if" scenarios → **rejected from persistence**.

## 3. Zero-Embedding Associative Retrieval (`StdlibMemoryBackend`)
- Pure Python stdlib **BM25 (CJK + Latin)** + **Entity Alias Map (`.b2b/aliases.json`)** + **ACT-R recency/frequency boost**.
- **SillyTavern Guardrails**: `scan_depth` windowing, `inclusion_group` mutual exclusion, and strict `max_chars` budget.
- **A-MEM Zettelkasten 1-Hop**: Automatically expands bidirectional `links` on matched cards within budget.
- **Abstention**: Returns `abstained=True` with zero items when no active fact clears `min_score`.

## 4. Deterministic Near-End Re-Anchoring & Cross-Task Lessons
- `render_near_end_anchor()` fires deterministically on `turn_num % reanchor_interval == 0`, `correction_detected=True`, or `post_compaction=True`.
- `.b2b/lessons.md` persists verified cross-task lessons in human-editable Markdown.
