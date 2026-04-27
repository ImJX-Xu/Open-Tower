# Replay Recovery

## Purpose
Define the shipped replay, checkpoint, incident, and resume controls for deterministic recovery workflows.

## CLI Surfaces
- `python -m opentower_cli checkpoints --company-root <instance_root> [--run-id <run_id>]`
- `python -m opentower_cli incidents --company-root <instance_root> [--run-id <run_id>]`
- `python -m opentower_cli replay-checkpoint --company-root <instance_root> --checkpoint-id <checkpoint_id> --actor <operator> [--execute]`
- `python -m opentower_cli resume-run --company-root <instance_root> --run-id <run_id> --actor <operator> [--execute]`

## API Surfaces
- `GET /checkpoints`
- `GET /incidents`
- `POST /replay-checkpoint`
- `POST /resume-run`

## Recovery Rules
- Replay starts a new run from a stable checkpoint snapshot and records replay lineage.
- Resume starts a new run from the latest recoverable checkpoint associated with an incident and records resume lineage.
- Recovered runs must carry hydrated recovery context, attached recovery artifacts, and the source checkpoint ID.
- Incidents remain append-only and move to `recovery_started` once a resume path is launched.

## Operator Procedure
- Inspect checkpoints and incidents before starting recovery.
- Use replay for stable historical reruns.
- Use resume for recoverable failure handling.
- Verify the new run contains `recovered_from_checkpoint_id`, recovery context, and replay or resume lineage metadata.

## Invariants
- Checkpoints are append-only and repeated review attempts create new checkpoint versions.
- Replay and resume create new run IDs; they do not mutate the source run in place.
- Recovery provenance must remain visible through run inspection and authoritative state views.
