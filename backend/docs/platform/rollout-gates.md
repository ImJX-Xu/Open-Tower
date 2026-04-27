# Rollout Gates

## Purpose
Define the staged activation workflow for company-family rollout using deterministic fixtures and the simulation suite introduced for AC-16.

## Deterministic Assets
- Fixture set ID: `current-demo-fixtures`
- Fixture version: exported from the deterministic bootstrap fixture manifest
- Required simulation suite ID: `deterministic-core-safety-v1`
- Activation manifest path default: `production/rollout-control/activation-manifest.json`

## CLI Surfaces
- `python -m opentower_cli run-simulations [--family <family_id>] [--manifest-path <manifest.json>]`
- `python -m opentower_cli show-rollout-gates [--family <family_id>] [--manifest-path <manifest.json>]`
- `python -m opentower_cli activate-family --family <family_id> [--manifest-path <manifest.json>]`

## API Surfaces
- `POST /run-simulations`
- `GET /rollout-gates`
- `POST /activate-family`

## Required Negative Paths
- Conflict escalation
- Budget exhaustion
- Stale-memory retrieval
- Unsupported claims or hallucinated evidence
- Missing multimodal artifacts

## Operator Workflow
- Seed or inspect the rollout manifest for the target family.
- Run the deterministic simulation suite for the current fixture set and version.
- Confirm the manifest records a passing suite result and current fixture metadata.
- Activate the target family only after the required suite passes.
- Use the activated manifest path in company briefs through `constraints.rollout_manifest_file` when testing staged rollout.

## Invariants
- `discover-architecture` and `create-company` must reject inactive families with a controlled error naming missing simulation coverage.
- Activation must fail if the last suite status is not `passed`, if the suite ID is wrong, or if the fixture version is stale.
- Simulation reports use two roots:
  - default manifest: `production/rollout-control/simulation-reports/<family_id>/`
  - explicit manifest override: `<manifest-parent>/simulation-reports/<family_id>/`
