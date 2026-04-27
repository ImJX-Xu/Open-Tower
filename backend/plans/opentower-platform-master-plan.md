# OpenTower One-Click Company Operating System Master Plan

## Goal Description

Build OpenTower into a stable one-click company operating system. From a user brief, the platform must be able to discover the right operating-model family, synthesize a company blueprint, instantiate an isolated runtime for that company, operate recurring multi-agent business loops, expose company-wide and per-agent metrics, and support human-governed organizational evolution over time.

The end state is not a static demo launcher. It is a company-generation and company-operations platform where users can:

- generate the kind of company they want
- inspect the organization, workflows, decision rights, budgets, and constraints
- observe agent-level cost, utilization, output quality, and contribution
- run real multi-agent business flows repeatedly rather than one-shot prompts
- govern reorganization, promotion, replacement, and reference-sample promotion

The platform must explicitly address hard multi-agent systems problems. These are not optional follow-up topics:

- shared-state synchronization across concurrent agents
- conflict detection and resolution
- layered memory for short-, medium-, and long-horizon work
- token, tool, time, artifact, and workflow budget control
- hallucination prevention through grounding, evidence, and policy checks
- multimodal artifact processing and feedback loops
- observability, replay, and incident recovery
- isolation, governance, and safety boundaries

The tuned game-company architecture is the first proven high-detail reference sample, not the universal company topology. The platform should reuse its good patterns where they fit, while allowing different company families to generate materially different org shapes, gates, and operating loops.

The current game, film, and finance demos should be treated as migration assets rather than discarded scaffolding. They should remain available as deterministic fixtures during platform migration, and any sufficiently good demo or generated company should enter the reference-company library first as a `provisional_reference` seed and later as a `promoted_reference` exemplar once it satisfies explicit promotion thresholds.

## Acceptance Criteria

Following TDD philosophy, each criterion includes positive and negative tests for deterministic verification.

- AC-1: The platform must perform architecture discovery before company generation and produce a documented rationale for the selected company family.
  - Positive Tests (expected to PASS):
    - `python -m opentower_cli discover-architecture --brief-file <brief>` returns a structured recommendation containing selected family, rationale, required control roles, expected operating cadence, KPI profile, and evidence profile.
    - The same brief, constraints, and seed produce the same family recommendation and rationale structure.
    - Distinct briefs for product/platform, project-delivery, regulated, content/studio, and operations-heavy businesses can map to different families with explicit reasons.
  - Negative Tests (expected to FAIL):
    - A brief with contradictory business model, regulation, or delivery assumptions fails discovery with a controlled validation error.
    - Two materially different briefs collapsing to the same family and topology without rationale fail discovery regression tests.

- AC-2: The platform must support a reference-company library containing both `provisional_reference` seeds and `promoted_reference` exemplar companies, and use them during future generation with explicit provenance.
  - Positive Tests (expected to PASS):
    - `python -m opentower_cli promote-reference --company-id <id> --level provisional|promoted` stores an immutable or versioned exemplar package containing source family, evidence summary, KPI outcomes, reusable structure traits, applicability boundaries, and promotion level.
    - `discover-architecture` and `create-company` can cite matched reference companies, record whether the match came from a provisional or promoted reference, and record adaptation rationale from exemplar to target company.
    - A new brief can prefer a promoted exemplar inside the same family when similarity is high and constraints are compatible, while still allowing provisional references to act as weaker seeds.
    - Promotion to `promoted_reference` requires at least 3 completed cycles, at least 2 distinct objective types or business scenarios, at least 90% evidence-completion rate across those cycles, no unresolved P1 governance or safety incident, and explicit human sign-off with written rationale.
  - Negative Tests (expected to FAIL):
    - A company without sufficient evidence, sustained outcomes, or quality sign-off cannot be promoted as a reference sample.
    - A company that fails the stated promotion threshold can still be stored as `provisional_reference`, but cannot be promoted to `promoted_reference`.
    - Generation that reuses an exemplar without recording provenance and adaptation rationale fails validation.

