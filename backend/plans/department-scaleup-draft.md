# Department Scale-up Draft

## Context and Problem

OpenTower currently has a lightweight first-template-pack skeleton, but it does not yet reach the depth of a real agentic studio model like the reference project. The current gaps are:
- Too few roles per department.
- Limited skill mapping per department.
- Weakly defined escalation and handoff topology.
- CLI output does not yet expose full workflow coordination context.

## Goal

Upgrade the current template-pack architecture so each department (game, finance, drama) has 8+ distinct roles with clear ownership boundaries, rich skill mapping, explicit coordination graph, and operational upgrade path. The system must remain CLI-first and testable, while the product-level positioning stays "generate the company you need" rather than "ship only these three departments."

## Research and Brainstorm Outcomes

### Architecture Principles
1. Domain decomposition first:
   - Each department should be split into strategy, production, quality, and growth/value tracks.
2. Explicit handoff contracts:
   - Each skill must define handoff chain and output contract.
3. Escalation consistency:
   - Department-level blockers escalate to department lead -> operations-producer -> ceo.
4. Observable execution:
   - Dispatch log should include assigned agents, phase, handoff chain, and escalation path.

### Proposed Role Topology
- HQ: ceo, operations-producer, strategy-architect, workflow-auditor
- Game: 9 roles
- Finance: 9 roles
- Drama: 9 roles

### Proposed Skill Topology
- 8 skills per department (24 total)
- Each skill includes: phase, command, default_agents, handoff_chain, escalation_path, output

### Agentic Workflow Stages
1. Intake
2. Decomposition
3. Specialist Execution
4. QA/Validation
5. Escalation and Decision
6. Publish/Retrospective

## Deliverables

1. Expanded `org/company.yaml` and `org/skills.yaml`
2. 30+ agent definition files under `agent_runtime/agents`
3. Skill expansion under `agent_runtime/skills`
4. Coordination map document
5. Upgrade path document
6. Workflow playbook document
7. CLI runtime update for config-driven roles and workflow view
8. Tests for structure and workflow constraints

## Constraints

- Keep CLI-first mode (no GUI).
- Keep compatibility with existing `dispatch` command.
- Maintain portable humanize command wrappers.
- Do not introduce external service dependencies.
