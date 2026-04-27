# Artifact Registry

## Purpose
Define the multimodal artifact contract, lineage model, and feedback ingestion requirements.

## Supported Artifact Classes
- `document`
- `image`
- `deck`
- `spreadsheet`
- `log`
- `transcript`
- `media`

## Required Fields
- `artifact_id`
- `artifact_type`
- `company_id`
- `org_version_id`
- `content_fingerprint`
- `storage_path`
- `lineage`
- `review_records`

## Invariants
- Every sign-off must resolve to an exact artifact version.
- Feedback must preserve the originating artifact ID and version.
- Artifacts used for review cannot live outside the authoritative registry.
- `lineage` is an ordered array of lineage entries, not a free-form mapping.
- Feedback records and correction-queue items must point to registered artifact IDs in the same authoritative runtime scope.

## State Transitions
- `registered` -> `reviewed`
- `reviewed` -> `superseded`
- `reviewed` -> `archived`
- `registered` -> `rejected`

## Validation Rules
- Missing fingerprint or lineage metadata is invalid.
- Reused artifacts must retain their original parent lineage.
- Feedback without an artifact version link fails validation.
- Correction-queue linkage without a registered artifact reference fails validation.