- AC-3: The platform must compile a normalized company blueprint from a brief, selected family, and matched references.
  - Positive Tests (expected to PASS):
    - `python -m opentower_cli create-company --brief-file <brief> --dry-run` emits a blueprint package containing org graph, role charters, skill graph, operating cadence, KPI model, evidence contract, policy constraints, and architecture rationale.
    - Generated blueprints include explicit decision rights, escalation paths, required review gates, and company-family-specific operating loops.
  - Negative Tests (expected to FAIL):
    - A blueprint missing an owner, escalation path, evidence contract, or decision-rights definition is rejected by schema validation.
    - Runtime code that still hardcodes `game`, `finance`, or `film` as mandatory departments fails blueprint-generation tests.

- AC-4: The platform must instantiate each company as an isolated runtime instance with instance-scoped config, storage, and artifact roots.
  - Positive Tests (expected to PASS):
    - `python -m opentower_cli instantiate-company --blueprint <path>` creates an instance root with instance config, database state, artifact directories, active org version, and lifecycle metadata.
    - Two companies can run concurrently without sharing runs, memories, budgets, artifacts, or active-session state.
    - All control-plane commands accept a stable company identifier and operate on instance-scoped state.
  - Negative Tests (expected to FAIL):
    - Cross-instance leakage of runs, memories, budgets, or artifacts fails isolation tests.
    - Runtime startup that falls back to repo-global demo config instead of instance state fails integration tests.

- AC-5: The platform must provide a collaboration kernel with authoritative shared-state contracts rather than free-form prompt-only coordination.
  - Positive Tests (expected to PASS):
    - Shared state is represented through typed records such as objectives, backlog items, policies, artifacts, approvals, KPI snapshots, and run outcomes.
    - Each shared record has a declared owner, version, update policy, and provenance trail.
    - Agents can consume materialized views of shared state without directly mutating unrelated domains.
  - Negative Tests (expected to FAIL):
    - Two agents directly mutating the same authoritative field without ownership or merge rules fails validation.
    - A workflow that depends only on unstructured conversational memory instead of persisted state fails kernel tests.

- AC-6: The platform must support conflict detection and resolution for concurrent multi-agent execution.
  - Positive Tests (expected to PASS):
    - Concurrent updates to overlapping records produce one of: safe merge, queued review, rejected write, or escalation according to policy.
    - Conflict records include the actors involved, affected objects, timestamps, competing intents, and chosen resolution path.
    - Family-specific policies can define stronger approval requirements for regulated or high-risk flows.
    - The default v1 conflict matrix distinguishes mergeable planning objects, append-only artifacts, append-only KPI or telemetry observations, serial-controlled policies or budgets or approvals or org topology, and never-auto-merge regulated high-risk records.
  - Negative Tests (expected to FAIL):
    - Last-writer-wins on business-critical shared state without policy or audit trail fails concurrency tests.
    - Artifacts or KPI observations overwritten in place rather than versioned append-only fail concurrency tests.
    - A blocked conflict that silently disappears from the system without resolution evidence fails incident tests.

- AC-7: The platform must implement layered memory, with clear separation between working memory, episodic memory, semantic memory, and archive.
  - Positive Tests (expected to PASS):
    - Active workflow context is stored in bounded working memory with explicit TTL and size limits.
    - Completed runs, cycle summaries, and incident histories are stored as episodic memory with retrieval metadata.
    - Reusable company knowledge such as policies, playbooks, role charters, and proven patterns is stored as semantic memory.
    - Archived records remain queryable but do not automatically pollute active working context.
    - Retrieval that influences authoritative state updates records company scope, org version, workflow type, retrieval reason, and cited memory identifiers.
  - Negative Tests (expected to FAIL):
    - A company instance that must rely on unbounded prompt stuffing instead of memory layers fails memory tests.
    - Semantic or archived memory influencing authoritative state updates without current approval state or provenance fails retrieval tests.
    - Archived or stale guidance automatically overriding current approved policy without provenance fails retrieval tests.

