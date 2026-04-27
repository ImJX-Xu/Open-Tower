# Conflict Policy

## Purpose
Define the default conflict matrix and the information required for conflict records.

## Conflict Classes
- `mergeable_planning`: field-level merge allowed when owners differ and policy permits.
- `append_only_observation`: telemetry and KPI observations append new versions only.
- `append_only_artifact`: artifacts create new versions rather than overwriting.
- `serial_controlled`: policies, budgets, approvals, and org topology require serial owner or reviewed command.
- `regulated_high_risk`: no automatic merge path.

## Required Conflict Record Fields
- `conflict_id`
- `company_id`
- `org_version_id`
- `record_type`
- `actors`
- `competing_intents`
- `resolution_path`
- `status`
- `created_at_utc`

## Invariants
- Business-critical conflicts cannot fall back to last-writer-wins.
- Resolved conflicts retain both competing intents plus the chosen resolution evidence.
- Auto-merge is never allowed for regulated high-risk records.

## State Transitions
- `detected` -> `merged`
- `detected` -> `queued_review`
- `detected` -> `rejected`
- `detected` -> `escalated`
- `queued_review` -> `resolved`

## Validation Rules
- Append-only records fail validation if overwritten in place.
- Conflicts may only disappear through a recorded resolution transition.
- Family-specific policies may tighten, but not weaken, the default matrix for regulated work.
