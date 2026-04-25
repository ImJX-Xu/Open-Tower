# Provider Configuration

## Purpose
Document how OpenTower selects a model provider, which runtime surfaces require one, and how operators can inject provider credentials, models, and base URLs.

## Supported Providers
- `anthropic`
- `ollama`
- `openai-compatible`

## Canonical Names And Aliases
- `anthropic`: also accepts `claude`
- `ollama`: also accepts `local`
- `openai-compatible`: also accepts `openai`, `compatible`, `openrouter`, `siliconflow`

Use the canonical values in examples and automation even though the aliases are accepted.

## When A Provider Is Required
- Natural-language routing inside `console`
- `dispatch --execute`
- `replay-checkpoint --execute`
- `resume-run --execute`
- `provider-status` when you want to verify readiness for execution

The following surfaces do not require a model provider when used in inspection-only mode:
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
- `governance`

## Selection Methods
- Repo-local startup defaults file: `.opentower/defaults.txt`
  - `provider=<anthropic|ollama|openai-compatible>`
  - `company-root=<path>` or `company-id=<id>`
- Global environment default: `OPENTOWER_MODEL_PROVIDER`
- One-shot command override: `--provider`, `--model`, `--api-base-url`, `--api-key`
- Console session defaults:
  - startup flags on `python -m opentower_cli ...`
  - in-session `/set provider ...`, `/set model ...`, `/set api-base-url ...`, `/set api-key ...`
- Windows launcher passthrough:
  - `.\opentower-console.ps1`
  - `.\opentower-console.bat`

## Credential And Endpoint Injection

### Anthropic
- API key:
  - `OPENTOWER_ANTHROPIC_API_KEY`
  - `ANTHROPIC_API_KEY`
- Base URL:
  - `OPENTOWER_ANTHROPIC_API_URL`
  - `ANTHROPIC_API_URL`
- API version:
  - `OPENTOWER_ANTHROPIC_API_VERSION`
  - `ANTHROPIC_API_VERSION`
- Model:
  - `OPENTOWER_CLAUDE_MODEL`
  - `ANTHROPIC_MODEL`

Example:

```powershell
$env:OPENTOWER_MODEL_PROVIDER = "anthropic"
$env:ANTHROPIC_API_KEY = "your_key"
$env:OPENTOWER_CLAUDE_MODEL = "claude-sonnet-4-20250514"
python -m opentower_cli provider-status
```

### Ollama
- Model:
  - `OPENTOWER_OLLAMA_MODEL`
  - `OLLAMA_MODEL`
- Base URL:
  - `OPENTOWER_OLLAMA_BASE_URL`
  - `OLLAMA_BASE_URL`
- Optional API key:
  - `OLLAMA_API_KEY`
- Optional thinking mode:
  - `OPENTOWER_OLLAMA_THINK`
  - `OLLAMA_THINK`

Example:

```powershell
$env:OPENTOWER_MODEL_PROVIDER = "ollama"
$env:OPENTOWER_OLLAMA_BASE_URL = "http://localhost:11434"
$env:OPENTOWER_OLLAMA_MODEL = "qwen3:8b"
python -m opentower_cli provider-status
```

### OpenAI-Compatible
- Model:
  - `OPENTOWER_OPENAI_MODEL`
  - `OPENAI_MODEL`
- Base URL:
  - `OPENTOWER_OPENAI_BASE_URL`
  - `OPENAI_BASE_URL`
- API key:
  - `OPENTOWER_OPENAI_API_KEY`
  - `OPENAI_API_KEY`
- Optional timeout:
  - `OPENTOWER_OPENAI_REQUEST_TIMEOUT_SECONDS`
  - `OPENAI_REQUEST_TIMEOUT_SECONDS`

Example:

```powershell
$env:OPENTOWER_MODEL_PROVIDER = "openai-compatible"
$env:OPENAI_API_KEY = "your_key"
$env:OPENTOWER_OPENAI_BASE_URL = "https://api.openai.com/v1"
$env:OPENTOWER_OPENAI_MODEL = "gpt-4o-mini"
python -m opentower_cli provider-status
```

## One-Shot Injection From The CLI
All execute-capable CLI surfaces accept transient provider overrides:

```powershell
python -m opentower_cli dispatch `
  --department game `
  --skill game-core-loop-spec `
  --objective "Design a loop" `
  --execute `
  --provider openai-compatible `
  --model gpt-4o-mini `
  --api-base-url https://api.openai.com/v1 `
  --api-key your_key
```

The same flag family is available on:
- `console`
- `provider-status`
- `dispatch`
- `replay-checkpoint`
- `resume-run`

## Console Injection And Precedence
You can inject provider settings at console startup:

```powershell
python -m opentower_cli `
  --provider ollama `
  --model qwen3:8b `
  --api-base-url http://localhost:11434
```

Or after startup:

```text
/set provider openai-compatible
/set model gpt-4o-mini
/set api-base-url https://api.openai.com/v1
/set api-key sk-...
/defaults
```

Effective precedence is:
1. Explicit flags on the command you are currently running
2. Console session defaults
3. `.opentower/defaults.txt`
4. `OPENTOWER_*` environment variables
5. Provider-native fallback environment variables
6. Built-in defaults

Direct slash commands still run the real CLI commands. If a slash command does not support provider flags, console defaults are not injected into it. After console startup, `/set` and `/clear` control the live session defaults without re-reading `.opentower/defaults.txt` on every nested command.

## Verification
Use `provider-status` before the first execute path:

```powershell
python -m opentower_cli provider-status --provider openai-compatible --model gpt-4o-mini --api-base-url https://api.openai.com/v1
```

Expected fields include:
- `provider`
- `api_url`
- `api_key_present`
- `configured_model`
- `execute_ready`
- `status_detail`

For Ollama, the response can also include:
- `model_available`
- `available_models`

## Notes
- `openai-compatible` is the integration family for OpenAI, OpenRouter, SiliconFlow, and other Chat Completions-compatible endpoints.
- `console` masks `api-key` values in status output and routed command previews.
- `serve-api` exposes the platform control plane over HTTP, but provider selection for actual workflow execution still follows the same injection rules documented here.