- AC-8: The platform must enforce budgets and resource controls across companies, agents, workflows, and tools.
  - Positive Tests (expected to PASS):
    - Budget models can track and enforce token usage, provider spend, runtime duration, human review slots, artifact volume, and optional external-tool quotas.
    - Budget policies support tiered responses including `warn`, `degrade`, `gate`, and `hard_stop`.
    - Workflows can degrade gracefully from high-cost to low-cost modes according to policy for low-risk drafting or synthesis work, while preserving critical gates.
    - Users can inspect budget consumption and remaining allowance at company, workflow, and agent level.
  - Negative Tests (expected to FAIL):
    - A company can exceed configured hard limits without alerts, throttling, or blocking.
    - Critical review roles being silently skipped only because cheaper execution paths were selected fails budget-policy tests.

- AC-9: The platform must reduce hallucination risk through grounding, schema validation, policy checks, and evidence-gated completion.
  - Positive Tests (expected to PASS):
    - High-stakes outputs require grounded inputs, source provenance, and explicit evidence attachments before completion.
    - Policy validators can reject unsupported claims, impossible state transitions, schema-invalid outputs, and missing required evidence.
    - Completion states include `awaiting_evidence`, `review_required`, `blocked`, and `completed`, with explicit rationale.
  - Negative Tests (expected to FAIL):
    - A run can move directly from `running` to `completed` despite unmet acceptance checks or missing evidence.
    - Unsupported claims that lack provenance but are accepted into authoritative company state fail grounding tests.

- AC-10: The platform must support multimodal artifact processing and multimodal feedback loops where company family and workflow require it.
  - Positive Tests (expected to PASS):
    - The system can register and track multimodal artifacts such as images, decks, spreadsheets, mockups, logs, transcripts, and media outputs with stable artifact IDs, content fingerprints, and lineage metadata.
    - Review flows can attach multimodal feedback and feed it back into the appropriate workflow stage or correction queue.
    - User-facing companies can require artifact-specific review gates, such as screenshots, decks, or asset inspections, and every sign-off record can resolve to the exact artifact version reviewed.
  - Negative Tests (expected to FAIL):
    - Multimodal artifacts stored outside the authoritative artifact registry but still used for sign-off fail validation.
    - Artifact feedback that cannot be traced back to the exact artifact version fails multimodal review tests.

- AC-11: The platform must support family-specific operating loops rather than a single generic dispatch lifecycle for all companies.
  - Positive Tests (expected to PASS):
    - Product companies support backlog, build, QA, telemetry, and polish cycles.
    - Project-delivery companies support pipeline, engagement, delivery, review, and client-acceptance cycles.
    - Regulated companies support planning, execution, risk/compliance review, approval, and audit cycles.
    - Content/studio companies support development, greenlight, production, post, release, and recap cycles.
  - Negative Tests (expected to FAIL):
    - A family-specific company generated without its required operating loop templates fails blueprint validation.
    - All companies sharing the same lifecycle semantics regardless of family fails operations-engine tests.

- AC-12: The platform must maintain a company and agent performance ledger that is traceable to runs, artifacts, budgets, and outcomes.
  - Positive Tests (expected to PASS):
    - `python -m opentower_cli performance --company-id <id>` returns scorecards for companies, roles, skills, and agents, including throughput, evidence completion rate, quality pass rate, budget burn, handoff quality, and KPI contribution.
    - Metrics can be computed by time window, cycle, workflow, and org version.
    - Promotion and reorg recommendations can cite exact ledger evidence.
  - Negative Tests (expected to FAIL):
    - Scorecards derived only from agent prose without structured evidence, cost, or outcome data fail performance tests.
    - Recommendations without confidence or traceability fail governance validation.

