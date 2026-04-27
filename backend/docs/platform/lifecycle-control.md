# Lifecycle Control

## Purpose
Document the shipped operator surfaces for company creation, JSON API serving, inspection, recovery, rollout, and governed runtime control.

## CLI Surfaces
- `python -m opentower_cli console [--company-root <instance_root>] [--provider <name>] [--model <model>]`
- `python -m opentower_cli serve-api [--host <host>] [--port <port>]`
- `python -m opentower_cli discover-architecture --brief-file <brief.json>`
- `python -m opentower_cli create-company --brief-file <brief.json> --dry-run --output <blueprint.json>`
- `python -m opentower_cli instantiate-company --blueprint <blueprint.json> --company-id <company_id> --output-dir <dir>`
- `python -m opentower_cli dispatch --company-root <instance_root> --department <dept> --skill <skill_id> --objective <text> [--execute]`
- `python -m opentower_cli budget --company-root <instance_root>`
- `python -m opentower_cli memory --company-root <instance_root> --layer <working|episodic|semantic|archive>`
- `python -m opentower_cli artifacts --company-root <instance_root> [--artifact-id <artifact_id>]`
- `python -m opentower_cli inspect-run --company-root <instance_root> --run-id <run_id>`
- `python -m opentower_cli checkpoints --company-root <instance_root> [--run-id <run_id>|--checkpoint-id <checkpoint_id>]`
- `python -m opentower_cli incidents --company-root <instance_root> [--run-id <run_id>|--incident-id <incident_id>]`
- `python -m opentower_cli review-evidence --company-root <instance_root> --run-id <run_id> --review-kind <kind> --reviewer <id> --rationale <text> --artifact-id <artifact_id> --approve|--reject`
- `python -m opentower_cli performance --company-root <instance_root> [--workflow-type <phase>] [--agent-id <agent_id>]`
- `python -m opentower_cli references [--level <level>] [--family <family>]`
- `python -m opentower_cli show-reference --reference-id <reference_id>`
- `python -m opentower_cli promote-reference --company-root <instance_root> --level provisional|promoted`
- `python -m opentower_cli propose-reorg ...`
- `python -m opentower_cli approve-reorg ...`
- `python -m opentower_cli apply-reorg ...`
- `python -m opentower_cli rollback-reorg ...`
- `python -m opentower_cli org-history --company-root <instance_root> [--include-proposals]`
- `python -m opentower_cli replay-checkpoint --company-root <instance_root> --checkpoint-id <checkpoint_id> --actor <id> [--execute]`
- `python -m opentower_cli resume-run --company-root <instance_root> --run-id <run_id> --actor <id> [--execute]`
- `python -m opentower_cli run-simulations [--family <family_id>] [--manifest-path <path>]`
- `python -m opentower_cli show-rollout-gates [--family <family_id>] [--manifest-path <path>]`
- `python -m opentower_cli activate-family --family <family_id> [--manifest-path <path>]`

## API Surfaces
- `GET /health`
- `POST /discover-architecture`
- `POST /create-company`
- `POST /instantiate-company`
- `POST /run-simulations`
- `GET /rollout-gates`
- `POST /activate-family`
- `POST /dispatch`
- `GET /runs/<run_id>`
- `GET /memory`
- `GET /budget`
- `GET /artifacts`
- `POST /review-evidence`
- `GET /performance`
- `GET /references`
- `GET /references/<reference_id>`
- `POST /promote-reference`
- `GET /checkpoints`
- `GET /incidents`
- `GET /governance`
- `POST /governance/propose-write`
- `POST /governance/review-write`
- `POST /governance/apply-write`
- `POST /reorg/propose`
- `POST /reorg/review`
- `POST /reorg/apply`
- `POST /reorg/rollback`
- `GET /org-history`
- `POST /replay-checkpoint`
- `POST /resume-run`

## Operator Flow
- Start in `console` when you want one terminal session with slash-command discovery, session defaults, and natural-language routing into existing CLI commands.
- Start in `serve-api` when you want the same control plane over HTTP for test harnesses or scripted integrations.
- Discover a family before blueprint generation.
- Create a blueprint and instantiate an isolated company runtime.
- Dispatch work and inspect the run before treating it as complete.
- Approve the exact required artifact IDs for every required review gate.
- Use performance scorecards as the evidence source for reorg proposals.
- Apply org mutations only through the governed reorg lifecycle.

## Invariants
- Evidence-backed completion is different from raw workflow execution.
- Reorg is the only valid mutation path for org topology.
- Replay and resume must preserve checkpoint provenance rather than silently mutating live state.
- Inspection, performance, and governance must resolve against the materialized company root, not the repo-global demo runtime.
