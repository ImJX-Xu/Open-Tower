# Memory Model

## Purpose
Define the layered memory model and the guardrails for retrieval-backed state updates.

## Memory Layers
- `working`: active workflow context with TTL and size bounds.
- `episodic`: completed runs, cycle summaries, and incident history.
- `semantic`: approved policies, playbooks, role charters, and durable company knowledge.
- `archive`: read-only historical records retained for replay and audit.

## Required Fields
- `memory_id`
- `memory_type`
- `company_id`
- `org_version_id`
- `owner_scope`
- `retention_policy`
- `retrieval_metadata`
- `source_record_ids`

## Invariants
- Working memory is bounded and expires automatically.
- Semantic and archive memory cannot silently override current approved policy.
- Retrieval that influences authoritative state updates must record provenance and retrieval reason.

## State Transitions
- `working` -> `episodic_summary`
- `episodic` -> `archive`
- `semantic_draft` -> `semantic_approved`
- `semantic_approved` -> `semantic_superseded`

## Validation Rules
- Archived records are queryable but not auto-injected into active context.
- Memory entries without company or org-version scope are invalid.
- Retrieval-backed writes fail if the cited memory is stale, unapproved, or missing provenance.