- AC-13: The platform must support controlled organizational evolution with human-governed proposals, approvals, rollbacks, and org-version history.
  - Positive Tests (expected to PASS):
    - `python -m opentower_cli propose-reorg --company-id <id>` emits proposals for promotion, replacement, merge, split, boundary changes, or control-role insertion with rationale and expected KPI impact.
    - `approve-reorg` creates a new org version while preserving the previous version and rollback path.
    - Low-confidence proposals remain recommendations rather than auto-applied changes.
  - Negative Tests (expected to FAIL):
    - Org topology mutating silently as a side effect of normal workflow execution fails governance tests.
    - Reorg proposals without evidence, impact reasoning, or rollback steps fail approval validation.

- AC-14: The platform must expose a control plane for company lifecycle, inspection, governance, and debugging.
  - Positive Tests (expected to PASS):
    - CLI and API both support at least: architecture discovery, blueprint generation, instantiation, operate-cycle execution, run inspection, memory inspection, budget inspection, artifact inspection, performance inspection, evidence review, reference promotion, and reorg governance.
    - API responses are instance-aware and return stable identifiers for companies, org versions, runs, proposals, memories, and artifacts.
  - Negative Tests (expected to FAIL):
    - A lifecycle action available only in CLI or only in API fails parity checks.
    - Control-plane endpoints returning repo-global demo data instead of instance-scoped data fail integration tests.

- AC-15: The platform must provide observability, replay, and recovery capabilities for complex multi-agent business flows.
  - Positive Tests (expected to PASS):
    - Operators can inspect workflow traces, budget traces, conflict records, memory usage, artifact lineages, and state transitions for a given run or cycle.
    - Failed or interrupted runs can be resumed or replayed from a stable checkpoint with explicit replay provenance.
    - Incident summaries capture root cause, affected state, resolution action, and follow-up tasks.
  - Negative Tests (expected to FAIL):
    - A failed cycle that cannot be resumed, replayed, or inspected fails reliability tests.
    - State corruption without checkpointing or recovery strategy fails disaster-recovery tests.

- AC-16: The platform must ship with staged validation, simulation, and safety checks before broad rollout.
  - Positive Tests (expected to PASS):
    - Test suites cover compile -> instantiate -> operate -> conflict -> evidence gate -> performance -> reorg -> replay flow with fake or deterministic execution clients where needed.
    - Simulation scenarios can inject conflict, budget exhaustion, stale memory retrieval, hallucinated evidence, and missing multimodal artifacts.
    - Rollout can be gated through demo fixtures, shadow mode, and limited company-family activation.
  - Negative Tests (expected to FAIL):
    - Major lifecycle paths missing deterministic tests fail release-readiness checks.
    - New company-family activation without simulation coverage fails rollout policy checks.

## Path Boundaries

Path boundaries define the acceptable range of implementation quality and choices.

### Upper Bound (Maximum Acceptable Scope)

The implementation provides a versioned architecture-discovery engine, exemplar library, blueprint compiler, instance runtime, collaboration kernel, conflict-resolution layer, memory hierarchy, budget controller, grounding/evidence gate, multimodal artifact plane, family-specific operating loops, performance ledger, reorg governance, observability/replay, CLI/API parity, and end-to-end test coverage. Generated companies are explainable, auditable, and adaptable without relying on repo-global demo assumptions.

### Lower Bound (Minimum Acceptable Scope)

The implementation provides a constrained but complete lifecycle for a small number of company families, with architecture discovery, instance isolation, authoritative shared-state contracts, basic conflict controls, layered memory, budget enforcement, evidence-backed completion, multimodal artifact registry, performance scorecards, reorg proposals, and lifecycle tests. V1 may begin with three first-class family tracks and a provisional seed library extracted from current demos, but none of the critical system concerns can be ignored entirely.

### Allowed Choices

- Can use:
  - Python 3.11+
  - YAML, JSON, TOML, and typed Python dataclasses or schema libraries
  - SQLite in v1 if it is instance-scoped, versioned, and wrapped behind clear repository interfaces
  - Append-only event logs plus materialized views for collaboration state
  - Bounded vector or retrieval indexes for semantic and episodic memory
  - Existing OpenTower runtime modules as migration seeds
  - Fake execution clients, deterministic seeds, and simulation fixtures for tests
