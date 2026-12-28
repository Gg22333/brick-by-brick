# Mode B (Chat-Only) Execution & Active Origin Recall Example

When no writable filesystem exists, `brick-by-brick` issues `B2B_ORIGIN` once at Phase 1 for the user to save externally, keeps every turn clean, and proactively emits `[B2B:RECALL:ORIGIN]` when hitting any of the 5 recall triggers.

## Turn N (Normal Brick Output)

```text
[B2B:T02:START]

### Chapter 2: Linked Lists (Draft)
... (only the clean content for T02; no re-printing of T01, no scratch derivations) ...

- Evidence Triple:
  - target_path: Mode-B/Section-Ch02
  - check_cmd: static-only (heading hierarchy, C++17 code fence syntax, 3 worked examples)
  - observed_result: 3/3 examples complete, 0 broken code fences, ~1,450 chars

COMMITTED=T02 | ACTIVE=T03 | STATE=ready | ORIGIN=SAVED | NEXT=[B2B:T03:START]
[B2B:T02:END]
```

## Proactive Active Origin Recall (Tier 3: Chat-Only)

When reaching a `[CKPT]` milestone (every 3-4 bricks) or suspecting chat compaction, the agent stops before writing and asks for the saved origin pack:

```text
[B2B:RECALL:ORIGIN]
Reached periodic calibration / suspected chat compaction before T04.
Please paste back your saved `B2B_ORIGIN` block so I can run the 3-line Drift Audit before continuing T04.
```

## Standalone State Handoff Block (Emitted Only on Checkpoint / Session Switch)

```markdown
# B2B_STATE (Mode B Handoff)

- ENV: mode=B; guard_tier=light; chat-only (no filesystem)
- POINTERS: COMMITTED=T03 | ACTIVE=T04 | STATE=ready
- ORIGIN_SHA256: MODE_B_SAVED
- BASELINE_FINGERPRINT: NONE
- PENDING_INPUTS: NONE

## GLOBAL_ANCHORS

- NAMING: Node struct uses `int data; Node* next;`

## DEAD_ENDS

- NONE

## QUEUE

- [DONE] T01 | Ch01 Arrays & Complexity
- [DONE] T02 | Ch02 Linked Lists
- [DONE] T03 | Ch03 Stacks & Queues
- [ACTIVE] T04 | deps:T02 | [B2B:T04:START] .. [B2B:T04:END] | Summary: Ch04 Trees -> Next: [B2B:T05:START]
```
