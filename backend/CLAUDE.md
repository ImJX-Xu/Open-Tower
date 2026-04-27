# OpenTower -- Multi-Domain Agentic Company (CLI)

## Operating model

OpenTower runs three divisions with shared HQ governance:
- game
- finance
- drama

## Source of truth

- Organization: `org/company.yaml`
- Skill mapping: `org/skills.yaml`
- Agent definitions: `.claude/agents/*.md`
- Workflow docs: `.claude/docs/*.md`
- CLI entrypoint from repo root: `python -m opentower_cli ...`
- Runtime refuses inconsistent configs when agent, skill, or doc mappings drift

## Collaboration protocol

1. Clarify objective and constraints.
2. Select workflow skill by division and phase.
3. Execute dispatch with explicit handoff and escalation chain.
4. Validate outputs with quality checks.
5. Feed telemetry/attribution into the next iteration.

## References

@.claude/docs/directory-structure.md
@.claude/docs/skills-reference.md
@.claude/docs/agent-coordination-map.md
@.claude/docs/agent-upgrade-path.md
@.claude/docs/agentic-workflow-playbook.md
