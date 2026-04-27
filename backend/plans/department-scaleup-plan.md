# Department Scale-up Implementation Plan

## Goal Description

Transform the first OpenTower template pack into a production-grade multi-department agentic company seed with deep role coverage, coordination governance, upgrade paths, and executable workflow mappings. Each department (game, finance, drama) must contain at least 8 roles and at least 8 mapped skills, with CLI visibility and test-backed integrity. This plan is about the current template pack, not the long-term product boundary.

## Acceptance Criteria

- AC-1: Each department has 8+ roles with clear ownership boundaries in `org/company.yaml`.
  - Positive Tests (expected to PASS):
    - Parsed config shows `len(department.agents) >= 8` for `game`, `finance`, and `drama`.
  - Negative Tests (expected to FAIL):
    - Removing one role from any department breaks role-count test.

- AC-2: Each department has 8+ workflow skills in `org/skills.yaml` and matching `agent_runtime/skills/<skill-id>/SKILL.md` entries.
  - Positive Tests (expected to PASS):
    - Skill counts per department are >= 8 and all skill IDs map to commands.
  - Negative Tests (expected to FAIL):
    - Missing skill definition for mapped ID triggers test failure.

- AC-3: Coordination topology and escalation workflow are documented in dedicated docs.
  - Positive Tests (expected to PASS):
    - `agent_runtime/docs/agent-coordination-map.md` and `agent_runtime/docs/agent-upgrade-path.md` exist and contain department references.
  - Negative Tests (expected to FAIL):
    - Removing either document breaks documentation existence test.

- AC-4: CLI exposes expanded structure and workflow mapping.
  - Positive Tests (expected to PASS):
    - `opentower agents --department <dept>` returns expanded department role list.
    - `opentower workflow --department <dept>` returns phase + handoff chain details.
  - Negative Tests (expected to FAIL):
    - Unknown department triggers controlled error path.

- AC-5: Dispatch logs include agentic workflow metadata.
  - Positive Tests (expected to PASS):
    - Dispatch output JSON includes `phase`, `handoff_chain`, `escalation_path`, `acceptance_checks`.
  - Negative Tests (expected to FAIL):
    - Missing metadata in skill config causes dispatch validation failure.

## Path Boundaries

### Upper Bound (Maximum Scope)
- HQ governance layer + 27 department agents + 24+ skill mappings + workflow docs + CLI workflow commands + comprehensive tests.

### Lower Bound (Minimum Scope)
- 8+ roles and 8+ skills per department, coordination docs, and CLI/test updates.

### Allowed Choices
- Can use:
  - YAML for organization/skills source of truth
  - Markdown for agent and workflow documentation
  - Python argparse runtime
  - Existing humanize wrappers
- Cannot use:
  - GUI workflows
  - external service dependencies

## Feasibility Hints and Suggestions

- Keep role and skill ownership in YAML and derive behavior from config.
- Use phase-based workflow metadata to keep dispatch explainable.
- Keep docs synchronized: roster, coordination map, and upgrade path.

## Dependencies and Sequence

### Milestones
1. Milestone 1: Planning and design baseline
   - Finalize role matrix and workflow graph
   - Validate plan via humanize skill
2. Milestone 2: Structure expansion
   - Expand `org/company.yaml` and `org/skills.yaml`
   - Generate agent and skill files
3. Milestone 3: Runtime and tests
   - Upgrade CLI/engine to config-driven workflow views
   - Add/adjust tests for structural integrity
4. Milestone 4: Verification and delivery
   - Run tests and selected CLI commands
   - Summarize architecture and usage

## Task Breakdown

| Task ID | Description | Tag | Owner | Depends On |
|---|---|---|---|---|
| T1 | Define expanded role and skill architecture | analyze | codex | - |
| T2 | Rewrite company and skill YAML schemas | coding | claude | T1 |
| T3 | Add 30+ agent definition files | coding | claude | T2 |
| T4 | Add 24 skill workflow folders and docs | coding | claude | T2 |
| T5 | Implement CLI workflow command and config-driven role listing | coding | claude | T2 |
| T6 | Add coordination/upgrading workflow docs | coding | claude | T1 |
| T7 | Add structural and dispatch metadata tests | coding | claude | T5 |
| T8 | Run tests and CLI verification | coding | claude | T7 |

## Claude-Codex Deliberation

- Keep role and skill data externalized to avoid hardcoded branching.
- Preserve existing command compatibility while adding new workflow command.
- Ensure every skill has explicit handoff chain and escalation path.

## Pending User Decisions

- Whether to expand beyond 8 skills per department in the next iteration.
- Whether to enable mandatory RLCR on every dispatch cycle.

## Implementation Notes

- Keep generated text concise but operationally specific.
- Avoid embedding plan terms in runtime constants.
- Maintain backwards compatibility for existing `dispatch` usage.
