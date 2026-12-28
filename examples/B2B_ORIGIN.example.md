# B2B_ORIGIN (Read-Only Origin Index Pack)

- PROJECT: Data Structures Offline Study Hub (v2.0)
- FINAL_DELIVERABLE: ds-study-hub-v2.0.zip

## IMMUTABLE_ANCHORS (max 5 lines; never mutate)

- ENTRY_MAP: Single self-contained index.html + assets/js/data.js (zero external CDN links)
- RUNTIME_RULES: Pure offline file:// compatible; zero fetch() calls; mobile & desktop responsive
- NAMING: C++17 struct Node { int data; Node* next; };
- ISOLATION: Never place B2B_ORIGIN.md, B2B_STATE.md, or .b2b.lock inside release/

## SENTINEL_REGISTRY

- T01: [B2B:T01:START] .. [B2B:T01:END] (Core HTML/CSS shell & offline router)
- T02: [B2B:T02:START] .. [B2B:T02:END] (Chapters 1-3 data payload)
- T03: [B2B:T03:START] .. [B2B:T03:END] (Chapters 4-6 data payload + quiz engine)
- T04: [B2B:T04:START] .. [B2B:T04:END] (Final verification & ds-study-hub-v2.0.zip)
- RECALL: [B2B:RECALL:ORIGIN]

## STOP_CONDITIONS (max 4 lines; hard-stop triggers)

- Halt immediately if ORIGIN_SHA256 mismatches B2B_ORIGIN.md
- Halt if .b2b.lock exists at brick start (dirty state)
- Halt if any external CDN or fetch() call is introduced
