# Contributing to `brick-by-brick`

Thank you for helping harden `brick-by-brick`! This project is a durable execution kernel for long multi-turn LLM workflows, so every change must preserve safety, determinism, and zero-dependency portability.

## Design Principles

1. **Zero third-party dependencies**: code in `runtime/`, `scripts/`, `integrations/`, and `tests/` must use the Python 3.10+ standard library only and behave identically on Linux, macOS, and Windows. The static site in `docs/` must remain plain HTML/CSS/JS with no npm build chain or external runtime framework.
2. **Never trade safety for lightness**: do not weaken `MANDATORY VISIBLE OUTPUTS`, `B2B_ORIGIN.md` immutability, `.b2b.lock` dirty-state locking, hash-chain verification, Fail-Closed recovery, or the Evidence Triple.
3. **Keep `SKILL.md` concise**: avoid instruction dilution. Every line in `SKILL.md` should be an actionable constraint.
4. **Update facts together**: any change to a CLI subcommand, MCP tool, Hook exit behavior, test count, version, or schema must be reflected in `README.md`, `README.zh-CN.md`, `docs/`, CI, and examples.

## Before Opening a Pull Request

Run all four checks locally and confirm every command exits with `0`:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 python3 scripts/self_test.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/pre_end_check.py .
PYTHONDONTWRITEBYTECODE=1 python3 examples/demo_crash_vs_b2b.py
```

The current baseline is **38 unit tests**. On Windows, use `python` instead of `python3` and set `PYTHONDONTWRITEBYTECODE=1` in your shell.

## Pull Request Checklist

- [ ] All 38 unit tests pass with `-W error::ResourceWarning`
- [ ] `scripts/self_test.py` passes (all 5 Heavy Armor scripts verified)
- [ ] `scripts/pre_end_check.py .` passes with zero leaks, zero UTF-8/syntax errors, and no broken relative Markdown links
- [ ] `examples/demo_crash_vs_b2b.py` reproduces the documented case-study output
- [ ] No runtime control files (`.b2b/`, `.b2b.lock`, `*_ckpt_latest.zip`, `__pycache__/`, `*.pyc`) are committed
- [ ] `README.md`, `README.zh-CN.md`, `docs/`, workflows, and `CHANGELOG.md` are in sync with the code

## Security and Conduct

- Report vulnerabilities privately as described in [`SECURITY.md`](SECURITY.md).
- Participation is governed by [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
- Bugs and feature requests: [GitHub Issues](https://github.com/Gg22333/brick-by-brick/issues).

## Commit and PR Scope

Keep each pull request focused. Explain the failure mode being fixed, the smallest change that fixes it, the commands you ran, and any compatibility impact on Track A, Track B, or integrations.

