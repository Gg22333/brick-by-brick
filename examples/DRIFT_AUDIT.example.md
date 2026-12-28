# Active Origin Recall & Drift Audit Example (Trace -> Correct -> Prevent)

Triggered automatically by any of the 5 Active Origin Recall triggers (every 3-4 bricks, suspected compaction, before high-risk actions, before recovery, or on session/model switch).

## Scenario

After automatic chat compaction between `T03` and `T04`, the model's summary loosely paraphrases `offline file:// only; zero fetch()` as "works locally" and attempts to introduce `fetch('./data.json')` in `T04`.

## Audit Command (`heavy` tier)

```bash
python3 scripts/drift_diff.py control/B2B_ORIGIN.md control/B2B_STATE.md
```

## 3-Line Drift Audit Output

```text
ALIGNED: 3/4 IMMUTABLE_ANCHORS intact (ORIGIN_SHA256=2923a8b0c7dd verified)
DRIFT: T04 draft violated RUNTIME_RULES (introduced fetch() after chat compaction)
ACTION: rollback to COMMITTED (T03), restore RUNTIME_RULES from B2B_ORIGIN.md, and log lesson in DEAD_ENDS
```

## Prevention (Recorded in `B2B_STATE.md` -> `DEAD_ENDS`)

```markdown
## DEAD_ENDS (max 3 lines; evidence-backed; NONE if empty)

- Chat compaction after T03 -> paraphrased RUNTIME_RULES and introduced fetch() -> always recall B2B_ORIGIN.md via 3-tier auto-read before T04+
```