- Cannot use:
  - repo-global mutable state as the long-term source of truth for generated companies
  - prompt-only hidden state as the sole coordination mechanism
  - unbounded shared memory without ownership, retention rules, or provenance
  - completion semantics that ignore evidence and review results
  - blind copying of reference companies without adaptation rationale
  - silent conflict overwrites or silent org mutation

## Feasibility Hints and Suggestions

> **Note**: This section is for reference and understanding only. These are conceptual suggestions, not prescriptive requirements.

### Conceptual Approach

One viable implementation path is:

1. Build an architecture-discovery engine that selects a company family and optional reference exemplars from structured brief features.
2. Compile a company blueprint with explicit charters, decision rights, KPI contracts, evidence contracts, memory policy, and budget policy.
3. Instantiate that blueprint into an instance-scoped runtime with:
   - authoritative state store
   - event log
   - materialized read models
   - artifact registry
   - memory registry
   - budget ledger
4. Run all workflows through a collaboration kernel:
   - typed tasks
   - state reads through materialized views
   - writes through ownership-aware commands or events
   - conflict policy on overlapping writes
5. Gate run completion through evidence validators and review policies.
6. Continuously compute performance scorecards and generate governed reorg proposals.
7. Promote sufficiently good companies into the reference-company library with immutable provenance.

A practical collaboration-state pattern for v1 is:

- append-only event log as the audit spine
- typed domain objects as the authoritative state contract
- materialized views for agent-facing consumption
- explicit write ownership and merge rules
- checkpointing for replay and recovery

Default v1 conflict policy matrix:

- planning, backlog, and draft recommendation objects: field-level merge when ownership does not collide
- artifacts: append-only new version rather than in-place overwrite
- KPI snapshots, telemetry, and observations: append-only with source provenance
- policies, budgets, approvals, and org topology: serial owner or reviewed command only
- regulated or otherwise high-risk records: no automatic merge path

Default v1 budget-control tiers:

- `warn`: surface budget pressure without changing execution
- `degrade`: switch low-risk drafting or synthesis to cheaper execution paths
- `gate`: require human approval before the next expensive action
- `hard_stop`: block execution for configured high-cost or high-risk classes

### V1 Rollout Recommendation

Start with family tracks that can be grounded in the current repository rather than a broad clean-sheet taxonomy:

- interactive product or studio companies, seeded from the current game company
- narrative or content studio companies, seeded from the current film company
- regulated analysis or risk companies, seeded from the current finance company

Project-delivery and operations-heavy families should remain planned but deferred until the collaboration kernel, evidence gate, budget control, and replay model are stable. Current `org/company.yaml` and `org/skills.yaml` assets should be lifted into provisional reference packages and deterministic fixtures, not carried forward as repo-global runtime state.

### Relevant References

- `runtime/opentower_cli/workflow_executor.py` - current stage-based execution flow and transcript generation
- `runtime/opentower_cli/db.py` - current persistence layer and run lifecycle storage
- `runtime/opentower_cli/queue_runtime.py` - current queued execution pattern
- `runtime/opentower_cli/task_router.py` - current routing concept that can evolve into architecture discovery
- `runtime/opentower_cli/api_server.py` - existing control-plane seed for instance-aware APIs
- `runtime/opentower_cli/provider_runtime.py` - provider abstraction and execution readiness concepts
- `runtime/opentower_cli/presentation_assets.py` - current artifact-generation pattern useful for artifact registry design
- `org/company.yaml` - current static company topology seed
- `org/skills.yaml` - current static workflow and acceptance-check seed
- `plans/opentower-platform-plan.md` - prior platform plan that already covers families, exemplars, and instance runtime direction

## Dependencies and Sequence

### Milestones

0. Milestone 0: Baseline extraction and migration wedge
   - Phase A: Audit repo-global assumptions, hardcoded routing, and shared production paths
   - Phase B: Package current game, film, and finance demos as provisional reference seeds and deterministic fixtures
   - Phase C: Define a compatibility adapter so the current department-based runtime can coexist with instance-scoped company runtimes during migration

