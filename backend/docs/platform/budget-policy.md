# Budget Policy

## Purpose
Define company-, workflow-, and agent-level budget controls plus degradation rules.

## Required Fields
- `budget_id`
- `scope`
- `resource_type`
- `limit`
- `current_usage`
- `policy_tier`
- `owner_role`
- `reset_window`

## Supported Resource Types
- `tokens`
- `provider_spend`
- `runtime_seconds`
- `human_review_slots`
- `artifact_volume`
- `external_tool_quota`

## Policy Tiers
- `warn`
- `degrade`
- `gate`
- `hard_stop`

## Invariants
- High-risk review and evidence gates cannot be skipped by degradation.
- Hard-stop limits must block further execution.
- Budget inspection must be possible at company, workflow, and agent scope.

## State Transitions
- `healthy` -> `warning`
- `warning` -> `degraded`
- `degraded` -> `gated`
- `gated` -> `stopped`
- `stopped` -> `reset`

## Validation Rules
- Any execution exceeding a hard-stop limit without blocking is invalid.
- Tier transitions require explicit policy tier evidence.
- Budget records missing scope or owner are invalid.
