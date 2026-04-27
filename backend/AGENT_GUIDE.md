# OpenTower -- Multi-Domain Agentic Company (CLI)

## Operating model

OpenTower runs three divisions with shared HQ governance:
- game
- finance
- drama

## Source of truth

- Organization: `org/company.yaml`
- Skill mapping: `org/skills.yaml`
- Agent definitions: `agent_runtime/agents/*.md`
- Workflow docs: `agent_runtime/docs/*.md`
- CLI entrypoint from repo root: `python -m opentower_cli ...`
- Runtime refuses inconsistent configs when agent, skill, or doc mappings drift

## Collaboration protocol

1. Clarify objective and constraints.
2. Select workflow skill by division and phase.
3. Execute dispatch with explicit handoff and escalation chain.
4. Validate outputs with quality checks.
5. Feed telemetry/attribution into the next iteration.

## References

@agent_runtime/docs/directory-structure.md
@agent_runtime/docs/skills-reference.md
@agent_runtime/docs/agent-coordination-map.md
@agent_runtime/docs/agent-upgrade-path.md
@agent_runtime/docs/agentic-workflow-playbook.md