1. Milestone 1: Platform contracts and operating-model taxonomy
   - Phase A: Define v1 company-family taxonomy and applicability boundaries
   - Phase B: Define reference-company promotion criteria and exemplar metadata
   - Phase C: Define schemas for architecture discovery, blueprint, instance, memory, artifacts, budgets, conflicts, performance, and reorg

2. Milestone 2: Collaboration kernel and platform runtime model
   - Phase A: Design authoritative shared-state model and ownership rules
   - Phase B: Design conflict detection and resolution policy model
   - Phase C: Design memory hierarchy, retention policy, and retrieval contracts
   - Phase D: Design budget and policy enforcement model

3. Milestone 3: Discovery, blueprint, and instantiation
   - Phase A: Implement brief normalization and architecture discovery
   - Phase B: Implement exemplar matching and adaptation rationale
   - Phase C: Implement blueprint compilation
   - Phase D: Implement instance creation, versioning, and isolation

4. Milestone 4: Operations engine and run-state hardening
   - Phase A: Implement family-specific operating-loop templates
   - Phase B: Refactor runtime to execute against instance state instead of repo-global demo state
   - Phase C: Implement evidence-backed run state machine and review gates

5. Milestone 5: Multimodal, grounding, and safety controls
   - Phase A: Implement artifact registry and multimodal feedback loop
   - Phase B: Implement grounding validators, policy checks, and hallucination-resistant completion rules
   - Phase C: Add budget, timeout, and escalation circuit breakers

6. Milestone 6: Ledger, governance, and adaptation
   - Phase A: Implement performance ledger and KPI adapters
   - Phase B: Implement reorg proposal, approval, apply, and rollback flow
   - Phase C: Implement reference-company promotion, indexing, and inspection

7. Milestone 7: Control plane, replay, and validation
   - Phase A: Add CLI/API parity for lifecycle, inspection, and governance
   - Phase B: Add observability, checkpoints, replay, and incident reporting
   - Phase C: Add deterministic tests, simulations, and staged rollout controls

## Task Breakdown

Each task must include exactly one routing tag:
- `coding`: implemented by the coding agent
- `analyze`: executed by a review or analysis agent

