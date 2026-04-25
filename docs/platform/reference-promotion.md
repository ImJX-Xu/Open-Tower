# Reference Promotion

## Purpose
Define the metadata, thresholds, and provenance contract for provisional and promoted reference companies.

## Required Fields
- `reference_id`
- `reference_level`
- `source_family`
- `source_company_id`
- `evidence_summary`
- `kpi_outcomes`
- `reusable_traits`
- `applicability_boundaries`
- `promotion_decision`
- `provenance`

## Reference Levels
- `provisional_reference`: extracted seed or generated company with reusable structure but incomplete promotion evidence.
- `promoted_reference`: evidence-backed exemplar eligible for strong-default reuse in future generation.

## Promotion Threshold
- At least 3 completed cycles.
- At least 2 distinct objective or scenario classes.
- At least 90% evidence-completion rate.
- No unresolved P1 governance or safety incident.
- Explicit human sign-off with written rationale.

## Invariants
- Promotion is append-only; promoted exemplars are immutable snapshots or versioned exemplars.
- Generation must record whether a match came from a provisional or promoted reference.
- Reuse without adaptation rationale is invalid.

## State Transitions
- `draft` -> `provisional_reference`: seed extracted or low-evidence generated company stored for reuse.
- `provisional_reference` -> `promoted_reference`: threshold met and signed off.
- `promoted_reference` -> `superseded`: newer version replaces default reuse ranking while retaining history.

## Validation Rules
- A promoted reference must contain promotion evidence for each threshold item.
- A provisional reference may omit promotion evidence but must still declare boundaries and provenance.
- Matching logic must reject promoted references whose applicability boundaries conflict with the target brief.
