# OpenTower

[中文说明](README_CN.md)

OpenTower is not a hard-coded "game + finance + drama" virtual-company demo. It is a platform that can generate and run a CLI-centered multi-agent company from a business brief.

Externally, the product story is "describe the company you need and generate it." Internally, it is a platform for generating, instantiating, operating, inspecting, and governing agent companies. The game, finance, and drama stacks currently included in this repository are the first three high-detail company templates, not the product boundary.

Run commands from the repository root. The source tree supports `python -m opentower_cli ...` directly, and you can optionally install the package in editable mode for tests and script entrypoints.

## Repository Position

Treat this repository as a standalone checkout. The direct-run shim under `opentower_cli/` is pinned to this repository's own `runtime/opentower_cli` so local commands and tests do not accidentally import a sibling checkout or an older installed package.

Generated operator state stays under `production/`, while transient checkpoints, collaboration-kernel state, memories, transcripts, and local scratch directories are ignored so runtime residue does not dominate `git status`.

## Current Template Pack

- Game template with production, systems, economy, QA, and telemetry roles
- Finance template with research, portfolio, risk, compliance, and execution roles
- Drama template with story, production, editing, growth, and audience roles
- HQ governance layer for escalation, coordination, and strategic alignment

These are the most mature platform-fixed templates in the repository. Generated company instances select a family, match references, adapt skills, and run in isolated runtime roots instead of sharing one repo-global demo.

## Recommended Reading

- Product introduction (Chinese): [docs/project-introduction-zh.md](docs/project-introduction-zh.md)
- Skills/tools implementation plan (Chinese): [plans/opentower-company-generation-skills-tools-plan.md](plans/opentower-company-generation-skills-tools-plan.md)
- Skills/tools + RLCR workflow (Chinese): [plans/opentower-skills-tools-rlcr-workflow.md](plans/opentower-skills-tools-rlcr-workflow.md)
- Outcome concept (Chinese): [docs/opentower-outcome-concept-zh.md](docs/opentower-outcome-concept-zh.md)

## Included

- Platform-fixed agent seed definitions under `agent_runtime/agents`
- Platform-fixed skill workflow seeds under `agent_runtime/skills`
- Reference organization and skill seeds in `org/company.yaml` and `org/skills.yaml`
- Coordination and upgrade docs under `agent_runtime/docs`
- CLI runtime for architecture discovery, company generation and instantiation, workflow dispatch, interactive console, JSON API serving, and Humanize wrappers
- Integrity checks for agent files, skill files, department coverage, and workflow metadata

## Setup

```bash
python -m pip install -r requirements-dev.txt
# or
python -m pip install -e .[dev]
```

## Interactive Console

`opentower` now starts the interactive console by default when you do not pass a subcommand. `opentower console` still works, and the console remains the fastest way to operate the whole project from one terminal session. It adds a chat-style front door on top of the existing CLI, with two modes:

- direct slash commands such as `/workflow --department game` or `/dispatch ...`
- plain natural-language requests that are routed by the configured provider into one existing CLI command

```bash
# start the console
python -m opentower_cli

# explicit console entry still works
python -m opentower_cli console

# start with company/provider defaults for the session
python -m opentower_cli --company-root companies/demo --provider openai-compatible --model gpt-4o-mini

# one-click Windows launcher
.\opentower-console.bat
```

You can also seed repo-local startup defaults from `.opentower/defaults.txt`:

```text
provider=ollama
company-root=production/companies/demo
```

`company-root` and `company-id` are mutually exclusive in that file. Relative `company-root` values are resolved from the repository root.

Inside the console:

```text
/commands
/show dispatch
/workflow --department game
/set company-root companies/demo
/set provider ollama
/set model qwen3:8b
Design a one-button arcade loop and execute the game workflow.
```

Natural-language routing uses the active Anthropic, Ollama, or OpenAI-compatible provider. Direct slash commands still execute the existing CLI commands directly, so you can operate the platform even when you want to avoid router inference.

`opentower-console.bat` / `opentower-console.ps1` prepend this repo's `runtime` directory to `PYTHONPATH` before launch so the console uses the current checkout instead of another installed `opentower_cli` package. They now forward directly into the main CLI entrypoint, so the same startup-default logic applies whether you launch through `opentower`, `python -m opentower_cli`, or the Windows wrapper.

Detailed operator notes live in [docs/platform/interactive-console.md](docs/platform/interactive-console.md).

Provider selection, environment variable names, one-shot overrides, and precedence rules are documented in [docs/platform/provider-configuration.md](docs/platform/provider-configuration.md).

## JSON API

The project also ships a JSON control-plane server for integrations, regression tests, and scripted operators.

```bash
# start the API server from the main CLI
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765

# equivalent direct module entrypoint
python -m opentower_cli.api_server --host 127.0.0.1 --port 8765
```

The API exposes the same lifecycle surfaces used by the runtime regression suite, including discovery, blueprint creation, instantiation, dispatch, inspection, performance, reference operations, reorg control, replay, and resume.

## Feature Surface

- Template and instance generation:
  - `discover-architecture`
  - `create-company`
  - `instantiate-company`
  - `materialize-seed-instance`
- Operation and execution:
  - `console`
  - `dispatch`
  - `review-evidence`
  - `inspect-run`
