# OpenTower Skills/Tools Remaining RLCR Plan

## Goal Description

Complete the remaining `skills/tools` mainline work so OpenTower moves from a tooling-governance prototype to an operator-usable, reviewable runtime path.

The remaining work should preserve the existing company-generation and RLCR infrastructure while closing the highest-value gaps that still prevent the chain from feeling complete:

- operator-facing tooling inspection is still too implicit
- `tool_gates` exist but are not yet a first-class operator surface
- tooling remediation can recommend changes but does not yet provide a clean governed path back into runtime policy
- execution-time tooling still resolves availability only instead of producing live tool-call results

This plan intentionally sequences the work from lowest-risk control-plane improvements to higher-risk execution-path changes, so each RLCR round leaves the repository in a reviewable and operationally useful state.

## Acceptance Criteria

- AC-1: Materialized company runtimes expose a first-class tooling inspection surface through shared runtime services, CLI, and API.
  - Positive Tests (expected to PASS):
    - Operators can inspect `tool_catalog`, `tool_gates`, `tool_bindings`, `tool_readiness`, and a resolver preview for a materialized company.
    - Operators can scope the inspection to a single `skill_id` and see the associated `tool_gate` and `tool_policy`.
  - Negative Tests (expected to FAIL):
    - Tooling inspection requires digging through raw files with no supported CLI or API route.
    - A skill-scoped inspection loses the associated `tool_gate` / resolver context.

- AC-2: Tool-gate policy is treated as authoritative runtime metadata rather than an internal builder detail.
  - Positive Tests (expected to PASS):
    - Generated skills carry stable `tool_gate_id` and `tool_policy` metadata that remains aligned with `tool_gates`.
    - Runtime inspection reports policy-driven resolution status using the same resolver rules as execution-time brokering.
  - Negative Tests (expected to FAIL):
    - `tool_gates` drift from skill runtime policy without validation failure.
    - Operator inspection cannot explain why a tool is allowed, degraded, or blocked.

- AC-3: Governed tooling remediation has a clear write-back path into runtime policy and catalog state.
  - Positive Tests (expected to PASS):
    - Rebind / replace / strategy-switch recommendations can be inspected with enough structured data to support a governed follow-up action.
    - Reorg or governance flows can reference tooling policy state without reconstructing it ad hoc from unrelated records.
  - Negative Tests (expected to FAIL):
    - Tooling remediation remains recommendation-only with no clean bridge back to runtime policy changes.

- AC-4: Execution-time tooling evolves from “availability-only resolution” toward real tool-result registration without breaking existing safety controls.
  - Positive Tests (expected to PASS):
    - Live tool execution, when enabled for a supported tool family, records structured tool outputs and validation artifacts under the existing kernel lineage model.
    - Budget, policy, and readiness gates still block or degrade unsupported live execution paths.
  - Negative Tests (expected to FAIL):
    - Live execution bypasses readiness / quota / policy checks.
    - Tool outputs are produced without corresponding authoritative records or artifacts.

- AC-5: The remaining slices land with targeted regression coverage and stay compatible with the current RLCR workflow.
  - Positive Tests (expected to PASS):
    - Added or updated tests cover CLI/API/runtime-service behavior for new tooling surfaces.
    - Each landed slice can be validated with targeted pytest from WSL.
  - Negative Tests (expected to FAIL):
    - Remaining work is merged with only manual verification.
    - New tooling paths break existing runtime dispatch or inspection flows.

## Path Boundaries

### Upper Bound (Maximum Scope)

- Add focused control-plane surfaces and governed policy plumbing for tooling.
- Add a narrowly-scoped live execution adapter only for already-modeled tool families.
- Reuse existing kernel records, artifacts, budgets, incidents, and reorg proposal flows.

### Lower Bound (Minimum Scope)

- Finish operator-facing inspection and policy alignment first.
- Do not attempt a broad plugin/runtime marketplace rewrite in this pass.
- Do not replace the existing broker / resolver / registry abstractions.

### Allowed Choices

- Can use:
  - new shared runtime-service helpers
  - small CLI and API additions
  - additional runtime metadata files under existing materialized company roots
  - targeted tests in existing runtime/CLI/API suites
- Cannot use:
  - broad rewrites of the collaboration kernel
  - breaking changes to current dispatch, replay, or review behavior
  - bypassing existing budget or governance controls
  - hidden state mutation outside authoritative records or materialized runtime files

## Feasibility Hints and Suggestions

- Treat the remaining work as four slices instead of one large rewrite:
  - inspect
  - govern
  - execute
  - remediate
- Keep `tool_gates` and `tool_policy` as the stable bridge between builder-time decisions and runtime behavior.
- Prefer shared runtime-service helpers over duplicating tooling inspection logic in CLI and API handlers.
- When adding live execution, start with the smallest supported family of tools and keep the fallback path as broker-only resolution.

## Dependencies and Sequence

### Milestones

1. Tooling inspection surface
   - Add shared runtime-service helpers for tooling inspection.
   - Expose them through CLI and API.
   - Ensure skill-scoped inspection shows `tool_gate`, `tool_policy`, registry rows, and resolver preview.

2. Governed policy bridge
   - Connect remediation and operator inspection more explicitly to authoritative runtime policy state.
   - Make policy write-back paths reviewable and traceable.

3. Live execution slice
   - Add a minimal real tool execution path behind existing readiness and budget controls.
   - Register tool outputs and validation artifacts through the collaboration kernel.

4. Remediation closeout
   - Make rebind / replace / strategy-switch follow-up changes operationally actionable.
   - Tighten tests around failure, degraded, and recovery paths.

## Task Breakdown

| Task | AC | Status | Type | Owner |
| --- | --- | --- | --- | --- |
| Add tooling inspection service surface | AC-1, AC-2 | completed | coding | Codex |
| Expose tooling inspection via CLI and API | AC-1, AC-5 | completed | coding | Codex |
| Bridge remediation state back to runtime policy | AC-3, AC-5 | completed | coding | Codex |
| Add minimal live tool execution path | AC-4, AC-5 | completed | coding | Codex |
| Tighten remaining targeted regression coverage | AC-5 | completed | coding | Codex |

## Claude-Codex Deliberation

- The current codebase already has the right abstractions for catalog, registry, resolver, broker, and remediation.
- The biggest remaining gap is not data modeling; it is that operators still lack a first-class inspect surface, and live execution is not yet connected.
- Therefore the safest next RLCR round is to land the inspect surface first, because it improves operator value immediately and reduces ambiguity for later execution-path work.

## Pending User Decisions

- Whether the first live tool execution slice should target local workspace tools only, or also include selected network-backed tools.
- Whether governed policy write-back should be exposed first as CLI/API-only operations or also through higher-level reorg helpers in the same round.

## Implementation Notes

- Code should not embed plan labels such as `AC-1` into runtime behavior.
- Keep new CLI/API surfaces JSON-first and stable.
- Reuse existing `tool_registry`, `tool_resolver`, and `tool_broker` semantics instead of inventing a second policy model.
- Prefer WSL-based targeted pytest for validation in this repository, because Windows-local Python currently lacks `pytest`.
