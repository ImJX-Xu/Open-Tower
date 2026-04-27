# Architecture Discovery

## Purpose
Specify the normalized brief contract, deterministic family-selection output, and rationale schema.

## Required Input Fields
- `company_name`
- `business_type`
- `delivery_model`
- `regulation_level`
- `primary_artifacts`
- `brief`
- `constraints`

## Required Output Fields
- `recommendation_id`
- `selected_family`
- `family_label`
- `selection_score`
- `rationale`
- `required_control_roles`
- `expected_operating_cadence`
- `kpi_profile`
- `evidence_profile`
- `matched_references`
- `normalized_brief`

## Invariants
- Discovery must be deterministic for the same brief payload and seed library.
- Output must include both the chosen family and the reasons it won.
- Matched references must include provenance and adaptation rationale.

## State Transitions
- `raw_brief` -> `normalized_brief`
- `normalized_brief` -> `scored_family_candidates`
- `scored_family_candidates` -> `selected_family`
- `selected_family` -> `matched_reference_set`

## Validation Rules
- Unsupported `business_type`, `delivery_model`, or `regulation_level` values are invalid.
- Contradictory `business_type` and `delivery_model` combinations are rejected before scoring.
- Discovery must fail when no compatible family or reference seed remains after validation.
