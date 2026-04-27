# Backend Closeout Summary

Date: 2026-04-28

## Scope

OpenTower is a multi-agent company platform monorepo: the backend provides the Python repository, and the frontend provides the Vite/React/Three visual console.

The current platform includes game, film/TV, and finance companies. Each company instance owns its operator, agents, skills, tools, run events, and output directory.

The product goal is one-click generation and management of your Agent company.

This backend acts as the OpenTower control plane inside the monorepo.

The current closeout covers:

- root `auth.json` model configuration
- unified LLM gateway
- company operator chat
- async workflow execution events
- guarded code tool execution
- output indexing
- output summary for frontend unread state
- budget update/reset API
- current backend documentation

## Key Architecture Decisions

- Root `auth.json` is the project-level model configuration source.
- HTTP APIs and the frontend do not accept provider/model/API-key overrides.
- Runtime LLM calls go through `runtime/opentower_cli/llm_gateway.py`.
- Natural-language operator routing requires the LLM brain; it does not fall back to keyword workflow routing.
- Company selectors should use real instances, not the repo-global reference group.
- Code work is performed through `code_tool_executor.py`, not unrestricted shell access.
- Workflow final outputs now warn when file sections are not backed by successful code tool write/patch observations.
- Live workgroup UI consumes persisted run events and snapshots.
- Frontend output unread state is UI-local; backend remains the source for output listings and summaries.

## Validation

Recent validation for this closeout:

- Targeted backend tests for output summary and budget APIs passed.
- Full backend tests: `330 passed in 168.02s`.
- Frontend build: `npm run build` passed, with only the Vite large chunk warning.
- Model status: `/model/status` returned execute-ready for the active OpenAI-compatible profile.
- Diff hygiene: `git diff --check` passed.

## Known Follow-Ups

- Upgrade the in-process async job registry to a resumable queue.
- Add frontend model status UI.
- Improve output preview and artifact lineage.
- Continue removing outdated historical plan text as implementation stabilizes.
