# Contributing to `brick-by-brick`

Thank you for helping harden `brick-by-brick`! Because this project is an execution kernel for high-stakes, multi-turn LLM workflows, every change must preserve safety, determinism, and zero-dependency portability.

## Design Principles

1. **Zero Third-Party Dependencies**: All scripts in `scripts/` MUST use Python 3 standard library only (`python >= 3.10`) and work identically on Linux, macOS, and Windows.
2. **Never Trade Safety for Lightness**: Do not weaken `MANDATORY VISIBLE OUTPUTS`, `B2B_ORIGIN.md` immutability, `.b2b.lock` dirty-state locking, or the Evidence Triple.
3. **Keep `SKILL.md` Concise**: Avoid instruction dilution—every line in `SKILL.md` should be an actionable constraint, not filler prose.
4. **Update Examples Together**: Any schema change to `B2B_ORIGIN.md` or `B2B_STATE.md` must be reflected in `examples/` and `README.md`.

## Before Opening a Pull Request

Run all three Heavy Armor checks locally and confirm every command exits with `0`:

```bash
python3 scripts/self_test.py
python3 scripts/pre_end_check.py .
python3 scripts/fingerprint_sign.py .
```

## Pull Request Checklist

- [ ] `python3 scripts/self_test.py` passes (all 5 scripts verified)
- [ ] `python3 scripts/pre_end_check.py .` passes with 0 leaks and 0 broken Markdown links
- [ ] `CHANGELOG.md` updated for user-facing changes
- [ ] No runtime control files (`.b2b/`, `.b2b.lock`, `*_ckpt_latest.zip`) committed

## Release Checklist

- [ ] Run the full release gates before tagging: `python3 -W error::ResourceWarning -m unittest discover -s tests -v`, `python3 scripts/self_test.py`, and `python3 scripts/pre_end_check.py .`
- [ ] **Bilingual Release Body (Hard Rule)**: Every new version's GitHub Release body MUST be bilingual — Simplified Chinese first, English after.
- [ ] **Asset Table Consistency (Hard Rule)**: Every `size_bytes` and `SHA-256` in the Release Assets table MUST exactly match the final uploaded Release assets and the same version's `artifacts` entries in `docs/version.json`.
- [ ] **Immutable History (Hard Rule)**: NEVER modify, re-upload, or replace the archives or tags of historical releases.
