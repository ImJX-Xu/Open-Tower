# OpenTower Backend

[中文说明](README_CN.md)

OpenTower is a multi-agent company platform monorepo: the backend provides the Python repository, and the frontend provides the Vite/React/Three visual console.

The current platform includes game, film/TV, and finance companies. Each company instance owns its operator, agents, skills, tools, run events, and output directory.

The product goal is one-click generation and management of your Agent company.

The backend is the Python control plane for company generation, instance runtime state, model access, workflow execution, guarded code tools, live run events, output indexing, and governance records.

The frontend is an operating console. It can display state and request operations, but it must not own model credentials, execute tools directly, or maintain a second business truth.

## Position

OpenTower is not a fixed-industry demo. The built-in game, film/TV, and finance companies are mature reference templates and seed instances used to validate the platform.

The platform goal is to generate and operate isolated agent companies from business briefs. Each real company instance should have its own operator, agents, skills, tools, workflow runs, memories, event logs, and outputs.

## Layout

```text
backend/
├── agent_runtime/              # platform-fixed agent, skill, doc, and rule seeds
├── docs/                       # backend platform documentation
├── org/                        # reference company and skill configuration
├── plans/                      # implementation plans and historical design notes
├── production/companies/       # real company instances
├── runtime/opentower_cli/      # CLI, API server, gateway, executors, runtime core
└── tests/                      # regression tests
```

Generated runtime residue such as logs, memories, transcripts, run events, and local outputs is ignored by default.

## Setup

```bash
python -m pip install -r requirements-dev.txt
# or
python -m pip install -e .[dev]
```

## Start The API

```bash
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765
```

Equivalent direct module entrypoint:

```bash
python -m opentower_cli.api_server --host 127.0.0.1 --port 8765
```

## Interactive Console

```bash
python -m opentower_cli
python -m opentower_cli console
python -m opentower_cli --company-root production/companies/game-company
```

The console supports direct slash commands and plain natural-language requests. Direct slash commands run the underlying CLI command. Natural-language routing uses the active provider from root `auth.json`.

## Model Configuration

The canonical source is the monorepo root:

```text
../auth.json
```

Use `../auth.example.json` as the safe template. `auth.json` is ignored and must not be committed.

Supported providers:

- `anthropic`
- `ollama`
- `openai-compatible`

Accepted aliases:

- `anthropic`: `claude`
- `ollama`: `local`
- `openai-compatible`: `openai`, `compatible`, `openrouter`, `siliconflow`, `deepseek`

OpenTower selects exactly one active provider. If the selected provider is unavailable or incomplete, execution paths fail explicitly. There is no implicit model or provider fallback.

Root `auth.json` example:

```json
{
  "active_provider": "deepseek",
  "providers": {
    "deepseek": {
      "type": "openai-compatible",
      "base_url": "https://api.deepseek.com/v1",
      "api_key": "your_key",
      "model": "deepseek-chat"
    },
    "ollama-local": {
      "type": "ollama",
      "base_url": "http://localhost:11434",
      "model": "qwen3:8b",
      "think": false
    }
  }
}
```

Check readiness:

```bash
python -m opentower_cli provider-status
```

HTTP readiness endpoints:

```text
GET  /model/status
POST /model/test
```

Provider rules are documented in `docs/platform/provider-configuration.md`.

## Unified LLM Gateway

Runtime LLM calls must go through:

```text
runtime/opentower_cli/llm_gateway.py
```

Do not instantiate provider clients directly from API, operator, workflow, or console code. The gateway centralizes provider selection, model resolution, client creation, chat completion, and model status payloads.

The HTTP API and web UI do not accept provider, model, base URL, or API-key overrides. Configure production access only through root `auth.json`.

## Company Instances

`OpenTower Reference Group` is a repo-global reference layer, not a real company instance. Real instances live under:

```text
production/companies/<company-id>
```

Frontend selectors should use:

```text
GET /companies?instances_only=1
```

## Company Operator

