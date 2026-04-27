# Provider Configuration

## Purpose

This document defines how OpenTower selects a model provider, where credentials live, which runtime surfaces require a provider, and how the HTTP API avoids scattered model configuration.

## Canonical Source

The canonical source is the monorepo root:

```text
auth.json
```

`auth.json` is ignored and must not be committed. Use root `auth.example.json` as the safe template.

When root `auth.json` exists, OpenTower reads the selected profile from it for provider type, model, base URL, API key, and provider-specific fields. Environment variables are only a legacy compatibility path when root `auth.json` is absent.

There is no implicit fallback. If the selected provider profile is incomplete or unreachable, execution-capable paths fail explicitly.

## Supported Providers

- `anthropic`
- `ollama`
- `openai-compatible`

## Canonical Names And Aliases

- `anthropic`: also accepts `claude`
- `ollama`: also accepts `local`
- `openai-compatible`: also accepts `openai`, `compatible`, `openrouter`, `siliconflow`, `deepseek`

`deepseek` is an alias for an OpenAI-compatible Chat Completions endpoint, not a separate protocol.

## Root `auth.json` Profile Format

Use `active_provider` to select exactly one configured provider profile:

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
    },
    "anthropic": {
      "type": "anthropic",
      "api_key": "your_key",
      "model": "claude-sonnet-4-20250514"
    }
  }
}
```

To switch from API to local Ollama, change only:

```json
{
  "active_provider": "ollama-local"
}
```

Legacy flat `auth.json` keys are still accepted for migration, but new setups should use the profile structure.

## Runtime Resolution

Implementation entrypoints:

- `runtime/opentower_cli/auth_runtime.py` reads and normalizes root `auth.json`.
- `runtime/opentower_cli/provider_runtime.py` reports provider readiness.
- `runtime/opentower_cli/llm_gateway.py` creates clients and performs chat completions.

Runtime rule:

1. Explicit one-shot CLI overrides apply only to the keys supplied for the current local CLI command.
2. Root `auth.json` is the project-level source of truth.
3. Environment variables are consulted only when root `auth.json` is absent.

The HTTP API and web UI do not accept provider, model, base URL, or API-key overrides. This prevents request-level drift and keeps model access auditable.

## Provider Profile Fields

### Anthropic

Profile fields:

- `type`: `anthropic`
- `api_key`
- `model`
- optional `base_url` / `api_url`
- optional `api_version`
- optional `opus_model`

Legacy environment keys:

- `OPENTOWER_ANTHROPIC_API_KEY`, `ANTHROPIC_API_KEY`
- `OPENTOWER_ANTHROPIC_API_URL`, `ANTHROPIC_API_URL`
- `OPENTOWER_ANTHROPIC_API_VERSION`, `ANTHROPIC_API_VERSION`
- `OPENTOWER_CLAUDE_MODEL`, `ANTHROPIC_MODEL`
- `OPENTOWER_CLAUDE_OPUS_MODEL`

Example:

```json
{
  "type": "anthropic",
  "api_key": "your_key",
  "model": "claude-sonnet-4-20250514"
}
```

### Ollama

Profile fields:

- `type`: `ollama`
- `base_url`
- `model`
- optional `api_key`
- optional `think`
- optional `request_timeout_seconds`

Legacy environment keys:

- `OPENTOWER_OLLAMA_MODEL`, `OLLAMA_MODEL`
- `OPENTOWER_OLLAMA_BASE_URL`, `OLLAMA_BASE_URL`
- `OPENTOWER_OLLAMA_API_KEY`, `OLLAMA_API_KEY`
- `OPENTOWER_OLLAMA_THINK`, `OLLAMA_THINK`
- `OPENTOWER_OLLAMA_REQUEST_TIMEOUT_SECONDS`, `OLLAMA_REQUEST_TIMEOUT_SECONDS`

Example:

```json
{
  "type": "ollama",
  "base_url": "http://localhost:11434",
  "model": "qwen3:8b",
  "think": false
}
```

### OpenAI-Compatible

Profile fields:

- `type`: `openai-compatible`
- `base_url`
- `api_key`
- `model`
- optional `request_timeout_seconds`

Legacy environment keys:

- `OPENTOWER_OPENAI_MODEL`, `OPENAI_MODEL`
- `OPENTOWER_OPENAI_BASE_URL`, `OPENAI_BASE_URL`
- `OPENTOWER_OPENAI_API_KEY`, `OPENAI_API_KEY`
- `OPENTOWER_OPENAI_REQUEST_TIMEOUT_SECONDS`, `OPENAI_REQUEST_TIMEOUT_SECONDS`

Example:

```json
{
  "type": "openai-compatible",
  "base_url": "https://api.deepseek.com/v1",
  "api_key": "your_key",
  "model": "deepseek-chat"
}
```

## Execution-Capable Surfaces

These surfaces require a configured and reachable provider:

- natural-language routing inside `console`
- company operator chat
- `dispatch --execute`
- HTTP `POST /operator/chat` when LLM reasoning is needed
- HTTP `POST /dispatch` with execution enabled
- `replay-checkpoint --execute`
- `resume-run --execute`
- `provider-status` / `/model/status` when checking readiness
- `/model/test` when performing a real test call

Inspection-only surfaces do not require a provider by default:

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

## Local CLI One-Shot Overrides

Local CLI commands still accept transient provider overrides for debugging or experiments. These do not change `auth.json` and only apply to the current command:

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

Do not expose this override path through the HTTP API.

## Console Injection

Console sessions can set local defaults:

```text
/set provider openai-compatible
/set model gpt-4o-mini
/set api-base-url https://api.openai.com/v1
/set api-key sk-...
/defaults
```

Direct slash commands still run the real CLI commands. Plain text requests use the configured provider through the gateway.

## HTTP Status And Test Endpoints

`GET /model/status` returns:

- `provider`
- `configured_model`
- `api_url`
- `api_version`
- `api_key_present`
- `execute_ready`
- `model_available`
- `available_models`
- `status_detail`
- `auth_file`
- `config_source`

`POST /model/test` performs a lightweight real call against the active provider. Use it to verify that API credentials or local Ollama are actually working.

`GET /provider-status` is kept as a compatibility alias for status inspection.

## LLM Gateway Rule

All runtime LLM calls should go through:

```text
runtime/opentower_cli/llm_gateway.py
```

Do not instantiate `AnthropicMessagesClient`, `OpenAICompatibleMessagesClient`, or `OllamaMessagesClient` directly from new operator, workflow, API, or console code.

This keeps the architecture strict:

- one config file
- one active provider
- one gateway
- explicit failure on invalid config
- no frontend credentials
- no HTTP credential overrides
