# Finalize Summary

## Scope

- Finalized the live probe helper cleanup in `runtime/opentower_cli/tool_broker.py`.
- Extracted `_normalized_allowed_roots(...)` to deduplicate allowed-root normalization.
- Extracted `_run_git_probe_command(...)` to centralize shared git probe subprocess options.
- Kept the change mechanical: helper extraction and repeated-code removal only, with no intended behavior change.

## Validation

- Full test suite:
  `wsl.exe -e bash -lc "cd /mnt/d/Code/opentowerBE && python3 -m pytest -q tests"`
- Result on 2026-04-27: `300 passed, 4 skipped` in `269.20s` (`0:04:29`).

## Outcome

- Branch state was clean before adding this summary file.
- The finalize simplification is ready for closeout.