Each real company can expose a company operator as the natural-language bridge between the user and the agent organization.

Main files:

- `runtime/opentower_cli/company_operator.py`
- `runtime/opentower_cli/operator_brain.py`
- `runtime/opentower_cli/operator_contract.py`

Main endpoints:

```text
GET  /operator
POST /operator/chat
```

The operator can clarify requirements, produce stage boundaries, propose acceptance criteria, prepare dispatch requests, and ask for user confirmation before execution.

Natural-language messages are interpreted by the LLM operator brain through the unified gateway. The backend does not fall back to keyword-based workflow routing for natural language. Only explicit slash commands such as `/status`, `/agent`, `/run`, and `/dispatch` use the local parser.

If the LLM is unavailable, natural-language requests fail loudly with the provider/configuration error instead of silently selecting a workflow. If the requested deliverable is ambiguous, the operator should ask the user to choose concrete output types such as an HTML game, Python game, Markdown document, JSON spec, or repository code patch.

## Workflows And Code Tools

Workflow execution lives in `runtime/opentower_cli/workflow_executor.py`.

Model-requested code actions use a structured `opentower-actions` protocol and are executed by `runtime/opentower_cli/code_tool_executor.py`. The executor enforces workspace path checks, sensitive-file denial, command allowlisting, timeouts, output truncation, and event reporting.

Role-based tool profiles assign write/test tools to implementers, read/diff/test tools to reviewers, and read-only access to non-coding roles.

## Live Runs

Use async dispatch for frontend-visible live runs:

```json
{
  "execute": true,
  "async": true
}
```

The API returns `run_id`, `job_id`, `events_url`, and `snapshot_url`.

Live event endpoints:

```text
GET /runs/<run_id>/events
GET /runs/<run_id>/events/snapshot
```

Events include run status, agent turns, tool actions, token usage, output previews, artifact references, and errors.

The current job registry is lightweight and in-process. Already persisted events and outputs remain inspectable after restart, but running jobs are not yet distributed or resumable.

## Outputs

Output browsing is scoped by company:

```text
GET  /outputs
GET  /outputs/summary
POST /outputs/open-folder
```

The backend opens only resolved output directories. The frontend does not pass arbitrary local filesystem paths.

## HTTP API Surface

Common frontend and integration endpoints:

```text
GET  /health
GET  /overview
GET  /companies
GET  /company
GET  /agents
GET  /workflows
GET  /model/status
POST /model/test
GET  /operator
POST /operator/chat
POST /dispatch
GET  /runs/<run_id>
GET  /runs/<run_id>/events
GET  /runs/<run_id>/events/snapshot
GET  /outputs
GET  /outputs/summary
POST /outputs/open-folder
GET  /memory
GET  /budget
POST /budget/update
POST /budget/reset
GET  /artifacts
GET  /performance
GET  /references
```

The frontend reaches these through the Vite `/api` proxy.

## CLI Examples

```bash
python -m opentower_cli hierarchy
python -m opentower_cli agents --department game
python -m opentower_cli skills --department game
python -m opentower_cli workflow --department game
python -m opentower_cli dispatch --department game --skill game-core-loop-spec --objective "Design a one-button arcade loop" --execute
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765
python -m opentower_cli provider-status
```

## Verification

```bash
python -m pytest -q tests
python -m opentower_cli hierarchy
python -m opentower_cli workflow --department game
```

Targeted checks for the current operator/model/API path:

```bash
python -m pytest -q tests/test_auth_runtime.py tests/test_company_operator.py tests/test_cli_runtime_api_and_rollout.py tests/test_interactive_console.py
```

## Development Rules

- Route all LLM calls through `llm_gateway.py`.
- Keep frontend API calls behind `frontend/src/api/client.ts`.
- Do not expose credentials through HTTP request bodies or frontend state.
- Use `instances_only=1` when listing real companies for user selection.
- Keep runtime state inside instance runtime directories.
- Preserve code-tool path checks, sensitive-file blocks, command allowlists, timeouts, and audit events.