| Task ID | Description | Target AC | Tag (`coding`/`analyze`) | Depends On |
|---------|-------------|-----------|----------------------------|------------|
| task00 | Audit current repo-global assumptions, hardcoded department routing, and shared production paths; publish a migration map | AC-3, AC-4, AC-14 | analyze | - |
| task01 | Package current game, film, and finance demos as provisional reference seeds and deterministic simulation fixtures | AC-2, AC-16 | coding | task00 |
| task1 | Define v1 company-family taxonomy, applicability boundaries, and mapping from current demo seeds to family tracks | AC-1, AC-11 | analyze | task00 |
| task2 | Define reference-company promotion criteria, exemplar metadata, and provenance rules | AC-2 | analyze | task1 |
| task3 | Design architecture-discovery schema, rationale format, and deterministic selection behavior | AC-1, AC-3 | analyze | task1, task2 |
| task4 | Design collaboration-kernel state contracts, ownership rules, and materialized-view model | AC-5 | analyze | task3 |
| task5 | Design conflict detection and resolution policy model, including the default object-class conflict matrix | AC-6 | analyze | task4 |
| task6 | Design memory hierarchy, retention policy, retrieval contracts, and authoritative-write guardrails | AC-7 | analyze | task4 |
| task7 | Design budget, quota, timeout, escalation, and budget-tier policy model with gate-preservation rules | AC-8 | analyze | task4 |
| task8 | Design grounding, evidence, and hallucination-prevention validators | AC-9 | analyze | task4, task6 |
| task9 | Design multimodal artifact registry and feedback loop contracts, including identity, lineage, and review coverage | AC-10 | analyze | task4, task8 |
| task10 | Implement architecture discovery and exemplar matching | AC-1, AC-2, AC-3 | coding | task01, task2, task3 |
| task11 | Implement blueprint compilation and schema validation | AC-3 | coding | task10 |
| task12 | Implement instance creation, org versioning, isolated storage roots, and migration-compatible runtime adapters | AC-4 | coding | task00, task11 |
| task13 | Implement collaboration kernel with authoritative state objects and versioned writes | AC-5 | coding | task4, task12 |
| task14 | Implement conflict detection, safe-merge, escalation, and audit records | AC-6 | coding | task5, task13 |
| task15 | Implement working, episodic, semantic, and archive memory layers | AC-7 | coding | task6, task13 |
| task16 | Implement budget controllers, circuit breakers, and budget inspection surfaces | AC-8, AC-14 | coding | task7, task12, task13 |
| task17 | Implement evidence validators, grounding checks, and gated run-state transitions | AC-9 | coding | task8, task13, task15 |
| task18 | Implement multimodal artifact registry, lineage tracking, and review ingestion | AC-10 | coding | task9, task17 |
| task19 | Implement family-specific operating-loop templates and runtime binding | AC-11 | coding | task1, task12, task13 |
| task20 | Implement performance ledger, KPI adapters, and scorecard APIs | AC-12, AC-14 | coding | task16, task17, task19 |
| task21 | Implement reorg proposal, approval, apply, rollback, and org-version history | AC-13 | coding | task20 |
| task22 | Implement reference-company promotion, indexing, and inspection flows | AC-2, AC-14 | coding | task20, task21 |
| task23 | Implement CLI/API lifecycle parity, memory inspection, artifact inspection, and budget inspection | AC-14 | coding | task12, task16, task18, task20, task22 |
| task24 | Implement checkpoints, replay, and incident reporting | AC-15 | coding | task13, task14, task17, task23 |
| task25 | Add deterministic lifecycle tests, simulation scenarios, staged rollout controls, and current-demo migration fixtures | AC-16 | coding | task01, task23, task24 |
| task26 | Produce operator docs and review-ready implementation notes | AC-14, AC-15, AC-16 | coding | task25 |

## Implementation Deliberation

### Agreements

- The platform must treat architecture discovery as a first-class concern rather than burying it inside prompt wording.
- The strongest long-term generator will combine company-family priors with promoted internal reference companies.
- Multi-agent coordination cannot rely on prompt-only memory; it needs authoritative state contracts, audit trails, and ownership rules.
- Evidence-backed completion is mandatory. Workflow termination is not the same as business completion.
- Budgeting, grounding, and replay are core runtime features, not polish work.

### Resolved Disagreements

- Shared State Model: An unstructured shared workspace would be faster to prototype, but a typed event-log-plus-materialized-view model is safer for complex business flows. Chosen resolution: typed authoritative state with append-only provenance and bounded materialized views.
- Conflict Resolution Strictness: Fully automatic merging would reduce friction, but it is too risky for high-impact business objects. Chosen resolution: safe merge only for policy-approved fields, otherwise escalate or queue review.
- Memory Scope: A single memory pool would be simpler, but it creates drift and stale-context risk. Chosen resolution: separate working, episodic, semantic, and archive layers with distinct retention and retrieval rules.
- Budget Governance: Pure advisory budgets are easy to ship, but hard limits are necessary for stable operations. Chosen resolution: support both advisory and hard-stop policies, with hard stops required for critical spend and runtime classes.
- Reference Library Quality Bar: A single undifferentiated reference library would grow faster, but it would contaminate future generation with weak exemplars. Chosen resolution: keep separate `provisional_reference` and `promoted_reference` levels, and reserve strong-default reuse for promoted references only.

### Convergence Status

- Final Status: `converged`

## Pending User Decisions

