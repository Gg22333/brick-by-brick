## Summary

Describe the problem and the smallest change that fixes it.

## Change Type

- [ ] Bug fix
- [ ] Documentation / website
- [ ] Runtime, protocol, or integration change
- [ ] CI, release, or governance

## Hard Gates (all required)

- [ ] `PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning -m unittest discover -s tests -v` passes (38 tests on the current baseline)
- [ ] `PYTHONDONTWRITEBYTECODE=1 python3 scripts/self_test.py` passes
- [ ] `PYTHONDONTWRITEBYTECODE=1 python3 scripts/pre_end_check.py .` passes
- [ ] `PYTHONDONTWRITEBYTECODE=1 python3 examples/demo_crash_vs_b2b.py` exits `0` and shows the documented case-study output

## Zero-Dependency Check

- [ ] No third-party Python packages were added to `runtime/`, `scripts/`, `integrations/`, or `tests/`
- [ ] `docs/` remains plain HTML/CSS/JS with no npm build chain or external runtime framework
- [ ] No runtime control files (`.b2b/`, `.b2b.lock`, `*_ckpt_latest.zip`, `__pycache__/`, `*.pyc`) are committed

## Documentation Sync

- [ ] Subcommands, MCP tool names, Hook behavior, version, and test counts in docs/site/CI match the code
- [ ] `README.md` and `README.zh-CN.md` stay in sync when user-facing facts change
- [ ] `CHANGELOG.md` updated for user-facing changes

