# Modular Lite / Standard / Pro Profiles Reference (`v2.7.0`)

`brick-by-brick` follows **Zero-Dependency Lite Core + Pluggable Heavy Backends with Automatic Graceful Fallback**.

## Profiles (`.b2b/config.json`)
Select a preset via `b2b_runtime.py init --profile lite|standard|pro` (or `adopt --profile ...`), or override individual modules in `.b2b/config.json`:

| Module | `lite` (Zero-Dep Default) | `standard` | `pro` (Heavy Opt-In w/ Fallback) |
|---|---|---|---|
| `track` | `markdown_core` | `dual_track_mcp` | `dual_track_mcp_hooks` |
| `memory_backend` | `stdlib_bm25` | `stdlib_bm25` | `vector_or_graph_with_fallback` |
| `verifier_mode` | `stdlib_rules` | `stdlib_plus_external` | `stdlib_plus_external` |
| `lease_backend` | `local_file` | `local_file` | `distributed_or_local` |
| `snapshot_backend` | `zip_checkpoint` | `git_worktree_or_zip` | `git_worktree_or_zip` |
| `redaction_hook` | `stdlib_regex` | `stdlib_regex` | `external_or_regex` |
| `routing_advisor` | `static_rules` | `static_rules` | `telemetry_or_static` |

## Graceful Fallback Guarantee
When `load_profile_config(project_root)` runs, any Heavy module whose optional binary or Python package is missing automatically falls back to its built-in Lite counterpart and records the reason in `fallbacks` without blocking execution.
