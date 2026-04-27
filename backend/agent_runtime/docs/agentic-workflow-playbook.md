# Agentic Workflow Playbook

## Workflow Stages

1. Discover
2. Design
3. Build
4. Validate
5. Operate
6. Improve

## Stage Contracts

### Discover
- Input: objective + constraints
- Output: scoped brief + hypotheses + invalidation points

### Design
- Input: scoped brief
- Output: executable spec + ownership map + acceptance checks

### Build
- Input: executable spec
- Output: implementation artifacts + handoff bundle

### Validate
- Input: build artifacts
- Output: gate report + blockers + release decision

### Operate
- Input: released artifact
- Output: KPI dashboard + incident handling notes

### Improve
- Input: KPI and incident data
- Output: prioritized iteration backlog

## Humanize Integration

1. Keep draft in `plans/*-draft.md`.
2. Validate plan IO via `opentower humanize-validate-plan`.
3. Use `humanize-setup-rlcr` when strict review loops are required.
4. Use `humanize-gate` to enforce stop-gate checks.
