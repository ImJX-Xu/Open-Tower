# Family Taxonomy

## Purpose
Define the supported company-family tracks, their applicability boundaries, and the seed-to-family mapping used by architecture discovery.

## Supported Families
- `interactive_product_studio`: interactive products, game-like systems, telemetry-led iteration, backlog/build/QA loops.
- `narrative_content_studio`: scripted content, episodic media, greenlight/production/post loops.
- `regulated_analysis_risk`: finance, risk, compliance, and audit-heavy analysis loops.
- `project_delivery_firm`: project-scoped delivery with client review and acceptance gates.
- `operations_heavy_operator`: operations-heavy businesses centered on intake/execution/incident loops.

## Required Fields
- `family_id`
- `label`
- `business_types`
- `delivery_models`
- `required_control_roles`
- `operating_loops`
- `kpi_profile`
- `evidence_profile`
- `policy_constraints`
- `seed_mapping`

## Seed Mapping
- `game` -> `interactive_product_studio`
- `drama` -> `narrative_content_studio`
- `finance` -> `regulated_analysis_risk`

## Invariants
- Every family must declare at least one delivery model and one operating loop.
- Families may share platform capabilities, but they must not collapse to the same loop semantics.
- Seed mappings are migration aids, not universal topology templates.

## State Transitions
- `candidate` -> `supported`: family has documented applicability boundaries and a deterministic discovery rule.
- `supported` -> `production_ready`: family has blueprint, instance, operate, and validation coverage.

## Validation Rules
- Discovery inputs must select exactly one family.
- Two materially different briefs selecting the same family must include family-specific rationale, not only a score.
- A generated blueprint without the required family operating loops is invalid.
