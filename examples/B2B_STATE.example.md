# B2B_STATE

- ENV: mode=A; guard_tier=heavy; python=3.10+stdlib; volatile-sandbox (OS temp + CWD rolling state/ckpt)
- POINTERS: COMMITTED=T02 | ACTIVE=T03 | STATE=blocked
- ORIGIN_SHA256: 04db86e38fb2
- BASELINE_FINGERPRINT: files=2; sha256=9a7c2e14f0b3
- PENDING_INPUTS: T03: chapters_4_6.pdf

## GLOBAL_ANCHORS (max 8 lines; overwrite-only)

- THEME: Light/dark toggle via CSS variables in index.html

## DEAD_ENDS (max 3 lines; evidence-backed)

- Inline script missing closing tag in T02 -> pre_end_check.py exit 1 -> always run pre_end_check before END

## BLOCKER (only when STATE=blocked)

- Task: T03 | Type: hard_blocker | Detail: chapters_4_6.pdf not yet uploaded | Options: retry after upload / bypass to T04 / skip

## QUEUE

- [DONE] T01 | release/index.html (shell)
- [DONE] T02 [CKPT] | release/assets/js/data.js (Ch1-3)
- [BLOCKED] T03 | deps:T02 | [B2B:T03:START] .. [B2B:T03:END] | Summary: Ch4-6 payload -> Next: [B2B:T04:START]
- [TODO] T04 | deps:T01,T02,T03 | [B2B:T04:START] .. [B2B:T04:END] | Summary: Final audit & pack -> Next: DONE
