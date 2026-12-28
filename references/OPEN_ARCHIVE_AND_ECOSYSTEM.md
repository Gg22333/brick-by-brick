# Open Archive Protocol, Multi-Host Adapters, Replay & Recipes (`v3.0.0`)

`brick-by-brick v3.0.0` completes the ecosystem layer while keeping the core 100% Python 3 stdlib + Markdown with zero mandatory dependencies.

## 1. Cross-Tool Open Archive Protocol (`runtime/open_archive.py`)

- **Schema**: `b2b-open-archive-3.0` (`b2b_archive_manifest.json` inside `.b2b-archive.zip`).
- **What Is Captured**: `B2B_ORIGIN.md`, `B2B_STATE.md`, `AGENTS.md`, `.b2b/` (plan, hash-chained `events.jsonl`, Mode C `facts.jsonl` / `aliases.json` / `lessons.md` / `session_state.json`, `profile.json`), git metadata (`head_sha`/`branch`), completed/pending bricks, pending external actions, and `next_bounded_action`.
- **Security**:
  - Automatically skips `.env*`, `*.key`, `*.pem`, lock files, and volatile SQLite files (`runtime.db*`).
  - Redacts secrets in portable text/JSON files when `redact=True` (without mutating hash-checked `B2B_ORIGIN.md` or `events.jsonl`).
  - Fails closed on CRC errors, Zip-Slip traversal, manifest SHA-256 mismatch, or ledger hash-chain corruption during `import_open_archive`.

```bash
python3 runtime/b2b_runtime.py archive-export --root . --output handoff.b2b-archive.zip --source-host claude_code
python3 runtime/b2b_runtime.py archive-import --archive handoff.b2b-archive.zip --root /path/to/host_b --target-host gemini_cli
```

## 2. Multi-Host Adapter Generator (`runtime/host_adapters.py`)

Generates thin, idempotent instruction/config files bounded by `<!-- B2B:HOST_ADAPTER:START/END -->` so user custom rules are preserved:

- `agents_md` → `AGENTS.md`
- `claude_code` → `CLAUDE.md` + `.claude/settings.json` (`PreToolUse` hook)
- `cursor` → `.cursor/rules/brick-by-brick.mdc`
- `gemini_cli` → `GEMINI.md`
- `codex_cli` → `CODEX.md`
- `copilot` → `.github/copilot-instructions.md`

```bash
python3 runtime/b2b_runtime.py emit-hosts --root . --hosts all --profile standard
```

## 3. Offline Deterministic Replay (`runtime/replay_engine.py`)

Replays `.b2b/events.jsonl` purely offline (zero LLM calls) up to any `seq`, compares reconstructed brick states against the live SQLite projection, and writes `.b2b/REPLAY_REPORT.md`:

```bash
python3 runtime/b2b_runtime.py replay --root . --write-report
```

## 4. Scenario Recipes Library (`runtime/recipes.py`)

5 built-in recipes with tuned `profile`, `gate_policy`, `budget`, and starter DAG `bricks`:
1. `large_refactor` (`pro`)
2. `batch_io_etl` (`standard`)
3. `long_research_report` (`standard`)
4. `fullstack_webapp_release` (`pro`)
5. `course_study_pack` (`lite`)

```bash
python3 runtime/b2b_runtime.py recipe-list
python3 runtime/b2b_runtime.py recipe-apply --root . --recipe fullstack_webapp_release
```

## 5. 60-Second End-to-End Quickstart

```bash
python3 -B examples/quickstart_60s.py
```
