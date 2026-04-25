# Evidence Gating

## Purpose
Define grounded completion, policy checks, and evidence-backed run-state transitions.

## Required Fields
- `run_id`
- `completion_state`
- `required_evidence`
- `attached_artifact_ids`
- `review_status`
- `provenance`
- `policy_check_results`

## Allowed Completion States
- `awaiting_evidence`
- `review_required`
- `blocked`
- `completed`

## Invariants
- High-stakes outputs require explicit evidence attachments before completion.
- Unsupported claims cannot enter authoritative company state.
- Schema validation and policy checks run before completion is accepted.

## State Transitions
- `running` -> `awaiting_evidence`
- `running` -> `review_required`
- `awaiting_evidence` -> `review_required`
- `review_required` -> `completed`
- `running` or `review_required` -> `blocked`

## Validation Rules
- `running` -> `completed` without required evidence is invalid.
- Missing provenance or failed policy checks force `blocked`.
- Completion records must cite the exact evidence and review outcomes used.