- Governance and recovery:
  - `governance`
  - `propose-reorg`
  - `approve-reorg`
  - `apply-reorg`
  - `rollback-reorg`
  - `checkpoints`
  - `incidents`
  - `replay-checkpoint`
  - `resume-run`
- Observability and knowledge:
  - `budget`
  - `performance`
  - `memory`
  - `artifacts`
  - `references`
  - `show-reference`
  - `promote-reference`
- Integration and validation:
  - `serve-api`
  - `run-simulations`
  - `show-rollout-gates`
  - `activate-family`

## CLI

```bash
# company hierarchy
python -m opentower_cli hierarchy

# agents in one department
python -m opentower_cli agents --department game

# skills in one department
python -m opentower_cli skills --department finance

# workflow map with summary, handoff, escalation, and checks
python -m opentower_cli workflow --department drama

# interactive terminal front door for all CLI features
python -m opentower_cli console

# start the JSON control-plane API server
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765

# discover the right operating-model family from a brief
python -m opentower_cli discover-architecture --brief-file examples/company-brief.json

# generate a blueprint without instantiating it
python -m opentower_cli create-company --brief-file examples/company-brief.json --dry-run --output production/blueprints/example.json

# materialize an isolated company runtime from a blueprint
python -m opentower_cli instantiate-company --blueprint production/blueprints/example.json

# dispatch one workflow
python -m opentower_cli dispatch --department game --skill game-core-loop-spec --objective "Define loop spec"

# execute the workflow through the configured model provider
python -m opentower_cli dispatch --department game --skill game-core-loop-spec --objective "Define loop spec" --execute

# validate a Humanize plan path pair
python -m opentower_cli humanize-validate-plan --draft plans/department-scaleup-draft.md --plan plans/department-scaleup-plan.md

# check provider readiness
python -m opentower_cli provider-status
```

## Verification

```bash
python -m pytest
python -m opentower_cli hierarchy
python -m opentower_cli workflow --department game
```

## Model Provider Selection And Injection

OpenTower currently supports:

- `anthropic`
- `ollama`
- `openai-compatible`

Accepted aliases:

- `anthropic`: also accepts `claude`
- `ollama`: also accepts `local`
- `openai-compatible`: also accepts `openai`, `compatible`, `openrouter`, `siliconflow`

Provider-backed surfaces:

- natural-language routing inside `console`
- `dispatch --execute`
- `replay-checkpoint --execute`
- `resume-run --execute`
- `provider-status`

Inspection-only surfaces do not need a provider by default:

- `hierarchy`
- `agents`
- `skills`
- `workflow`
- `budget`
- `memory`
- `artifacts`
- `performance`
- `references`
- `inspect-run`
- `checkpoints`
- `incidents`

Environment-driven example:

```powershell
$env:OPENTOWER_MODEL_PROVIDER = "openai-compatible"
$env:OPENAI_API_KEY = "your_key"
$env:OPENTOWER_OPENAI_BASE_URL = "https://api.openai.com/v1"
$env:OPENTOWER_OPENAI_MODEL = "gpt-4o-mini"
python -m opentower_cli provider-status
```

One-shot override example:

```powershell
python -m opentower_cli dispatch `
  --department game `
  --skill game-core-loop-spec `
  --objective "Design a one-button arcade loop" `
  --execute `
  --provider anthropic `
  --model claude-sonnet-4-20250514 `
  --api-key your_key
```

Console session injection example:

```text
/set provider ollama
/set model qwen3:8b
/set api-base-url http://localhost:11434
/defaults
```

Detailed environment variables and precedence rules live in [docs/platform/provider-configuration.md](docs/platform/provider-configuration.md).

## Execution Output

When `--execute` is used, OpenTower will:

- load the configured skill and agent definitions
- execute the handoff chain sequentially through the configured model provider
- write the full transcript to `production/session-transcripts/`
- write the final handoff output to `production/session-outputs/`
- append execution metadata back into `production/session-logs/`

Unified examples across departments:

```bash
python -m opentower_cli dispatch --department game --skill game-core-loop-spec --objective "Design a one-button arcade loop" --execute
python -m opentower_cli dispatch --department finance --skill finance-risk-war-room --objective "Run a weekly risk drill for a concentrated portfolio" --execute
python -m opentower_cli dispatch --department drama --skill drama-season-arc --objective "Draft a 12-episode revenge arc with cliffhangers" --execute
```

## Workflow

1. Start with `console` if you want chat-style routing, slash commands, and session defaults in one terminal loop.
2. Pick a department and skill.
3. Review the workflow handoff chain and escalation path.
4. Run `dispatch` with a concrete objective.
5. Review JSON output under `production/session-logs/`.
6. Use the active session record in `production/session-state/active.md` for continuity.

## Notes

- `console` is a thin interaction layer over the existing CLI; routed requests still resolve to one real subcommand.
- Plain text in `console` uses the configured provider, while direct slash commands such as `/dispatch ...` or `/workflow ...` do not require an extra routing step.
- `serve-api` exposes the shipped JSON control plane for scripted integrations and regression coverage.
- `workflow` prints the execution summary, handoff chain, escalation path, and acceptance checks.
- `dispatch` writes structured runtime metadata to `production/session-logs/`.
- CLI startup validates that configured agents, skills, documents, and department mappings are consistent.