- DEC-1: Which company families must be first-class in v1
  - Coding-agent position: Start with three families that already have repo-grounded seeds: interactive product/studio, narrative/content studio, and regulated analysis/risk.
  - Codex Position: Same, and defer project-delivery plus operations-heavy families until the collaboration kernel and evidence model are stable.
  - Tradeoff Summary: More families improve flexibility, but grounding v1 in current high-detail seeds reduces migration risk and keeps family support deep enough to matter.
  - Decision Status: `PENDING`

- DEC-2: Whether `discover-architecture` should be explicit or mandatory-but-implicit
  - Coding-agent position: Prefer explicit command plus implicit Step 0 inside `create-company`.
  - Codex Position: Same; explicit surfaces help debugging and governance.
  - Tradeoff Summary: Explicit commands improve inspectability; implicit embedding improves ergonomics.
  - Decision Status: `PENDING`

- DEC-3: What evidence threshold should be required before a company can be promoted into the reference-company library
  - Coding-agent position: Use the default promotion bar in this plan: at least 3 completed cycles, at least 2 distinct objective types, at least 90% evidence completion, no unresolved P1 incident, and explicit human sign-off.
  - Codex Position: Same; companies below that bar can still exist as `provisional_reference` seeds but should not become strong priors.
  - Tradeoff Summary: Lower thresholds grow the library faster but risk poisoning future generation with weak exemplars; higher thresholds protect quality but slow library growth.
  - Decision Status: `PENDING`

- DEC-4: Whether budget policies in v1 are advisory-only, mixed, or hard-stop by default
  - Coding-agent position: Mixed model with explicit `warn`, `degrade`, `gate`, and `hard_stop` tiers, plus hard stops for high-cost or high-risk resources.
  - Codex Position: Same, because budget observability without enforcement is too weak and quality or compliance gates must survive budget pressure.
  - Tradeoff Summary: Hard stops improve safety but can interrupt runs; advisory mode is smoother but less controllable; a tiered model keeps degradation explicit instead of ad hoc.
  - Decision Status: `PENDING`

- DEC-5: Whether multimodal support is first-class for all companies or only for families that need it
  - Coding-agent position: First-class platform capability, required only by relevant families.
  - Codex Position: Same; build it once, enforce it selectively.
  - Tradeoff Summary: Platform-wide support simplifies architecture, but universal mandatory use would add overhead where not needed.
  - Decision Status: `PENDING`

## Implementation Notes

### Code Style Requirements

- Implementation code and comments must NOT contain plan-specific terminology such as "AC-", "Milestone", "Step", "Phase", or similar workflow markers
- These terms are for plan documentation only, not for the resulting codebase
- Use descriptive, domain-appropriate naming in code instead

- Runtime code should not hardcode `game`, `finance`, or `film` as mandatory departments, nor assume one universal company topology.
- Current game, film, and finance demos should be preserved as deterministic fixtures or provisional reference seeds during migration, not kept as repo-global runtime state.
- The reference-company library should distinguish `provisional_reference` seeds from `promoted_reference` exemplars, and promoted references should be immutable snapshots or versioned exemplars rather than mutable live instances.
- Shared business state should be stored through authoritative typed records with ownership, provenance, and versioning.
- Conflict handling should follow an object-class policy: planning objects may merge under ownership rules, artifacts and telemetry append new versions, and policies or budgets or approvals or org topology require serial owner or reviewed commands.
- Memory retrieval must record provenance and retrieval reason whenever retrieved knowledge influences authoritative state updates, and semantic or archived memory must not update authoritative state unless it is approved and current for that company and org version.
- Working memory should remain bounded by TTL and size, while archive remains read-only by default.
- Budget policy should be explicit and tiered across `warn`, `degrade`, `gate`, and `hard_stop`, and quality or compliance or evidence gates must not be skipped during degradation.
- Completion status must be gated by required evidence, reviews, and policy validation rather than by final LLM output alone.
- Multimodal artifacts must be versioned, fingerprinted, lineage-aware, and tied to review records plus exact sign-off provenance.
- Performance outputs and reorg recommendations must always be traceable back to runs, artifacts, budgets, and explicit evidence.
