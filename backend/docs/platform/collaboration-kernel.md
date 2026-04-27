# Collaboration Kernel

## Purpose
Define the authoritative shared-state contract used by multi-agent workflows.

## Authoritative Record Classes
- `objective`
- `backlog_item`
- `policy_record`
- `approval_record`
- `artifact_record`
- `kpi_snapshot`
- `run_outcome`

## Required Fields
- `record_id`
- `record_type`
- `company_id`
- `org_version_id`
- `owner_role`
- `version`
- `update_policy`
- `provenance`
- `state`

## Invariants
- Every authoritative record has one declared owner domain.
- Version increments are monotonic and append-only provenance is mandatory.
- Agents may read materialized views freely, but write only through owned record types.

## State Transitions
- `draft` -> `active`
- `active` -> `superseded`
- `active` -> `archived`
- `active` -> `blocked`

## Validation Rules
- Direct mutation without version change is invalid.
- Writes that cross ownership boundaries require either merge policy or escalation.
- Unstructured conversation transcripts may support context, but cannot be the sole source of truth.
