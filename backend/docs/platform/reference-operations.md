# Reference Operations

## Purpose
Summarize the shipped operator workflow for reference inspection, promotion, and reuse after lifecycle execution and reorg.

## CLI Surfaces
- `python -m opentower_cli references [--library-root <dir>] [--level <provisional|promoted>] [--family <family_id>]`
- `python -m opentower_cli show-reference --reference-id <reference_id> [--version <n>] [--library-root <dir>]`
- `python -m opentower_cli promote-reference --company-root <instance_root> --level provisional|promoted --reference-id <reference_id> [--run-id <run_id>] --signoff-by <reviewer> --signoff-rationale <text>`

## API Surfaces
- `GET /references`
- `GET /references/<reference_id>`
- `POST /promote-reference`

## Promotion Rules
- `promoted_reference` requires at least 3 completed cycles, at least 2 distinct objective classes, at least 90% evidence completion, no unresolved P1 governance or safety incident, and explicit human sign-off.
- Promotion output is immutable or versioned; a new promotion supersedes prior active versions without deleting history.
- Generation must record provenance, matched reference level, and target-specific adaptation rationale.

## Operator Procedure
- Inspect run evidence and incidents before promotion.
- Promote only from a materialized company runtime with completed, reviewed runs.
- Use `references` and `show-reference` to verify active and superseded versions.
- Reuse promoted references through `discover-architecture` and `create-company` constraints.

## Invariants
- Authoritative reference storage is append-only.
- Promotion windows must be evaluated on the selected completed runs, not on arbitrary ledger totals.
- Applicability boundaries must remain attached to promoted packages and enforced during future matching.
