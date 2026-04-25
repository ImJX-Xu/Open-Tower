# Interactive Console

## Purpose
Document the shipped terminal interaction layer that lets operators use the full OpenTower CLI through direct slash commands or natural-language routing.

## Entry Point
- `python -m opentower_cli`
- `python -m opentower_cli console`
- `python -m opentower_cli --company-root <instance_root> --provider ollama --model qwen3:8b`
- `python -m opentower_cli --provider openai-compatible --model gpt-4o-mini --api-base-url https://api.openai.com/v1 --api-key <token>`

## Interaction Modes
- Direct slash execution: `/workflow --department game`, `/dispatch --department game --skill game-core-loop-spec --objective "Define loop spec" --execute`
- Slash discovery: `/commands`, `/show dispatch`, `/defaults`
- Session defaults: `/set company-root <path>`, `/set provider openai-compatible`, `/clear model`
- Natural language: `Run the finance risk war room for a concentrated book and execute it.`

## Session Defaults
- Repo-local startup defaults can be seeded from `.opentower/defaults.txt` before console startup.
- `company-root` and `company-id` are mutually exclusive session defaults.
- Provider defaults support `provider`, `model`, `api-base-url`, and `api-key`.
- Defaults are injected only when the target CLI command supports those flags and the command line did not already override them.

## Provider Injection
- Startup flags can inject `provider`, `model`, `api-base-url`, and `api-key` for the full console session.
- `.opentower/defaults.txt` can inject the initial `provider` plus `company-root` or `company-id` before the session begins.
- In-session `/set provider ...`, `/set model ...`, `/set api-base-url ...`, and `/set api-key ...` update the session defaults used by natural-language routing and execute-capable commands.
- Direct slash commands that do not support provider flags remain provider-independent.
- Natural-language routing and `--execute` flows do require a usable provider configuration.
- Sensitive values such as `api-key` are masked in console status output and routed command previews.
- Full provider environment-variable reference and precedence rules live in `docs/platform/provider-configuration.md`.

## Routing Rules
- Plain text input is routed through the currently configured Anthropic, Ollama, or OpenAI-compatible provider.
- The router must resolve to one existing CLI subcommand or return an answer / clarification.
- Routed commands still execute through the existing CLI entrypoint; the console does not create a second execution plane.

## Operator Notes
- Use `/commands` when you want a quick list of shipped CLI capabilities without leaving the session.
- Use `/show <command>` to inspect required flags before running a command directly.
- Use direct slash commands when you want deterministic execution without an extra routing inference step.
- Use natural language when you want the provider to translate intent into concrete CLI flags.
- Use `python -m opentower_cli provider-status ...` before the first execute path when you are unsure whether the current provider, model, base URL, and key are wired correctly.

## Invariants
- Console routing must not invent new commands or bypass the existing governance, evidence, replay, or audit surfaces.
- `console` is not re-entrant; nested console sessions are rejected from inside the console itself.
- Session defaults never override an explicit conflicting `--provider` on the command the operator typed.
