# RLCR Minimal Architecture Refactor Plan

## Goal Description

Refactor the shared dispatch/runtime loading path into a dedicated service module so `api_server.py` no longer imports private helpers from `cli.py`, while preserving all existing CLI and API behavior.

This is intentionally a minimal architecture refactor:

- move shared runtime-loading and dispatch-execution orchestration behind a stable module boundary
- keep command-line UX, JSON API payloads, and runtime semantics unchanged
- avoid unrelated rewrites of the collaboration kernel, workflow executor, or company builder

## Acceptance Criteria

- AC-1: A dedicated shared service module owns repository config loading, materialized company runtime loading, skill lookup, and dispatch-plus-optional-execute orchestration.
  - Positive Tests (expected to PASS):
    - API code can call the shared module without importing private functions from `cli.py`.
    - CLI code can use the same shared module for dispatch-related flows.
  - Negative Tests (expected to FAIL):
    - `api_server.py` still imports `_load_dispatch_runtime`, `_load_repo_configs`, or `_skill_config` from `cli.py`.

- AC-2: The dispatch execution contract remains behaviorally compatible for existing CLI/API flows.
  - Positive Tests (expected to PASS):
    - CLI `dispatch --execute` still writes the same execution file paths and prints the same essential metadata.
    - API `/dispatch` still returns the same high-level response fields for dispatch and execution.
  - Negative Tests (expected to FAIL):
    - Dispatch responses lose `run_id`, `phase`, `handoff_chain`, or execution artifact paths.

- AC-3: The refactor introduces focused regression coverage for the shared service boundary.
  - Positive Tests (expected to PASS):
    - New or updated tests exercise the extracted service path and prove API behavior remains intact.
  - Negative Tests (expected to FAIL):
    - The change relies only on manual verification with no automated regression around the new boundary.

- AC-4: The repository remains green on targeted regression tests relevant to the refactor.
  - Positive Tests (expected to PASS):
    - Targeted pytest coverage for CLI/API/runtime-loading passes after the change.
  - Negative Tests (expected to FAIL):
    - The shared module breaks existing CLI startup, dispatch, or API dispatch tests.

## Path Boundaries

### Upper Bound (Maximum Scope)

- Add one new service module plus small, surgical updates in `cli.py`, `api_server.py`, and tests.
- Use small helper dataclasses if they materially simplify the interface.

### Lower Bound (Minimum Scope)

- Extract only the runtime/config loading and dispatch-orchestration code that is currently shared awkwardly between CLI and API.
- Leave recovery/replay logic in `cli.py` unless a tiny extraction is clearly lower risk.

### Allowed Choices

- Can use:
  - one new module under `runtime/opentower_cli/`
  - dataclasses or typed tuples for returned runtime context
  - targeted regression tests in `tests/`
- Cannot use:
  - broad renames across the whole codebase
  - behavior changes to workflow execution output format
  - large-scale kernel decomposition in this pass
  - removal of existing features or commands

## Dependencies and Sequence

### Milestones

1. Establish the shared boundary.
   - Identify the minimal helper set that both CLI and API need.
   - Move that logic into a new service module with stable names.

2. Rewire call sites.
   - Update `api_server.py` to stop importing private CLI helpers.
   - Update `cli.py` to use the new shared functions where it improves consistency without broad churn.

3. Validate and lock behavior.
   - Add or update focused tests for the extracted boundary.
   - Run targeted pytest coverage and only broaden scope if a regression requires it.

## Implementation Notes

- Preserve existing response shapes and printed output as much as possible.
- Prefer extraction and thin wrappers over renaming everything.
- Keep the refactor easy to review: small diff, explicit boundary, no hidden behavior change.
