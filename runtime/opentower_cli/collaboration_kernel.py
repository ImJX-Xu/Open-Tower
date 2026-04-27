from __future__ import annotations

from collections import defaultdict
import json
import shutil
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from .config_loader import ConfigError, validate_repository_integrity
from .migration_adapter import _runtime_departments
from .runtime_layout import RuntimeLayout
from .schema_validator import validate_payload


AUTHORITATIVE_RECORD_TYPES = {
    "objective": "objectives.json",
    "backlog_item": "backlog-items.json",
    "policy_record": "policies.json",
    "org_shape_record": "org-shapes.json",
    "approval_record": "approvals.json",
    "artifact_record": "artifacts.json",
    "tooling_remediation_record": "tooling-remediations.json",
    "tool_resolution_record": "tool-resolutions.json",
    "tool_output_record": "tool-outputs.json",
    "kpi_snapshot": "kpi-snapshots.json",
    "run_outcome": "run-outcomes.json",
    "checkpoint_record": "checkpoints.json",
    "replay_lineage_record": "replay-lineages.json",
    "resume_lineage_record": "resume-lineages.json",
    "incident_record": "incidents.json",
}
GOVERNED_DIRECT_WRITE_RECORD_TYPES = {"policy_record", "org_shape_record"}
CURRENT_STATE_RECORD_TYPES = {"objective", "backlog_item", "policy_record", "org_shape_record"}
CONFLICT_POLICY_BY_RECORD_TYPE = {
    "objective": "mergeable_planning",
    "backlog_item": "mergeable_planning",
    "policy_record": "serial_controlled",
    "approval_record": "serial_controlled",
    "artifact_record": "append_only_artifact",
    "tooling_remediation_record": "append_only_observation",
    "tool_resolution_record": "append_only_observation",
    "tool_output_record": "append_only_observation",
    "kpi_snapshot": "append_only_observation",
    "run_outcome": "regulated_high_risk",
    "checkpoint_record": "append_only_observation",
    "replay_lineage_record": "append_only_observation",
    "resume_lineage_record": "append_only_observation",
    "incident_record": "serial_controlled",
}
CONFLICT_POLICY_STRENGTH = {
    "append_only_observation": 0,
    "append_only_artifact": 0,
    "mergeable_planning": 1,
    "serial_controlled": 2,
    "regulated_high_risk": 3,
}
FAMILY_CONFLICT_POLICY_OVERRIDES = {
    "regulated_analysis_risk": {
        "objective": "regulated_high_risk",
        "backlog_item": "regulated_high_risk",
        "policy_record": "regulated_high_risk",
        "approval_record": "regulated_high_risk",
    }
}
MEMORY_LAYER_POLICIES = {
    "working": "ttl:24h",
    "episodic": "retain:last_30_runs",
    "semantic": "approved_until_superseded",
    "archive": "immutable",
}
DEFAULT_BUDGET_LIMITS = {
    "tokens": 40000.0,
    "provider_spend": 25.0,
    "runtime_seconds": 600.0,
    "human_review_slots": 10.0,
    "artifact_volume": 200.0,
    "external_tool_quota": 25.0,
}
BUDGET_BLOCKING_STATES = {"gated", "stopped"}
RUN_OUTCOME_ALLOWED_TRANSITIONS = {
    "running": {"awaiting_evidence", "review_required", "blocked"},
    "awaiting_evidence": {"awaiting_evidence", "review_required", "completed", "blocked"},
    "review_required": {"review_required", "completed", "blocked"},
    "completed": {"completed"},
    "blocked": {"blocked"},
}
RUN_OUTCOME_REQUIRED_PROVENANCE_FIELDS = (
    "run_id",
    "skill_id",
    "workflow_type",
    "semantic_retrieval_id",
    "artifact_ids",
)
PERFORMANCE_LEDGER_FILENAME = "performance-ledger.json"
BUDGET_CONSUMPTION_FILENAME = "budget-consumption.jsonl"
REORG_PROPOSALS_FILENAME = "reorg-proposals.json"
ORG_HISTORY_FILENAME = "org-history.json"
CHECKPOINT_SEQUENCE = {
    "dispatch": 10,
    "execution": 20,
    "review": 30,
    "incident": 40,
}
RUN_LINEAGE_DATA_FIELDS = (
    "replay_lineage_id",
    "resume_lineage_id",
    "replay_source_checkpoint_id",
    "resume_source_checkpoint_id",
    "replay_source_run_id",
    "resume_source_run_id",
    "recovery_strategy",
    "recovered_from_checkpoint_id",
    "recovery_context",
    "recovery_artifact_id",
)
RUN_LINEAGE_PROVENANCE_FIELDS = (
    "replay_lineage_id",
    "resume_lineage_id",
    "replay_source_checkpoint_id",
    "resume_source_checkpoint_id",
    "replay_source_run_id",
    "resume_source_run_id",
    "recovered_from_checkpoint_id",
    "recovery_artifact_id",
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_iso() -> str:
    return _utc_now().isoformat()


def _slugify(value: str) -> str:
    lowered = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
    return "-".join(part for part in lowered.split("-") if part) or "generated-company"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")


def _materialized_view(path: Path) -> dict[str, Any]:
    payload = _read_json(path, {"records": {}})
    if not isinstance(payload, dict):
        return {"records": {}}
    records = payload.get("records")
    if not isinstance(records, dict):
        payload["records"] = {}
    return payload


@dataclass(frozen=True)
class KernelContext:
    root: Path
    company_id: str
    org_version_id: str
    owner_role: str
    event_log: Path
    views_dir: Path
    conflicts_file: Path
    pending_proposals_file: Path
    governance_proposals_file: Path
    reorg_proposals_file: Path
    org_history_file: Path
    budgets_file: Path
    budget_consumption_log: Path
    artifact_registry_file: Path
    memory_root: Path
    retrieval_log: Path
    checkpoint_root: Path
    incident_root: Path
    blueprint: dict[str, Any]

    def view_path(self, record_type: str) -> Path:
        return self.views_dir / AUTHORITATIVE_RECORD_TYPES[record_type]


@dataclass(frozen=True)
class PerformanceFilters:
    since_utc: str | None = None
    until_utc: str | None = None
    cycle_id: str | None = None
    workflow_type: str | None = None
    role_id: str | None = None
    skill_id: str | None = None
    agent_id: str | None = None
    org_version_id: str | None = None


def _kernel_root(layout: RuntimeLayout) -> Path:
    if layout.company_root is not None:
        return layout.company_root / "collaboration-kernel"
    return layout.root / "production" / "collaboration-kernel"


def _performance_ledger_path(ctx: KernelContext) -> Path:
    return ctx.views_dir / PERFORMANCE_LEDGER_FILENAME


def _budget_consumption_path(ctx: KernelContext) -> Path:
    return ctx.budget_consumption_log


def _memory_root(layout: RuntimeLayout) -> Path:
    if layout.company_root is not None:
        return layout.company_root / "memories"
    return layout.root / "production" / "memories"


def _org_version_id(layout: RuntimeLayout, org_version_id: str | None = None) -> str:
    if org_version_id and str(org_version_id).strip():
        return str(org_version_id).strip()
    if layout.company_root is None:
        return "repo-global-v1"
    payload = _read_json(layout.company_root / "active-org-version.json", {})
    return str(payload.get("org_version_id", "v1"))


def _load_blueprint(layout: RuntimeLayout, *, org_version_id: str | None = None) -> dict[str, Any]:
    if layout.company_root is None:
        return {}
    active_version = _org_version_id(layout, org_version_id)
    versioned = layout.company_root / "org-versions" / active_version / "blueprint.json"
    if versioned.exists():
        return _read_json(versioned, {})
    return _read_json(layout.company_root / "blueprint.json", {})


def _selected_family(ctx: KernelContext) -> str:
    return str(ctx.blueprint.get("selected_family") or ctx.blueprint.get("proposed_family") or "").strip()


def _conflict_policy_metadata(ctx: KernelContext, record_type: str) -> dict[str, str]:
    base_policy = CONFLICT_POLICY_BY_RECORD_TYPE.get(record_type, "serial_controlled")
    selected_family = _selected_family(ctx)
    override_policy = FAMILY_CONFLICT_POLICY_OVERRIDES.get(selected_family, {}).get(record_type)
    effective_policy = base_policy
    policy_source = "default_matrix"
    if isinstance(override_policy, str):
        if CONFLICT_POLICY_STRENGTH.get(override_policy, 0) >= CONFLICT_POLICY_STRENGTH.get(base_policy, 0):
            effective_policy = override_policy
            if override_policy != base_policy:
                policy_source = "family_override"
    metadata = {
        "base_update_policy": base_policy,
        "update_policy": effective_policy,
        "policy_source": policy_source,
    }
    if selected_family:
        metadata["selected_family"] = selected_family
    return metadata


def _ensure_budget_file(ctx: KernelContext) -> None:
    if ctx.budgets_file.exists():
        return
    _write_json(ctx.budgets_file, _default_budget_payload(ctx))


def _default_budget_payload(ctx: KernelContext) -> dict[str, Any]:
    return {
        "budgets": [
            {
                "budget_id": f"{ctx.company_id}:company:{ctx.company_id}:{resource_type}",
                "scope": "company",
                "scope_id": ctx.company_id,
                "resource_type": resource_type,
                "limit": limit,
                "current_usage": 0.0,
                "policy_tier": "warn",
                "owner_role": ctx.owner_role,
                "reset_window": "company_lifetime",
                "state": "healthy",
            }
            for resource_type, limit in DEFAULT_BUDGET_LIMITS.items()
        ]
    }


def _ensure_governance_file(ctx: KernelContext) -> None:
    if ctx.governance_proposals_file.exists():
        return
    _write_json(ctx.governance_proposals_file, {"proposals": {}})


def _ensure_reorg_files(ctx: KernelContext) -> None:
    if not ctx.reorg_proposals_file.exists():
        _write_json(ctx.reorg_proposals_file, {"proposals": {}})
    if not ctx.org_history_file.exists():
        _write_json(ctx.org_history_file, {"history": []})


def _checkpoint_file_path(ctx: KernelContext, checkpoint_id: str) -> Path:
    return ctx.checkpoint_root / f"{checkpoint_id}.json"


def _incident_file_path(ctx: KernelContext, incident_id: str) -> Path:
    return ctx.incident_root / f"{incident_id}.json"


def _run_record(ctx: KernelContext, run_id: str) -> dict[str, Any] | None:
    record = _materialized_view(ctx.view_path("run_outcome"))["records"].get(f"run-{run_id}")
    return record if isinstance(record, dict) else None


def _run_related_record_ids(ctx: KernelContext, *, run_id: str, record_type: str) -> list[str]:
    rows = _materialized_view(ctx.view_path(record_type))["records"].values()
    related: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        provenance = row.get("provenance", {})
        data = row.get("data", {})
        if isinstance(provenance, dict) and str(provenance.get("run_id", "")).strip() == run_id:
            related.append(str(row.get("record_id", "")).strip())
            continue
        if isinstance(data, dict) and str(data.get("run_id", "")).strip() == run_id:
            related.append(str(row.get("record_id", "")).strip())
    return _stable_unique_ids([record_id for record_id in related if record_id])


def _run_objective_context(ctx: KernelContext, *, run_id: str) -> dict[str, Any]:
    objective_ids = _run_related_record_ids(ctx, run_id=run_id, record_type="objective")
    objective_record: dict[str, Any] = {}
    if objective_ids:
        candidate = _materialized_view(ctx.view_path("objective"))["records"].get(objective_ids[0], {})
        if isinstance(candidate, dict):
            objective_record = candidate
    objective_data = objective_record.get("data", {}) if isinstance(objective_record, dict) else {}
    return {
        "objective_record_ids": objective_ids,
        "backlog_record_ids": _run_related_record_ids(ctx, run_id=run_id, record_type="backlog_item"),
        "department": str(objective_data.get("department", "")).strip(),
        "skill_id": str(objective_data.get("skill_id", "")).strip(),
        "objective": str(objective_data.get("objective", "")).strip(),
    }


def _run_lineage_metadata(existing: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(existing, dict):
        return {}, {}
    existing_data = existing.get("data", {})
    existing_provenance = existing.get("provenance", {})
    data_fields = {
        field: existing_data[field]
        for field in RUN_LINEAGE_DATA_FIELDS
        if isinstance(existing_data, dict) and field in existing_data
    }
    provenance_fields = {
        field: existing_provenance[field]
        for field in RUN_LINEAGE_PROVENANCE_FIELDS
        if isinstance(existing_provenance, dict) and field in existing_provenance
    }
    return data_fields, provenance_fields


def _checkpoint_sort_key(row: dict[str, Any]) -> tuple[datetime, int, str]:
    checkpoint_data = row.get("data", {})
    created_at = _parse_utc(str(checkpoint_data.get("created_at_utc", "")).strip())
    kind = str(checkpoint_data.get("checkpoint_kind", "")).strip()
    sequence = int(checkpoint_data.get("checkpoint_sequence", CHECKPOINT_SEQUENCE.get(kind, 0)) or 0)
    checkpoint_id = str(checkpoint_data.get("checkpoint_id", "")).strip()
    return (created_at, sequence, checkpoint_id)


def list_checkpoints(ctx: KernelContext, *, run_id: str | None = None) -> list[dict[str, Any]]:
    rows = [
        row
        for row in _materialized_view(ctx.view_path("checkpoint_record"))["records"].values()
        if isinstance(row, dict)
    ]
    if run_id is not None:
        rows = [row for row in rows if str(row.get("data", {}).get("run_id", "")).strip() == run_id]
    return sorted(rows, key=_checkpoint_sort_key)


def inspect_checkpoint(ctx: KernelContext, *, checkpoint_id: str) -> dict[str, Any]:
    record = _materialized_view(ctx.view_path("checkpoint_record"))["records"].get(checkpoint_id)
    if not isinstance(record, dict):
        raise ValueError(f"Checkpoint not found: {checkpoint_id}")
    payload = dict(record)
    storage_path = str(payload.get("data", {}).get("storage_path", "")).strip()
    if storage_path:
        checkpoint_path = Path(storage_path)
        if checkpoint_path.exists():
            payload["snapshot_file"] = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    return payload


def latest_recoverable_checkpoint(ctx: KernelContext, *, run_id: str) -> dict[str, Any]:
    recoverable = [
        row
        for row in list_checkpoints(ctx, run_id=run_id)
        if bool(row.get("data", {}).get("recoverable", False))
    ]
    if not recoverable:
        raise ValueError(f"No recoverable checkpoint found for run '{run_id}'")
    return recoverable[-1]


def _memory_sort_key(row: dict[str, Any]) -> tuple[datetime, str]:
    return (
        _parse_utc(str(row.get("created_at_utc")) if isinstance(row, dict) else None),
        str(row.get("memory_id", "")) if isinstance(row, dict) else "",
    )


def _semantic_memory_subject(payload: dict[str, Any]) -> str:
    retrieval_metadata = payload.get("retrieval_metadata", {})
    if not isinstance(retrieval_metadata, dict):
        retrieval_metadata = {}
    content = payload.get("content", {})
    if not isinstance(content, dict):
        content = {}
    explicit_subject = (
        str(retrieval_metadata.get("semantic_subject", "")).strip()
        or str(content.get("semantic_subject", "")).strip()
    )
    if explicit_subject:
        return explicit_subject
    source_record_ids = payload.get("source_record_ids", [])
    if isinstance(source_record_ids, list):
        for source_record_id in source_record_ids:
            normalized = str(source_record_id).strip()
            if normalized:
                return normalized
    memory_type = str(payload.get("memory_type", "")).strip() or "semantic"
    owner_scope = str(payload.get("owner_scope", "")).strip() or "system"
    return f"{memory_type}:{owner_scope}"


def _supersede_existing_semantic_entries(ctx: KernelContext, *, subject: str, replacement_memory_id: str, actor: str) -> None:
    for source_path in (ctx.memory_root / "semantic").glob("*.json"):
        payload = _read_json(source_path, {})
        if not isinstance(payload, dict):
            continue
        if str(payload.get("company_id", "")) != ctx.company_id:
            continue
        if str(payload.get("org_version_id", "")) != ctx.org_version_id:
            continue
        if str(payload.get("state", "")) != "semantic_approved":
            continue
        if _semantic_memory_subject(payload) != subject:
            continue
        payload["state"] = "semantic_superseded"
        payload["is_current"] = False
        payload["semantic_subject"] = subject
        payload["superseded_at_utc"] = _utc_now_iso()
        payload["superseded_by_memory_id"] = replacement_memory_id
        _write_json(source_path, payload)
        _append_event(
            ctx,
            event_type="memory_superseded",
            actor=actor,
            payload={
                "memory_id": payload.get("memory_id"),
                "semantic_subject": subject,
                "superseded_by_memory_id": replacement_memory_id,
            },
        )


def _budget_record_id(ctx: KernelContext, *, scope: str, scope_id: str, resource_type: str) -> str:
    return f"{ctx.company_id}:{scope}:{scope_id}:{resource_type}"


def _normalize_budget_row(ctx: KernelContext, row: dict[str, Any]) -> bool:
    changed = False
    scope = str(row.get("scope", "company")).strip() or "company"
    if row.get("scope") != scope:
        row["scope"] = scope
        changed = True
    scope_id = str(row.get("scope_id", "")).strip()
    if not scope_id:
        scope_id = ctx.company_id if scope == "company" else str(row.get("owner_role", ctx.owner_role)).strip() or ctx.owner_role
        row["scope_id"] = scope_id
        changed = True
    budget_id = _budget_record_id(ctx, scope=scope, scope_id=scope_id, resource_type=str(row.get("resource_type", "")))
    if row.get("budget_id") != budget_id:
        row["budget_id"] = budget_id
        changed = True
    if "policy_tier" not in row or "state" not in row:
        row["state"], row["policy_tier"] = _budget_state(
            float(row.get("current_usage", 0.0)),
            float(row.get("limit", 0.0)),
        )
        changed = True
    return changed


def _budget_payload(
    ctx: KernelContext,
    *,
    seed_defaults: bool = False,
    persist: bool = True,
) -> dict[str, Any]:
    default_payload = _default_budget_payload(ctx) if seed_defaults else {"budgets": []}
    payload = _read_json(ctx.budgets_file, default_payload)
    if not isinstance(payload, dict):
        payload = default_payload
    budgets = payload.get("budgets")
    changed = False
    if not isinstance(budgets, list):
        budgets = list(default_payload.get("budgets", []))
        payload["budgets"] = budgets
        changed = True
    for row in budgets:
        if isinstance(row, dict):
            changed = _normalize_budget_row(ctx, row) or changed
    if changed and persist:
        _write_json(ctx.budgets_file, payload)
    return payload


def _budget_scope_targets(
    ctx: KernelContext,
    *,
    workflow_id: str | None = None,
    agent_id: str | None = None,
    actor: str,
) -> list[dict[str, str]]:
    targets = [
        {"scope": "company", "scope_id": ctx.company_id, "owner_role": ctx.owner_role},
    ]
    if workflow_id:
        targets.append({"scope": "workflow", "scope_id": workflow_id, "owner_role": actor})
    if agent_id:
        targets.append({"scope": "agent", "scope_id": agent_id, "owner_role": agent_id})
    return targets


def _ensure_budget_record(
    ctx: KernelContext,
    *,
    payload: dict[str, Any],
    scope: str,
    scope_id: str,
    resource_type: str,
    owner_role: str,
) -> dict[str, Any]:
    budgets = payload.setdefault("budgets", [])
    for row in budgets:
        if not isinstance(row, dict):
            continue
        if str(row.get("scope")) == scope and str(row.get("scope_id")) == scope_id and str(row.get("resource_type")) == resource_type:
            _normalize_budget_row(ctx, row)
            return row
    record = {
        "budget_id": _budget_record_id(ctx, scope=scope, scope_id=scope_id, resource_type=resource_type),
        "scope": scope,
        "scope_id": scope_id,
        "resource_type": resource_type,
        "limit": DEFAULT_BUDGET_LIMITS.get(resource_type, 0.0),
        "current_usage": 0.0,
        "policy_tier": "warn",
        "owner_role": owner_role,
        "reset_window": "company_lifetime" if scope == "company" else "active_run",
        "state": "healthy",
    }
    budgets.append(record)
    return record


def _ensure_registry_files(ctx: KernelContext) -> None:
    ctx.root.mkdir(parents=True, exist_ok=True)
    ctx.views_dir.mkdir(parents=True, exist_ok=True)
    ctx.memory_root.mkdir(parents=True, exist_ok=True)
    ctx.checkpoint_root.mkdir(parents=True, exist_ok=True)
    ctx.incident_root.mkdir(parents=True, exist_ok=True)
    for layer in MEMORY_LAYER_POLICIES:
        (ctx.memory_root / layer).mkdir(parents=True, exist_ok=True)
    if not ctx.conflicts_file.exists():
        _write_json(ctx.conflicts_file, {"conflicts": []})
    if not ctx.pending_proposals_file.exists():
        _write_json(ctx.pending_proposals_file, {"proposals": {}})
    _ensure_governance_file(ctx)
    _ensure_reorg_files(ctx)
    if not ctx.artifact_registry_file.exists():
        _write_json(ctx.artifact_registry_file, {"artifacts": {}})
    for record_type in AUTHORITATIVE_RECORD_TYPES:
        path = ctx.view_path(record_type)
        if not path.exists():
            _write_json(path, {"records": {}})
    _ensure_budget_file(ctx)


def _seed_policy_records(ctx: KernelContext) -> None:
    if not ctx.blueprint:
        return
    policies_view = _materialized_view(ctx.view_path("policy_record"))
    if policies_view["records"]:
        return
    policy_payload = _policy_payload_from_blueprint(ctx.blueprint)
    policy_owner_role = _policy_owner_role_from_blueprint(ctx.blueprint, fallback=ctx.owner_role)
    upsert_authoritative_record(
        ctx,
        record_type="policy_record",
        record_id="policy-company-default",
        owner_role=policy_owner_role,
        actor="system",
        state="active",
        provenance={"source": "blueprint", "blueprint_id": ctx.blueprint.get("blueprint_id")},
        data=policy_payload,
    )
    write_memory_entry(
        ctx,
        layer="semantic",
        memory_type="semantic_approved",
        owner_scope=policy_owner_role,
        source_record_ids=["policy-company-default"],
        content=policy_payload,
        retrieval_metadata={"seeded_from": "blueprint"},
        state="semantic_approved",
    )


def _seed_org_shape_record(ctx: KernelContext) -> None:
    if not ctx.blueprint:
        return
    org_view = _materialized_view(ctx.view_path("org_shape_record"))
    if org_view["records"]:
        return
    org_payload = {
        "selected_family": _selected_family(ctx),
        "org_graph": ctx.blueprint.get("org_graph", {}),
        "role_charters": ctx.blueprint.get("role_charters", []),
        "decision_rights": ctx.blueprint.get("decision_rights", {}),
    }
    upsert_authoritative_record(
        ctx,
        record_type="org_shape_record",
        record_id="org-shape-current",
        owner_role=ctx.owner_role,
        actor="system",
        state="active",
        provenance={"source": "blueprint", "blueprint_id": ctx.blueprint.get("blueprint_id")},
        data=org_payload,
    )


def load_kernel(
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    *,
    org_version_id: str | None = None,
) -> KernelContext:
    company = company_cfg.get("company", {})
    company_name = str(company.get("name", "OpenTower")).strip() or "OpenTower"
    company_id = str(company.get("company_id", "")).strip() or _slugify(company_name)
    departments = company_cfg.get("departments", [])
    owner_role = "system"
    if departments and isinstance(departments[0], dict):
        owner_role = str(departments[0].get("owner", owner_role))
    resolved_org_version_id = _org_version_id(layout, org_version_id)
    ctx = KernelContext(
        root=_kernel_root(layout),
        company_id=company_id,
        org_version_id=resolved_org_version_id,
        owner_role=owner_role,
        event_log=_kernel_root(layout) / "events.jsonl",
        views_dir=_kernel_root(layout) / "views",
        conflicts_file=_kernel_root(layout) / "conflicts.json",
        pending_proposals_file=_kernel_root(layout) / "pending-proposals.json",
        governance_proposals_file=_kernel_root(layout) / "governance-proposals.json",
        reorg_proposals_file=_kernel_root(layout) / REORG_PROPOSALS_FILENAME,
        org_history_file=_kernel_root(layout) / ORG_HISTORY_FILENAME,
        budgets_file=_kernel_root(layout) / "budgets.json",
        budget_consumption_log=_kernel_root(layout) / BUDGET_CONSUMPTION_FILENAME,
        artifact_registry_file=(layout.company_root / "artifacts" / "registry.json") if layout.company_root else (layout.root / "production" / "artifact-registry.json"),
        memory_root=_memory_root(layout),
        retrieval_log=_memory_root(layout) / "retrieval-log.jsonl",
        checkpoint_root=layout.checkpoint_dir,
        incident_root=layout.incident_dir,
        blueprint=_load_blueprint(layout, org_version_id=resolved_org_version_id),
    )
    return ctx


def load_or_init_kernel(
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    *,
    org_version_id: str | None = None,
) -> KernelContext:
    ctx = load_kernel(layout, company_cfg, org_version_id=org_version_id)
    _ensure_registry_files(ctx)
    _seed_policy_records(ctx)
    _seed_org_shape_record(ctx)
    return ctx


def _company_root_from_ctx(ctx: KernelContext) -> Path:
    company_root = ctx.root.parent
    if not (company_root / "instance.json").exists():
        raise ValueError("Reorg operations require a materialized company runtime.")
    return company_root


def _active_org_version_payload(company_root: Path) -> dict[str, Any]:
    payload = _read_json(company_root / "active-org-version.json", {})
    return payload if isinstance(payload, dict) else {}


def _active_org_version_id(company_root: Path) -> str:
    return str(_active_org_version_payload(company_root).get("org_version_id", "v1")).strip() or "v1"


def _org_version_blueprint_path(company_root: Path, org_version_id: str) -> Path:
    return company_root / "org-versions" / org_version_id / "blueprint.json"


def _org_version_skill_catalog_path(company_root: Path, org_version_id: str) -> Path:
    path = company_root / "org-versions" / org_version_id / "skill-catalog.json"
    if path.exists():
        return path
    return company_root / "compatibility" / "skill-catalog.json"


def _load_org_version_snapshot(company_root: Path, org_version_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    blueprint_path = _org_version_blueprint_path(company_root, org_version_id)
    if blueprint_path.exists():
        blueprint = _read_json(blueprint_path, {})
    else:
        blueprint = _read_json(company_root / "blueprint.json", {})
    skill_catalog = _read_json(_org_version_skill_catalog_path(company_root, org_version_id), {"skills": []})
    if not isinstance(blueprint, dict):
        blueprint = {}
    if not isinstance(skill_catalog, dict):
        skill_catalog = {"skills": []}
    return blueprint, skill_catalog


def _reorg_proposals(ctx: KernelContext) -> dict[str, Any]:
    payload = _read_json(ctx.reorg_proposals_file, {"proposals": {}})
    if not isinstance(payload, dict):
        payload = {"proposals": {}}
    proposals = payload.get("proposals")
    if not isinstance(proposals, dict):
        payload["proposals"] = {}
    return payload


def _org_history_payload(ctx: KernelContext) -> dict[str, Any]:
    payload = _read_json(ctx.org_history_file, {"history": []})
    if not isinstance(payload, dict):
        payload = {"history": []}
    history = payload.get("history")
    if not isinstance(history, list):
        payload["history"] = []
    return payload


def _ensure_org_history_seed(ctx: KernelContext) -> None:
    payload = _org_history_payload(ctx)
    history = payload.get("history", [])
    if history:
        return
    history.append(_active_org_history_entry(ctx))
    _write_json(ctx.org_history_file, payload)


def _active_org_history_entry(ctx: KernelContext) -> dict[str, Any]:
    company_root = _company_root_from_ctx(ctx)
    active_payload = _active_org_version_payload(company_root)
    return {
        "org_version_id": _active_org_version_id(company_root),
        "parent_org_version_id": None,
        "change_type": "instantiate_company",
        "status": str(active_payload.get("status", "active")).strip() or "active",
        "effective_at_utc": str(active_payload.get("effective_at_utc", "")).strip() or _utc_now_iso(),
        "proposal_id": None,
        "confidence": 1.0,
    }


def _next_org_version_id(company_root: Path) -> str:
    versions_root = company_root / "org-versions"
    max_version = 0
    if versions_root.exists():
        for path in versions_root.iterdir():
            name = path.name
            if path.is_dir() and name.startswith("v") and name[1:].isdigit():
                max_version = max(max_version, int(name[1:]))
    return f"v{max_version + 1}"


def _current_org_shape(ctx: KernelContext) -> dict[str, Any]:
    record = _materialized_view(ctx.view_path("org_shape_record"))["records"].get("org-shape-current")
    if not isinstance(record, dict):
        raise ValueError("Current org shape record is missing.")
    return record


def _default_reorg_scope_id(ctx: KernelContext, scope_type: str) -> str:
    if scope_type == "company":
        return ctx.company_id
    raise ValueError(f"An explicit scope_id is required for reorg evidence scope '{scope_type}'.")


def _select_scorecard_evidence(
    ctx: KernelContext,
    *,
    scope_type: str,
    scope_id: str | None,
    filters: PerformanceFilters,
) -> dict[str, Any]:
    resolved_scope_id = str(scope_id).strip() if scope_id is not None else _default_reorg_scope_id(ctx, scope_type)
    rows = performance_report(
        ctx,
        since_utc=filters.since_utc,
        until_utc=filters.until_utc,
        cycle_id=filters.cycle_id,
        workflow_type=filters.workflow_type,
        role_id=filters.role_id,
        skill_id=filters.skill_id,
        agent_id=filters.agent_id,
        org_version_id=filters.org_version_id,
    )
    selected = next(
        (
            row for row in rows
            if str(row.get("scope_type", "")).strip() == scope_type
            and str(row.get("scope_id", "")).strip() == resolved_scope_id
        ),
        None,
    )
    if not isinstance(selected, dict):
        raise ValueError(f"No performance scorecard found for scope {scope_type}:{resolved_scope_id}")
    return {
        "scope_type": scope_type,
        "scope_id": resolved_scope_id,
        "filters": _performance_filters_payload(filters),
        "scorecard": selected,
        "source_run_ids": list(selected.get("source_run_ids", [])),
        "source_artifact_ids": list(selected.get("source_artifact_ids", [])),
        "source_budget_ids": list(selected.get("source_budget_ids", [])),
        "source_budget_usage_ids": list(selected.get("source_budget_usage_ids", [])),
        "confidence": _safe_float(selected.get("confidence")),
    }


def _repo_root_for_validation() -> Path:
    return Path(__file__).resolve().parents[2]


def _runtime_configs_for_validation(
    *,
    company_id: str,
    blueprint: dict[str, Any],
    skill_catalog: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    skill_rows = skill_catalog.get("skills", []) if isinstance(skill_catalog, dict) else []
    if not isinstance(skill_rows, list):
        skill_rows = []
    departments, agents, escalation_path = _runtime_departments(blueprint, {"skills": skill_rows})

    company_cfg = {
        "company": {
            "name": blueprint.get("company_name", "Materialized Company"),
            "mode": "instance-generated",
            "company_id": company_id,
            "family": blueprint.get("selected_family", blueprint.get("proposed_family")),
        },
        "layers": [
            {
                "id": "instance-team",
                "name": "Instance Team",
                "agents": agents,
            }
        ],
        "coordination": {
            "escalation_path": escalation_path,
        },
        "departments": departments,
    }
    return company_cfg, {"skills": skill_rows}


def _validate_reorg_payload(payload: dict[str, Any]) -> None:
    validate_payload(_repo_root_for_validation(), "reorg", payload)


def _append_event(
    ctx: KernelContext,
    *,
    event_type: str,
    actor: str,
    payload: dict[str, Any],
    record_type: str | None = None,
    record_id: str | None = None,
) -> None:
    _append_jsonl(
        ctx.event_log,
        {
            "event_id": f"event-{uuid4().hex[:12]}",
            "timestamp_utc": _utc_now_iso(),
            "company_id": ctx.company_id,
            "org_version_id": ctx.org_version_id,
            "event_type": event_type,
            "actor": actor,
            "record_type": record_type,
            "record_id": record_id,
            "payload": payload,
        },
    )


def _parse_utc(value: str | None) -> datetime:
    if not value:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    return datetime.fromisoformat(value)


def _checkpoint_kind_base(checkpoint_kind: str) -> str:
    normalized = str(checkpoint_kind).strip() or "checkpoint"
    if normalized.startswith("review"):
        return "review"
    return normalized


def _artifacts_for_run(ctx: KernelContext, *, run_id: str) -> list[dict[str, Any]]:
    artifacts = [
        artifact
        for artifact in list_registered_artifacts(ctx)
        if _artifact_run_id(artifact) == run_id
    ]
    return sorted(
        artifacts,
        key=lambda row: (
            _parse_utc(str(row.get("created_at_utc", "")).strip()),
            str(row.get("artifact_id", "")).strip(),
        ),
    )


def emit_checkpoint(
    ctx: KernelContext,
    *,
    run_id: str,
    checkpoint_kind: str,
    actor: str,
    recoverable: bool | None = None,
) -> dict[str, Any]:
    run_record = _run_record(ctx, run_id)
    if not isinstance(run_record, dict):
        raise ValueError(f"Run outcome not found for checkpoint emission: {run_id}")
    run_data = run_record.get("data", {})
    run_provenance = run_record.get("provenance", {})
    stage_contract = _run_stage_contract(
        ctx,
        data=run_data if isinstance(run_data, dict) else {},
        provenance=run_provenance if isinstance(run_provenance, dict) else {},
        existing=run_record,
    )
    run_context = _run_objective_context(ctx, run_id=run_id)
    approval_record_ids = [
        str(record.get("record_id", "")).strip()
        for record in _approval_records_for_run(ctx, run_id)
        if isinstance(record, dict) and str(record.get("record_id", "")).strip()
    ]
    artifacts = _artifacts_for_run(ctx, run_id=run_id)
    artifact_ids = _stable_unique_ids(
        [str(item).strip() for item in (run_data.get("attached_artifact_ids", []) if isinstance(run_data, dict) else [])]
        + [str(item).strip() for item in (run_provenance.get("artifact_ids", []) if isinstance(run_provenance, dict) else [])]
        + [str(artifact.get("artifact_id", "")).strip() for artifact in artifacts]
    )
    completion_state = str(run_data.get("completion_state", run_record.get("state", ""))).strip() or str(run_record.get("state", "")).strip()
    checkpoint_id = f"checkpoint-{run_id}-{_slugify(checkpoint_kind)}"
    checkpoint_base = _checkpoint_kind_base(checkpoint_kind)
    checkpoint_sequence = CHECKPOINT_SEQUENCE.get(checkpoint_base, CHECKPOINT_SEQUENCE["incident"])
    agent_ids = _stable_unique_ids(
        [str(item).strip() for item in (run_data.get("agent_ids", []) if isinstance(run_data, dict) else []) if str(item).strip()]
    )
    if recoverable is None:
        recoverable = completion_state != "completed"
    checkpoint_group_id = f"checkpoint-{run_id}-{_slugify(checkpoint_kind)}"
    existing_same_kind = [
        row for row in list_checkpoints(ctx, run_id=run_id)
        if str(row.get("data", {}).get("checkpoint_kind", "")).strip() == checkpoint_kind
    ]
    checkpoint_attempt = len(existing_same_kind) + 1
    checkpoint_id = checkpoint_group_id if checkpoint_attempt == 1 else f"{checkpoint_group_id}-attempt-{checkpoint_attempt}"
    payload = {
        "checkpoint_id": checkpoint_id,
        "checkpoint_group_id": checkpoint_group_id,
        "checkpoint_attempt": checkpoint_attempt,
        "checkpoint_kind": checkpoint_kind,
        "checkpoint_base": checkpoint_base,
        "checkpoint_sequence": checkpoint_sequence,
        "created_at_utc": _utc_now_iso(),
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "run_id": run_id,
        "recoverable": bool(recoverable),
        "completion_state": completion_state,
        "review_status": str(run_data.get("review_status", "")).strip(),
        "selected_family": stage_contract["selected_family"],
        "loop_id": stage_contract["loop_id"],
        "stage_id": stage_contract["stage_id"],
        "cycle_id": stage_contract["cycle_id"],
        "dispatch_context": {
            "department": run_context["department"],
            "skill_id": run_context["skill_id"] or str(run_data.get("skill_id", "")).strip() or str(run_provenance.get("skill_id", "")).strip(),
            "objective": run_context["objective"],
            "workflow_type": str(run_data.get("workflow_type", "")).strip() or str(run_provenance.get("workflow_type", "")).strip(),
            "recovery_strategy": "restart_stage_from_checkpoint",
        },
        "storage_path": _checkpoint_file_path(ctx, checkpoint_id).as_posix(),
        "snapshot": {
            "run_record_id": str(run_record.get("record_id", "")).strip(),
            "objective_record_ids": run_context["objective_record_ids"],
            "backlog_record_ids": run_context["backlog_record_ids"],
            "approval_record_ids": approval_record_ids,
            "artifact_ids": artifact_ids,
            "artifact_lineages": [
                {
                    "artifact_id": str(artifact.get("artifact_id", "")).strip(),
                    "artifact_type": str(artifact.get("artifact_type", "")).strip(),
                    "lineage": _artifact_lineage_entries(artifact),
                }
                for artifact in artifacts
            ],
            "budget_states": collect_budget_states(ctx, workflow_id=run_id, agent_ids=agent_ids + [ctx.owner_role]),
            "policy_check_results": dict(run_data.get("policy_check_results", {})) if isinstance(run_data, dict) else {},
            "stage_required_artifacts": stage_contract["stage_required_artifacts"],
            "stage_required_reviews": stage_contract["stage_required_reviews"],
        },
    }
    _write_json(_checkpoint_file_path(ctx, checkpoint_id), payload)
    return upsert_authoritative_record(
        ctx,
        record_type="checkpoint_record",
        record_id=checkpoint_id,
        owner_role=str(run_record.get("owner_role", ctx.owner_role)).strip() or ctx.owner_role,
        actor=actor,
        state="active",
        provenance={
            "run_id": run_id,
            "checkpoint_kind": checkpoint_kind,
            "artifact_ids": artifact_ids,
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
        },
        data=payload,
        bypass_conflict_check=True,
    )


def attach_run_lineage(
    ctx: KernelContext,
    *,
    run_id: str,
    actor: str,
    lineage_kind: str,
    lineage_id: str,
    source_checkpoint_id: str,
    source_run_id: str,
) -> dict[str, Any]:
    run_record = _run_record(ctx, run_id)
    if not isinstance(run_record, dict):
        raise ValueError(f"Run outcome not found for lineage attachment: {run_id}")
    run_data = dict(run_record.get("data", {}))
    run_provenance = dict(run_record.get("provenance", {}))
    prefix = "replay" if lineage_kind == "replay" else "resume"
    run_data[f"{prefix}_lineage_id"] = lineage_id
    run_data[f"{prefix}_source_checkpoint_id"] = source_checkpoint_id
    run_data[f"{prefix}_source_run_id"] = source_run_id
    run_data["recovery_strategy"] = "restart_stage_from_checkpoint"
    run_provenance[f"{prefix}_lineage_id"] = lineage_id
    run_provenance[f"{prefix}_source_checkpoint_id"] = source_checkpoint_id
    run_provenance[f"{prefix}_source_run_id"] = source_run_id
    return upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id=f"run-{run_id}",
        owner_role=str(run_record.get("owner_role", ctx.owner_role)).strip() or ctx.owner_role,
        actor=actor,
        state=str(run_record.get("state", "active")).strip() or "active",
        provenance=run_provenance,
        data=run_data,
        bypass_conflict_check=True,
    )


def hydrate_run_from_checkpoint(
    ctx: KernelContext,
    *,
    target_run_id: str,
    source_checkpoint_id: str,
    actor: str,
    lineage_kind: str,
) -> dict[str, Any]:
    target_run = _run_record(ctx, target_run_id)
    if not isinstance(target_run, dict):
        raise ValueError(f"Run outcome not found for checkpoint hydration: {target_run_id}")
    checkpoint_record = inspect_checkpoint(ctx, checkpoint_id=source_checkpoint_id)
    checkpoint_data = checkpoint_record.get("data", {})
    if not isinstance(checkpoint_data, dict):
        checkpoint_data = {}
    snapshot = checkpoint_data.get("snapshot", {})
    if not isinstance(snapshot, dict):
        snapshot = {}

    source_artifact_ids = _stable_unique_ids(
        [str(item).strip() for item in snapshot.get("artifact_ids", []) if str(item).strip()]
    )
    source_approval_record_ids = _stable_unique_ids(
        [str(item).strip() for item in snapshot.get("approval_record_ids", []) if str(item).strip()]
    )
    recovery_context = {
        "restored_at_utc": _utc_now_iso(),
        "lineage_kind": lineage_kind,
        "source_checkpoint_id": source_checkpoint_id,
        "source_checkpoint_kind": str(checkpoint_data.get("checkpoint_kind", "")).strip(),
        "source_checkpoint_attempt": int(checkpoint_data.get("checkpoint_attempt", 1) or 1),
        "source_run_id": str(checkpoint_data.get("run_id", "")).strip(),
        "source_completion_state": str(checkpoint_data.get("completion_state", "")).strip(),
        "source_review_status": str(checkpoint_data.get("review_status", "")).strip(),
        "dispatch_context": dict(checkpoint_data.get("dispatch_context", {})),
        "stage_context": {
            "selected_family": str(checkpoint_data.get("selected_family", "")).strip(),
            "loop_id": str(checkpoint_data.get("loop_id", "")).strip(),
            "stage_id": str(checkpoint_data.get("stage_id", "")).strip(),
            "cycle_id": str(checkpoint_data.get("cycle_id", "")).strip(),
        },
        "approval_record_ids": source_approval_record_ids,
        "artifact_ids": source_artifact_ids,
        "artifact_lineages": list(snapshot.get("artifact_lineages", [])),
        "budget_states": dict(snapshot.get("budget_states", {})),
        "policy_check_results": dict(snapshot.get("policy_check_results", {})),
        "stage_required_artifacts": list(snapshot.get("stage_required_artifacts", [])),
        "stage_required_reviews": list(snapshot.get("stage_required_reviews", [])),
    }
    restore_path = ctx.checkpoint_root / f"restore-{target_run_id}-from-{source_checkpoint_id}.json"
    _write_json(restore_path, recovery_context)
    recovery_artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=restore_path,
        lineage={
            "run_id": target_run_id,
            "kind": f"{lineage_kind}_checkpoint_restore",
            "parents": source_artifact_ids,
            "source_checkpoint_id": source_checkpoint_id,
            "source_run_id": recovery_context["source_run_id"],
            "source_stage_id": recovery_context["stage_context"]["stage_id"],
            "source_cycle_id": recovery_context["stage_context"]["cycle_id"],
        },
        actor=actor,
    )
    run_data = dict(target_run.get("data", {}))
    run_provenance = dict(target_run.get("provenance", {}))
    rehydrated_approval_record_ids: list[str] = []
    attached_artifact_ids = _stable_unique_ids(
        [str(item).strip() for item in run_data.get("attached_artifact_ids", []) if str(item).strip()]
        + [recovery_artifact["artifact_id"]]
    )
    run_data["attached_artifact_ids"] = attached_artifact_ids
    run_data["recovered_from_checkpoint_id"] = source_checkpoint_id
    run_data["recovery_artifact_id"] = recovery_artifact["artifact_id"]
    recovery_context["rehydrated_approval_record_ids"] = rehydrated_approval_record_ids
    run_data["recovery_context"] = recovery_context
    run_provenance["artifact_ids"] = attached_artifact_ids
    run_provenance["recovered_from_checkpoint_id"] = source_checkpoint_id
    run_provenance["recovery_artifact_id"] = recovery_artifact["artifact_id"]
    hydrated_run = upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id=f"run-{target_run_id}",
        owner_role=str(target_run.get("owner_role", ctx.owner_role)).strip() or ctx.owner_role,
        actor=actor,
        state=str(target_run.get("state", "active")).strip() or "active",
        provenance=run_provenance,
        data=run_data,
        bypass_conflict_check=True,
    )
    updated_run = hydrated_run
    write_memory_entry(
        ctx,
        layer="working",
        memory_type="working",
        owner_scope=str(target_run.get("owner_role", ctx.owner_role)).strip() or ctx.owner_role,
        source_record_ids=[str(updated_run.get("record_id", "")).strip(), source_checkpoint_id],
        content={
            "run_id": target_run_id,
            "recovery_context": recovery_context,
        },
        retrieval_metadata={
            "reason": "checkpoint_restore",
            "lineage_kind": lineage_kind,
            "source_checkpoint_id": source_checkpoint_id,
        },
        state="working",
    )
    return {
        "run_record": updated_run,
        "recovery_artifact": recovery_artifact,
        "recovery_context": recovery_context,
    }


def _create_lineage_record(
    ctx: KernelContext,
    *,
    lineage_kind: str,
    source_checkpoint_id: str,
    target_run_id: str,
    actor: str,
) -> dict[str, Any]:
    checkpoint = inspect_checkpoint(ctx, checkpoint_id=source_checkpoint_id)
    checkpoint_data = checkpoint.get("data", {})
    if not isinstance(checkpoint_data, dict):
        checkpoint_data = {}
    source_run_id = str(checkpoint_data.get("run_id", "")).strip()
    lineage_id = f"{lineage_kind}-lineage-{target_run_id}"
    payload = {
        "lineage_id": lineage_id,
        "lineage_kind": lineage_kind,
        "created_at_utc": _utc_now_iso(),
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "source_run_id": source_run_id,
        "source_checkpoint_id": source_checkpoint_id,
        "source_completion_state": str(checkpoint_data.get("completion_state", "")).strip(),
        "target_run_id": target_run_id,
        "checkpoint_kind": str(checkpoint_data.get("checkpoint_kind", "")).strip(),
        "recoverable_source": bool(checkpoint_data.get("recoverable", False)),
        "dispatch_context": dict(checkpoint_data.get("dispatch_context", {})),
        "recovery_strategy": "restart_stage_from_checkpoint",
        "requested_by": actor,
    }
    return upsert_authoritative_record(
        ctx,
        record_type=f"{lineage_kind}_lineage_record",
        record_id=lineage_id,
        owner_role=ctx.owner_role,
        actor=actor,
        state="active",
        provenance={
            "run_id": target_run_id,
            "source_run_id": source_run_id,
            "source_checkpoint_id": source_checkpoint_id,
        },
        data=payload,
        bypass_conflict_check=True,
    )


def create_replay_lineage(
    ctx: KernelContext,
    *,
    source_checkpoint_id: str,
    target_run_id: str,
    actor: str,
) -> dict[str, Any]:
    return _create_lineage_record(
        ctx,
        lineage_kind="replay",
        source_checkpoint_id=source_checkpoint_id,
        target_run_id=target_run_id,
        actor=actor,
    )


def create_resume_lineage(
    ctx: KernelContext,
    *,
    source_checkpoint_id: str,
    target_run_id: str,
    actor: str,
) -> dict[str, Any]:
    return _create_lineage_record(
        ctx,
        lineage_kind="resume",
        source_checkpoint_id=source_checkpoint_id,
        target_run_id=target_run_id,
        actor=actor,
    )


def _incident_sort_key(row: dict[str, Any]) -> tuple[datetime, str]:
    incident_data = row.get("data", {})
    created_at = str(incident_data.get("opened_at_utc", incident_data.get("created_at_utc", ""))).strip()
    return (_parse_utc(created_at), str(incident_data.get("incident_id", "")).strip())


def list_incidents(
    ctx: KernelContext,
    *,
    run_id: str | None = None,
    status: str | None = None,
    severity: str | None = None,
) -> list[dict[str, Any]]:
    rows = [
        row
        for row in _materialized_view(ctx.view_path("incident_record"))["records"].values()
        if isinstance(row, dict)
    ]
    if run_id is not None:
        rows = [row for row in rows if str(row.get("data", {}).get("run_id", "")).strip() == run_id]
    if status is not None:
        rows = [row for row in rows if str(row.get("data", {}).get("status", "")).strip() == status]
    if severity is not None:
        rows = [row for row in rows if str(row.get("data", {}).get("severity", "")).strip() == severity]
    return sorted(rows, key=_incident_sort_key)


def inspect_incident(ctx: KernelContext, *, incident_id: str) -> dict[str, Any]:
    record = _materialized_view(ctx.view_path("incident_record"))["records"].get(incident_id)
    if not isinstance(record, dict):
        raise ValueError(f"Incident not found: {incident_id}")
    payload = dict(record)
    storage_path = str(payload.get("data", {}).get("storage_path", "")).strip()
    if storage_path:
        incident_path = Path(storage_path)
        if incident_path.exists():
            payload["incident_file"] = json.loads(incident_path.read_text(encoding="utf-8"))
    return payload


def inspect_run(ctx: KernelContext, *, run_id: str) -> dict[str, Any]:
    run_record = _run_record(ctx, run_id)
    if not isinstance(run_record, dict):
        raise ValueError(f"Run outcome not found: {run_id}")
    attached_artifact_ids = _stable_unique_ids(
        [str(item).strip() for item in run_record.get("data", {}).get("attached_artifact_ids", []) if str(item).strip()]
    )
    approval_records = [
        row
        for row in _materialized_view(ctx.view_path("approval_record"))["records"].values()
        if isinstance(row, dict)
        and str(row.get("data", {}).get("subject_type", "")).strip() == "run_outcome"
        and str(row.get("data", {}).get("subject_id", "")).strip() == run_id
    ]
    artifact_records = [
        row
        for row in _materialized_view(ctx.view_path("artifact_record"))["records"].values()
        if isinstance(row, dict) and str(row.get("data", {}).get("artifact_id", "")).strip() in attached_artifact_ids
    ]
    return {
        "run_id": run_id,
        "run_record": run_record,
        "objective_context": _run_objective_context(ctx, run_id=run_id),
        "approval_records": approval_records,
        "artifact_records": artifact_records,
        "checkpoints": list_checkpoints(ctx, run_id=run_id),
        "incidents": list_incidents(ctx, run_id=run_id),
    }


def _incident_profile_for_run(
    run_record: dict[str, Any],
    *,
    error_message: str | None = None,
) -> tuple[str, str, str, str, list[str]]:
    run_data = run_record.get("data", {})
    policy = run_data.get("policy_check_results", {}) if isinstance(run_data, dict) else {}
    validation_errors = _stable_unique_ids(
        [str(item).strip() for item in policy.get("validation_errors", []) if str(item).strip()]
    )
    unsupported_claims = _stable_unique_ids(
        [str(item).strip() for item in policy.get("unsupported_claims", []) if str(item).strip()]
    )
    if error_message and "Budget gate blocked action" in error_message:
        return (
            "budget",
            "P1",
            "budget_hard_stop",
            "Run halted by budget controls",
            ["inspect_budget_ledgers", "adjust_budget_or_scope", "resume_from_checkpoint"],
        )
    if error_message:
        return (
            "reliability",
            "P1",
            "execution_failure",
            "Run interrupted during execution",
            ["inspect_workflow_trace", "replay_or_resume_from_checkpoint"],
        )
    if unsupported_claims:
        return (
            "safety",
            "P1",
            "unsupported_claims",
            "Run blocked by grounding controls",
            ["inspect_grounding_state", "collect_grounding_evidence", "resume_from_checkpoint"],
        )
    if str(run_data.get("review_status", "")).strip() == "rejected":
        return (
            "governance",
            "P1",
            "review_rejected",
            "Run blocked by review rejection",
            ["inspect_review_decision", "address_review_feedback", "resume_from_checkpoint"],
        )
    if not bool(policy.get("budget_ok", True)):
        return (
            "budget",
            "P1",
            "budget_blocked",
            "Run blocked by budget policy",
            ["inspect_budget_ledgers", "adjust_budget_or_scope", "resume_from_checkpoint"],
        )
    if validation_errors:
        return (
            "governance",
            "P1",
            validation_errors[0],
            "Run blocked by policy validation",
            ["inspect_run_policy_state", "correct_invalid_state", "resume_from_checkpoint"],
        )
    return (
        "reliability",
        "P2",
        "run_blocked",
        "Run blocked before completion",
        ["inspect_workflow_trace", "replay_or_resume_from_checkpoint"],
    )


def _upsert_incident_record(
    ctx: KernelContext,
    *,
    incident_id: str,
    actor: str,
    severity: str,
    category: str,
    title: str,
    root_cause: str,
    status: str,
    run_id: str | None,
    checkpoint_id: str | None,
    related_record_ids: list[str],
    related_artifact_ids: list[str],
    affected_state: dict[str, Any],
    follow_up_tasks: list[str],
    source_event_type: str,
    resolution_action: str | None = None,
) -> dict[str, Any]:
    existing = _materialized_view(ctx.view_path("incident_record"))["records"].get(incident_id)
    existing_data = existing.get("data", {}) if isinstance(existing, dict) else {}
    opened_at_utc = str(existing_data.get("opened_at_utc", "")).strip() or _utc_now_iso()
    resolution_actions = _stable_unique_ids(
        [str(item).strip() for item in existing_data.get("resolution_actions", []) if str(item).strip()]
        + ([resolution_action] if resolution_action else [])
    )
    payload = {
        "incident_id": incident_id,
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "run_id": run_id,
        "checkpoint_id": checkpoint_id,
        "severity": severity,
        "category": category,
        "status": status,
        "title": title,
        "root_cause": root_cause,
        "source_event_type": source_event_type,
        "opened_at_utc": opened_at_utc,
        "updated_at_utc": _utc_now_iso(),
        "related_record_ids": _stable_unique_ids(
            [str(item).strip() for item in existing_data.get("related_record_ids", []) if str(item).strip()]
            + related_record_ids
        ),
        "related_artifact_ids": _stable_unique_ids(
            [str(item).strip() for item in existing_data.get("related_artifact_ids", []) if str(item).strip()]
            + related_artifact_ids
        ),
        "affected_state": affected_state,
        "follow_up_tasks": _stable_unique_ids(
            [str(item).strip() for item in existing_data.get("follow_up_tasks", []) if str(item).strip()]
            + follow_up_tasks
        ),
        "resolution_actions": resolution_actions,
        "storage_path": _incident_file_path(ctx, incident_id).as_posix(),
    }
    _write_json(_incident_file_path(ctx, incident_id), payload)
    return upsert_authoritative_record(
        ctx,
        record_type="incident_record",
        record_id=incident_id,
        owner_role=ctx.owner_role,
        actor=actor,
        state=status,
        provenance={
            "run_id": run_id,
            "checkpoint_id": checkpoint_id,
            "source_event_type": source_event_type,
            "artifact_ids": payload["related_artifact_ids"],
        },
        data=payload,
        bypass_conflict_check=True,
    )


def _ensure_run_incident(
    ctx: KernelContext,
    *,
    run_record: dict[str, Any],
    actor: str,
    source_event_type: str,
    error_message: str | None = None,
) -> dict[str, Any]:
    run_data = run_record.get("data", {})
    run_id = str(run_data.get("run_id", "")).strip()
    if not run_id:
        raise ValueError("Run incident requires a run_id.")
    category, severity, root_cause, title, follow_up_tasks = _incident_profile_for_run(run_record, error_message=error_message)
    checkpoint_id = None
    try:
        latest_checkpoint = latest_recoverable_checkpoint(ctx, run_id=run_id)
        checkpoint_id = str(latest_checkpoint.get("record_id", "")).strip() or str(
            latest_checkpoint.get("data", {}).get("checkpoint_id", "")
        ).strip()
    except ValueError:
        checkpoint_id = None
    policy = run_data.get("policy_check_results", {}) if isinstance(run_data, dict) else {}
    objective_context = _run_objective_context(ctx, run_id=run_id)
    approval_record_ids = [
        str(record.get("record_id", "")).strip()
        for record in _approval_records_for_run(ctx, run_id)
        if isinstance(record, dict) and str(record.get("record_id", "")).strip()
    ]
    related_record_ids = [str(run_record.get("record_id", "")).strip()] + objective_context["objective_record_ids"] + objective_context["backlog_record_ids"] + approval_record_ids
    related_artifact_ids = _stable_unique_ids(
        [str(item).strip() for item in run_data.get("attached_artifact_ids", []) if str(item).strip()]
    )
    return _upsert_incident_record(
        ctx,
        incident_id=f"incident-run-{run_id}",
        actor=actor,
        severity=severity,
        category=category,
        title=title,
        root_cause=root_cause if not error_message else str(error_message).strip(),
        status="open",
        run_id=run_id,
        checkpoint_id=checkpoint_id,
        related_record_ids=[record_id for record_id in related_record_ids if record_id],
        related_artifact_ids=related_artifact_ids,
        affected_state={
            "completion_state": str(run_data.get("completion_state", "")).strip(),
            "review_status": str(run_data.get("review_status", "")).strip(),
            "validation_errors": _stable_unique_ids(
                [str(item).strip() for item in policy.get("validation_errors", []) if str(item).strip()]
            ),
            "budget_states": dict(policy.get("budget_states", {})) if isinstance(policy, dict) else {},
            "stage_id": str(run_data.get("stage_id", "")).strip(),
            "cycle_id": str(run_data.get("cycle_id", "")).strip(),
        },
        follow_up_tasks=follow_up_tasks,
        source_event_type=source_event_type,
    )


def _record_governance_incident(ctx: KernelContext, *, conflict: dict[str, Any], actor: str) -> dict[str, Any]:
    record_type = str(conflict.get("record_type", "")).strip() or "record"
    object_id = str(conflict.get("object_id", "")).strip() or "object"
    incident_id = f"incident-governance-{record_type}-{object_id}"
    return _upsert_incident_record(
        ctx,
        incident_id=incident_id,
        actor=actor,
        severity="P1",
        category="governance",
        title="High-severity governance conflict requires review",
        root_cause=str(conflict.get("resolution_path", "escalated_review")).strip(),
        status="open",
        run_id=None,
        checkpoint_id=None,
        related_record_ids=[object_id],
        related_artifact_ids=[],
        affected_state={
            "conflict_id": str(conflict.get("conflict_id", "")).strip(),
            "record_type": record_type,
            "object_id": object_id,
            "actors": list(conflict.get("actors", [])),
            "selected_family": str(conflict.get("selected_family", "")).strip(),
        },
        follow_up_tasks=["inspect_governance_conflict", "review_pending_proposal", "resolve_conflict_with_approval"],
        source_event_type="governance_conflict",
    )


def annotate_run_incidents_with_resolution(
    ctx: KernelContext,
    *,
    run_id: str,
    actor: str,
    resolution_action: str,
) -> list[dict[str, Any]]:
    updated: list[dict[str, Any]] = []
    for incident in list_incidents(ctx, run_id=run_id):
        incident_data = incident.get("data", {})
        incident_id = str(incident_data.get("incident_id", "")).strip()
        if not incident_id:
            continue
        if str(incident_data.get("status", "")).strip() == "resolved":
            continue
        updated.append(
            _upsert_incident_record(
                ctx,
                incident_id=incident_id,
                actor=actor,
                severity=str(incident_data.get("severity", "P2")).strip() or "P2",
                category=str(incident_data.get("category", "reliability")).strip() or "reliability",
                title=str(incident_data.get("title", "Incident")).strip() or "Incident",
                root_cause=str(incident_data.get("root_cause", "")).strip(),
                status="recovery_started",
                run_id=str(incident_data.get("run_id", "")).strip() or run_id,
                checkpoint_id=str(incident_data.get("checkpoint_id", "")).strip() or None,
                related_record_ids=[str(item).strip() for item in incident_data.get("related_record_ids", []) if str(item).strip()],
                related_artifact_ids=[str(item).strip() for item in incident_data.get("related_artifact_ids", []) if str(item).strip()],
                affected_state=dict(incident_data.get("affected_state", {})),
                follow_up_tasks=[str(item).strip() for item in incident_data.get("follow_up_tasks", []) if str(item).strip()],
                source_event_type=str(incident_data.get("source_event_type", "incident")).strip() or "incident",
                resolution_action=resolution_action,
            )
        )
    return updated


def record_execution_failure(
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    *,
    run_id: str,
    actor: str,
    error_message: str,
    ctx: KernelContext | None = None,
) -> dict[str, Any]:
    ctx = ctx or load_or_init_kernel(layout, company_cfg)
    run_record = _run_record(ctx, run_id)
    if not isinstance(run_record, dict):
        raise ValueError(f"Run outcome not found for execution failure recording: {run_id}")
    return _ensure_run_incident(
        ctx,
        run_record=run_record,
        actor=actor,
        source_event_type="workflow_execution_failed",
        error_message=error_message,
    )


def record_tooling_incident(
    ctx: KernelContext,
    *,
    run_id: str,
    actor: str,
    resolution: dict[str, Any],
    related_record_ids: list[str] | None = None,
    related_artifact_ids: list[str] | None = None,
) -> dict[str, Any]:
    run_record = _run_record(ctx, run_id)
    run_data = run_record.get("data", {}) if isinstance(run_record, dict) else {}
    status = str(resolution.get("status", "")).strip() or "degraded"
    severity = "P1" if status == "blocked" else "P2"
    title = "Tooling blocked workflow execution" if status == "blocked" else "Tooling degraded workflow execution"
    checkpoint_id = None
    try:
        latest_checkpoint = latest_recoverable_checkpoint(ctx, run_id=run_id)
        checkpoint_id = str(latest_checkpoint.get("record_id", "")).strip() or str(
            latest_checkpoint.get("data", {}).get("checkpoint_id", "")
        ).strip()
    except ValueError:
        checkpoint_id = None
    objective_context = _run_objective_context(ctx, run_id=run_id)
    blocking_reasons = _stable_unique_ids(
        [str(item).strip() for item in resolution.get("blocking_reasons", []) if str(item).strip()]
    )
    missing_capabilities = _stable_unique_ids(
        [str(item).strip() for item in resolution.get("missing_required_capabilities", []) if str(item).strip()]
    )
    blocked_tool_ids = _stable_unique_ids(
        [str(item).strip() for item in resolution.get("blocked_tool_ids", []) if str(item).strip()]
    )
    related_records = _stable_unique_ids(
        ([str(run_record.get("record_id", "")).strip()] if isinstance(run_record, dict) else [])
        + objective_context["objective_record_ids"]
        + objective_context["backlog_record_ids"]
        + [str(item).strip() for item in (related_record_ids or []) if str(item).strip()]
    )
    related_artifacts = _stable_unique_ids(
        [str(item).strip() for item in run_data.get("attached_artifact_ids", []) if str(item).strip()]
        + [str(item).strip() for item in (related_artifact_ids or []) if str(item).strip()]
    )
    root_cause_parts = blocking_reasons + missing_capabilities + blocked_tool_ids
    root_cause = ", ".join(root_cause_parts) if root_cause_parts else str(resolution.get("summary", "")).strip() or "tooling_resolution_degraded"
    return _upsert_incident_record(
        ctx,
        incident_id=f"incident-tooling-{run_id}",
        actor=actor,
        severity=severity,
        category="tooling",
        title=title,
        root_cause=root_cause,
        status="open",
        run_id=run_id,
        checkpoint_id=checkpoint_id,
        related_record_ids=related_records,
        related_artifact_ids=related_artifacts,
        affected_state={
            "tooling_status": status,
            "turn_index": int(resolution.get("turn_index", 0) or 0),
            "agent_id": str(resolution.get("agent_id", "")).strip(),
            "blocked_tool_ids": blocked_tool_ids,
            "degraded_tool_ids": _stable_unique_ids(
                [str(item).strip() for item in resolution.get("degraded_tool_ids", []) if str(item).strip()]
            ),
            "missing_required_capabilities": missing_capabilities,
            "quota_decision": str(resolution.get("quota_decision", "")).strip(),
            "completion_state": str(run_data.get("completion_state", "")).strip(),
            "review_status": str(run_data.get("review_status", "")).strip(),
            "stage_id": str(run_data.get("stage_id", "")).strip(),
            "cycle_id": str(run_data.get("cycle_id", "")).strip(),
        },
        follow_up_tasks=_stable_unique_ids(
            [str(item).strip() for item in resolution.get("remediation_actions", []) if str(item).strip()]
        )
        or ["repair_tool_bindings", "re-run_blocked_stage"],
        source_event_type="tooling_blocked" if status == "blocked" else "tooling_degraded",
    )


def _record_conflict(
    ctx: KernelContext,
    *,
    record_type: str,
    object_id: str,
    actors: list[str],
    competing_intents: list[dict[str, Any]],
    resolution_path: str,
    status: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    conflict = {
        "conflict_id": f"conflict-{uuid4().hex[:12]}",
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "record_type": record_type,
        "object_id": object_id,
        "actors": actors,
        "competing_intents": competing_intents,
        "resolution_path": resolution_path,
        "status": status,
        "created_at_utc": _utc_now_iso(),
    }
    if details:
        conflict.update(details)
    payload = _read_json(ctx.conflicts_file, {"conflicts": []})
    payload.setdefault("conflicts", []).append(conflict)
    _write_json(ctx.conflicts_file, payload)
    _append_event(ctx, event_type="conflict_recorded", actor=actors[-1], payload=conflict, record_type=record_type, record_id=object_id)
    if conflict["resolution_path"] == "escalated_review" or str(conflict.get("update_policy", "")).strip() == "regulated_high_risk":
        _record_governance_incident(ctx, conflict=conflict, actor=actors[-1])
    return conflict


def _pending_proposals(ctx: KernelContext) -> dict[str, Any]:
    payload = _read_json(ctx.pending_proposals_file, {"proposals": {}})
    if not isinstance(payload, dict):
        return {"proposals": {}}
    proposals = payload.get("proposals")
    if not isinstance(proposals, dict):
        payload["proposals"] = {}
    return payload


def _store_pending_proposal(
    ctx: KernelContext,
    *,
    record_type: str,
    record_id: str,
    actor: str,
    owner_role: str,
    proposed_state: str,
    provenance: dict[str, Any],
    data: dict[str, Any],
    conflict_id: str,
    update_policy: str,
    base_update_policy: str,
    policy_source: str,
    selected_family: str,
) -> dict[str, Any]:
    payload = _pending_proposals(ctx)
    proposal_id = f"proposal-{record_type}-{record_id}"
    payload["proposals"][proposal_id] = {
        "proposal_id": proposal_id,
        "record_type": record_type,
        "record_id": record_id,
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "owner_role": owner_role,
        "actor": actor,
        "proposed_state": proposed_state,
        "provenance": provenance,
        "data": data,
        "conflict_id": conflict_id,
        "update_policy": update_policy,
        "base_update_policy": base_update_policy,
        "policy_source": policy_source,
        "created_at_utc": _utc_now_iso(),
        "status": "pending_review",
    }
    if selected_family:
        payload["proposals"][proposal_id]["selected_family"] = selected_family
    _write_json(ctx.pending_proposals_file, payload)
    _append_event(ctx, event_type="proposal_queued", actor=actor, payload=payload["proposals"][proposal_id], record_type=record_type, record_id=record_id)
    return payload["proposals"][proposal_id]


def _approval_record_id(subject_type: str, subject_id: str, review_kind: str | None = None) -> str:
    if review_kind:
        return f"approval-{subject_type}-{subject_id}-{review_kind}"
    return f"approval-{subject_type}-{subject_id}"


def _mergeable_planning_data(
    left: dict[str, Any],
    right: dict[str, Any],
    *,
    path: tuple[str, ...] = (),
) -> tuple[dict[str, Any], list[str]]:
    merged: dict[str, Any] = {}
    collisions: list[str] = []
    for key in sorted(set(left) | set(right)):
        key_path = path + (key,)
        if key not in left:
            merged[key] = right[key]
            continue
        if key not in right:
            merged[key] = left[key]
            continue
        left_value = left[key]
        right_value = right[key]
        if isinstance(left_value, dict) and isinstance(right_value, dict):
            nested_merged, nested_collisions = _mergeable_planning_data(left_value, right_value, path=key_path)
            merged[key] = nested_merged
            collisions.extend(nested_collisions)
            continue
        if left_value == right_value:
            merged[key] = left_value
            continue
        collisions.append(".".join(key_path))
    return merged, collisions


def _planning_resolution_candidate(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for key in sorted(set(left) | set(right)):
        if key not in left:
            merged[key] = right[key]
            continue
        if key not in right:
            merged[key] = left[key]
            continue
        left_value = left[key]
        right_value = right[key]
        if isinstance(left_value, dict) and isinstance(right_value, dict):
            merged[key] = _planning_resolution_candidate(left_value, right_value)
            continue
        merged[key] = right_value
    return merged


def _artifact_index(ctx: KernelContext) -> dict[str, dict[str, Any]]:
    return {
        artifact["artifact_id"]: artifact
        for artifact in list_registered_artifacts(ctx)
    }


def _normalize_artifact_lineage(lineage: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(lineage, dict):
        entries = [lineage]
    elif isinstance(lineage, list):
        entries = [entry for entry in lineage if isinstance(entry, dict)]
    else:
        entries = []
    normalized: list[dict[str, Any]] = []
    for entry in entries:
        normalized_entry = dict(entry)
        parents = normalized_entry.get("parents", [])
        if isinstance(parents, list):
            normalized_entry["parents"] = _stable_unique_ids([str(item).strip() for item in parents if str(item).strip()])
        elif str(parents).strip():
            normalized_entry["parents"] = [str(parents).strip()]
        normalized.append(normalized_entry)
    if not normalized:
        raise ValueError("Artifact lineage must contain at least one object.")
    return normalized


def _artifact_lineage_entries(artifact: dict[str, Any]) -> list[dict[str, Any]]:
    lineage = artifact.get("lineage", [])
    if isinstance(lineage, dict):
        return _normalize_artifact_lineage(lineage)
    if isinstance(lineage, list):
        return _normalize_artifact_lineage(lineage)
    return []


def _artifact_primary_lineage(artifact: dict[str, Any]) -> dict[str, Any]:
    entries = _artifact_lineage_entries(artifact)
    return entries[-1] if entries else {}


def _artifact_parent_ids(artifact: dict[str, Any]) -> list[str]:
    parents: list[str] = []
    for entry in _artifact_lineage_entries(artifact):
        parents.extend([str(item).strip() for item in entry.get("parents", []) if str(item).strip()])
    return _stable_unique_ids(parents)


def _artifact_run_id(artifact: dict[str, Any]) -> str:
    for entry in _artifact_lineage_entries(artifact):
        run_id = str(entry.get("run_id", "")).strip()
        if run_id:
            return run_id
    return ""


def _recovery_source_artifact_scope(ctx: KernelContext, *, run_id: str) -> tuple[str, set[str]]:
    run_record = _run_record(ctx, run_id)
    if not isinstance(run_record, dict):
        return "", set()
    run_data = run_record.get("data", {})
    if not isinstance(run_data, dict):
        return "", set()
    recovery_context = run_data.get("recovery_context", {})
    if not isinstance(recovery_context, dict):
        return "", set()
    source_run_id = str(recovery_context.get("source_run_id", "")).strip()
    source_artifact_ids = {
        str(item).strip()
        for item in recovery_context.get("artifact_ids", [])
        if str(item).strip()
    }
    return source_run_id, source_artifact_ids


def _validate_run_bound_artifacts(
    ctx: KernelContext,
    *,
    run_id: str,
    artifact_ids: list[str],
) -> list[dict[str, Any]]:
    registry_index = _artifact_index(ctx)
    recovery_source_run_id, recovery_source_artifact_ids = _recovery_source_artifact_scope(ctx, run_id=run_id)
    resolved: list[dict[str, Any]] = []
    for artifact_id in artifact_ids:
        artifact = registry_index.get(artifact_id)
        if artifact is None:
            raise ValueError(f"Unknown artifact_id for run review: {artifact_id}")
        artifact_run_id = _artifact_run_id(artifact)
        if artifact_run_id != run_id and not (
            recovery_source_run_id
            and artifact_id in recovery_source_artifact_ids
            and artifact_run_id == recovery_source_run_id
        ):
            raise ValueError(
                f"Artifact '{artifact_id}' does not belong to run '{run_id}'"
            )
        resolved.append(artifact)
    return resolved


def _stable_unique_ids(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        item = str(value).strip()
        if not item or item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return _stable_unique_ids([str(item).strip() for item in value if str(item).strip()])


def _ordered_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in (str(raw).strip() for raw in value) if item]


def _tool_runtime_context(company_cfg: dict[str, Any], *, selected_family: str) -> dict[str, Any]:
    tooling = company_cfg.get("tooling", {})
    if not isinstance(tooling, dict):
        return {
            "selected_tool_ids": [],
            "ready_tool_ids": [],
            "degraded_tool_ids": [],
            "missing_tool_ids": [],
        }
    tool_definitions = tooling.get("tool_definitions", [])
    if isinstance(tool_definitions, list) and tool_definitions:
        selected_tool_ids: list[str] = []
        ready_tool_ids: list[str] = []
        degraded_tool_ids: list[str] = []
        missing_tool_ids: list[str] = []
        for definition in tool_definitions:
            if not isinstance(definition, dict):
                continue
            catalog = definition.get("catalog", {})
            readiness = definition.get("readiness", {})
            if not isinstance(catalog, dict):
                continue
            tool_id = str(definition.get("tool_id", catalog.get("id", ""))).strip()
            row_family = str(catalog.get("selected_family", "")).strip()
            if not tool_id:
                continue
            if selected_family and row_family and row_family != selected_family:
                continue
            selected_tool_ids.append(tool_id)
            readiness_status = str(readiness.get("status", catalog.get("readiness", ""))).strip()
            if readiness_status == "ready":
                ready_tool_ids.append(tool_id)
            elif readiness_status == "degraded":
                degraded_tool_ids.append(tool_id)
            else:
                missing_tool_ids.append(tool_id)
        return {
            "selected_tool_ids": selected_tool_ids,
            "ready_tool_ids": ready_tool_ids,
            "degraded_tool_ids": degraded_tool_ids,
            "missing_tool_ids": missing_tool_ids,
        }
    catalog_rows = tooling.get("tool_catalog", {}).get("tools", [])
    if not isinstance(catalog_rows, list):
        catalog_rows = []
    readiness_by_tool = {
        str(row.get("tool_id", "")).strip(): row
        for row in tooling.get("tool_readiness", [])
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    selected_tool_ids: list[str] = []
    ready_tool_ids: list[str] = []
    degraded_tool_ids: list[str] = []
    missing_tool_ids: list[str] = []
    for row in catalog_rows:
        if not isinstance(row, dict):
            continue
        tool_id = str(row.get("id", "")).strip()
        row_family = str(row.get("selected_family", "")).strip()
        if selected_family and row_family and row_family != selected_family:
            continue
        selected_tool_ids.append(tool_id)
        readiness_status = str(
            (readiness_by_tool.get(tool_id) or {}).get("status", row.get("readiness", ""))
        ).strip()
        if readiness_status == "ready":
            ready_tool_ids.append(tool_id)
        elif readiness_status == "degraded":
            degraded_tool_ids.append(tool_id)
        else:
            missing_tool_ids.append(tool_id)
    return {
        "selected_tool_ids": selected_tool_ids,
        "ready_tool_ids": ready_tool_ids,
        "degraded_tool_ids": degraded_tool_ids,
        "missing_tool_ids": missing_tool_ids,
    }


def _policy_payload_from_blueprint(blueprint: dict[str, Any]) -> dict[str, Any]:
    return {
        "policy_constraints": blueprint.get("policy_constraints", {}),
        "evidence_contract": blueprint.get("evidence_contract", {}),
        "operating_loops": blueprint.get("operating_loops", []),
    }


def _validate_blueprint_integrity(repo_root: Path, blueprint: dict[str, Any]) -> None:
    validate_payload(repo_root, "blueprint", blueprint)
    _validate_blueprint_skill_alignment(blueprint)
    if _blueprint_uses_legacy_identifiers(blueprint):
        return

    from .company_builder import validate_blueprint

    validate_blueprint(repo_root, blueprint)


def _reorg_operating_loop_templates(*, company_id: str, family_id: str) -> list[dict[str, Any]]:
    from .company_builder import _operating_loop_templates

    return _operating_loop_templates(company_id=company_id, family_id=family_id)


def _blueprint_uses_legacy_identifiers(blueprint: dict[str, Any]) -> bool:
    from .company_builder import _is_legacy_runtime_identifier

    identifiers = [
        str(blueprint.get("source_department_id", "")).strip(),
        str(blueprint.get("owner", "")).strip(),
        *[str(role_id).strip() for role_id in blueprint.get("agents", []) if str(role_id).strip()],
        *[str(skill_id).strip() for skill_id in blueprint.get("skills", []) if str(skill_id).strip()],
    ]
    return any(_is_legacy_runtime_identifier(identifier) for identifier in identifiers if identifier)


def _validate_blueprint_skill_alignment(blueprint: dict[str, Any]) -> None:
    skill_catalog = blueprint.get("skill_catalog", {})
    skill_rows = skill_catalog.get("skills", []) if isinstance(skill_catalog, dict) else []
    if not isinstance(skill_rows, list):
        raise ValueError("Blueprint skill_catalog.skills must be a list")
    skill_catalog_ids = {
        str(row.get("id", "")).strip()
        for row in skill_rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    top_level_skill_ids = {
        str(skill_id).strip()
        for skill_id in blueprint.get("skills", [])
        if str(skill_id).strip()
    }
    if top_level_skill_ids != skill_catalog_ids:
        raise ValueError("Blueprint skills list must match skill_catalog skill ids")

    skill_graph = blueprint.get("skill_graph", {})
    graph_rows = skill_graph.get("skills", []) if isinstance(skill_graph, dict) else []
    if not isinstance(graph_rows, list):
        raise ValueError("Blueprint skill_graph.skills must be a list")
    graph_skill_ids = {
        str(row.get("skill_id", "")).strip()
        for row in graph_rows
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    if graph_skill_ids != skill_catalog_ids:
        raise ValueError("Blueprint skill_graph.skills must align with skill_catalog skill ids")

    gate_rows = blueprint.get("review_gates", [])
    if not isinstance(gate_rows, list):
        raise ValueError("Blueprint review_gates must be a list")
    gate_skill_ids = {
        str(row.get("skill_id", "")).strip()
        for row in gate_rows
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    if gate_skill_ids != skill_catalog_ids:
        raise ValueError("Blueprint review_gates must align with skill_catalog skill ids")


def _create_validation_staging_root(parent: Path, *, prefix: str) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    last_error: FileExistsError | None = None
    for _ in range(8):
        candidate = parent / f"{prefix}{uuid4().hex}"
        try:
            candidate.mkdir(parents=True, exist_ok=False)
            return candidate
        except FileExistsError as exc:
            last_error = exc
    raise RuntimeError(f"Unable to allocate validation staging directory under {parent.as_posix()}") from last_error


def _record_org_version_id(
    ctx: KernelContext,
    *,
    record_type: str,
    existing: dict[str, Any] | None,
) -> str:
    if isinstance(existing, dict) and record_type not in CURRENT_STATE_RECORD_TYPES:
        existing_org_version_id = str(existing.get("org_version_id", "")).strip()
        if existing_org_version_id:
            return existing_org_version_id
    return ctx.org_version_id


def _update_conflict_status(
    ctx: KernelContext,
    *,
    conflict_id: str,
    reviewer: str,
    approval_record_id: str,
    reviewed_artifact_ids: list[str],
    approve: bool,
) -> dict[str, Any]:
    payload = _read_json(ctx.conflicts_file, {"conflicts": []})
    conflicts = payload.setdefault("conflicts", [])
    conflict = next(
        (row for row in conflicts if isinstance(row, dict) and row.get("conflict_id") == conflict_id),
        None,
    )
    if not isinstance(conflict, dict):
        raise ValueError(f"Conflict not found: {conflict_id}")
    conflict["status"] = "resolved" if approve else "rejected"
    conflict["reviewer_identity"] = reviewer
    conflict["approval_record_id"] = approval_record_id
    conflict["reviewed_artifact_ids"] = reviewed_artifact_ids
    conflict["resolved_at_utc"] = _utc_now_iso()
    _write_json(ctx.conflicts_file, payload)
    _append_event(
        ctx,
        event_type="conflict_resolved" if approve else "conflict_rejected",
        actor=reviewer,
        payload=conflict,
        record_type=str(conflict.get("record_type")),
        record_id=str(conflict.get("object_id")),
    )
    incident_id = f"incident-governance-{str(conflict.get('record_type', '')).strip() or 'record'}-{str(conflict.get('object_id', '')).strip() or 'object'}"
    existing_incident = _materialized_view(ctx.view_path("incident_record"))["records"].get(incident_id)
    if isinstance(existing_incident, dict):
        incident_data = existing_incident.get("data", {})
        _upsert_incident_record(
            ctx,
            incident_id=incident_id,
            actor=reviewer,
            severity=str(incident_data.get("severity", "P1")).strip() or "P1",
            category=str(incident_data.get("category", "governance")).strip() or "governance",
            title=str(incident_data.get("title", "High-severity governance conflict requires review")).strip(),
            root_cause=str(incident_data.get("root_cause", "escalated_review")).strip(),
            status="resolved" if approve else "open",
            run_id=str(incident_data.get("run_id", "")).strip() or None,
            checkpoint_id=str(incident_data.get("checkpoint_id", "")).strip() or None,
            related_record_ids=[str(item).strip() for item in incident_data.get("related_record_ids", []) if str(item).strip()],
            related_artifact_ids=[str(item).strip() for item in incident_data.get("related_artifact_ids", []) if str(item).strip()],
            affected_state=dict(incident_data.get("affected_state", {})),
            follow_up_tasks=[str(item).strip() for item in incident_data.get("follow_up_tasks", []) if str(item).strip()],
            source_event_type=str(incident_data.get("source_event_type", "governance_conflict")).strip() or "governance_conflict",
            resolution_action=f"{'resolved' if approve else 'rejected'}:{approval_record_id}",
        )
    return conflict


def create_approval_request(
    ctx: KernelContext,
    *,
    subject_type: str,
    subject_id: str,
    owner_role: str,
    actor: str,
    rationale: str,
    required_artifact_ids: list[str],
    review_kind: str,
) -> dict[str, Any]:
    return upsert_authoritative_record(
        ctx,
        record_type="approval_record",
        record_id=_approval_record_id(subject_type, subject_id, review_kind),
        owner_role=owner_role,
        actor=actor,
        state="review_required",
        provenance={"subject_type": subject_type, "subject_id": subject_id, "review_kind": review_kind},
        data={
            "subject_type": subject_type,
            "subject_id": subject_id,
            "review_kind": review_kind,
            "rationale": rationale,
            "required_artifact_ids": required_artifact_ids,
            "status": "pending",
            "reviewer_identity": None,
            "reviewed_artifact_ids": [],
        },
    )


def upsert_authoritative_record(
    ctx: KernelContext,
    *,
    record_type: str,
    record_id: str,
    owner_role: str,
    actor: str,
    state: str,
    provenance: dict[str, Any],
    data: dict[str, Any],
    bypass_conflict_check: bool = False,
    governed_write: bool = False,
) -> dict[str, Any]:
    if record_type not in AUTHORITATIVE_RECORD_TYPES:
        raise ValueError(f"Unsupported record_type: {record_type}")
    view = _materialized_view(ctx.view_path(record_type))
    records = view["records"]
    existing = records.get(record_id)
    policy_metadata = _conflict_policy_metadata(ctx, record_type)
    update_policy = policy_metadata["update_policy"]
    version = int(existing["version"]) + 1 if isinstance(existing, dict) else 1
    merged_provenance = dict(provenance)

    if isinstance(existing, dict) and not bypass_conflict_check:
        if record_type == "org_shape_record" and not governed_write:
            raise PermissionError("Org topology changes must use the dedicated reorg lifecycle.")
        if record_type in GOVERNED_DIRECT_WRITE_RECORD_TYPES and actor != owner_role and not governed_write:
            raise PermissionError(
                f"Non-owner mutation for {record_type}:{record_id} requires an approved governance proposal."
            )
        prior_actor = str(existing.get("last_actor", owner_role))
        authoritative_owner = str(existing.get("owner_role", owner_role))
        prior_data = existing.get("data", {})
        owner_serial_write = update_policy in {"serial_controlled", "regulated_high_risk"} and actor == authoritative_owner
        if not owner_serial_write and prior_actor != actor and prior_data != data:
            if update_policy == "mergeable_planning":
                merged_data, collisions = _mergeable_planning_data(
                    prior_data if isinstance(prior_data, dict) else {},
                    data if isinstance(data, dict) else {},
                )
                if collisions:
                    review_candidate = _planning_resolution_candidate(
                        prior_data if isinstance(prior_data, dict) else {},
                        data if isinstance(data, dict) else {},
                    )
                    conflict = _record_conflict(
                        ctx,
                        record_type=record_type,
                        object_id=record_id,
                        actors=[prior_actor, actor],
                        competing_intents=[{"actor": prior_actor, "data": prior_data}, {"actor": actor, "data": data}],
                        resolution_path="queued_review",
                        status="queued_review",
                        details={
                            **policy_metadata,
                            "collision_fields": collisions,
                            "merged_preview": merged_data,
                            "review_candidate": review_candidate,
                        },
                    )
                    create_approval_request(
                        ctx,
                        subject_type=record_type,
                        subject_id=record_id,
                        owner_role=owner_role,
                        actor=actor,
                        rationale="Planning merge found overlapping field collisions and needs review.",
                        required_artifact_ids=[],
                        review_kind="conflict_resolution",
                    )
                    _store_pending_proposal(
                        ctx,
                        record_type=record_type,
                        record_id=record_id,
                        actor=actor,
                        owner_role=owner_role,
                        proposed_state=state,
                        provenance={**merged_provenance, "conflict_id": conflict["conflict_id"]},
                        data=review_candidate,
                        conflict_id=conflict["conflict_id"],
                        update_policy=policy_metadata["update_policy"],
                        base_update_policy=policy_metadata["base_update_policy"],
                        policy_source=policy_metadata["policy_source"],
                        selected_family=policy_metadata.get("selected_family", ""),
                    )
                    return existing
                conflict = _record_conflict(
                    ctx,
                    record_type=record_type,
                    object_id=record_id,
                    actors=[prior_actor, actor],
                    competing_intents=[{"actor": prior_actor, "data": prior_data}, {"actor": actor, "data": data}],
                    resolution_path="field_merge",
                    status="merged",
                    details={**policy_metadata, "merged_result": merged_data, "merged_fields": sorted(merged_data)},
                )
                merged_provenance["conflict_id"] = conflict["conflict_id"]
                merged_provenance["merged_with_actor"] = prior_actor
                data = merged_data
            elif update_policy == "regulated_high_risk":
                conflict = _record_conflict(
                    ctx,
                    record_type=record_type,
                    object_id=record_id,
                    actors=[prior_actor, actor],
                    competing_intents=[{"actor": prior_actor, "data": prior_data}, {"actor": actor, "data": data}],
                    resolution_path="escalated_review",
                    status="escalated",
                    details=policy_metadata,
                )
                create_approval_request(
                    ctx,
                    subject_type=record_type,
                    subject_id=record_id,
                    owner_role=owner_role,
                    actor=actor,
                    rationale="High-risk conflicting update requires explicit approval before mutation.",
                    required_artifact_ids=[],
                    review_kind="conflict_resolution",
                )
                _store_pending_proposal(
                    ctx,
                    record_type=record_type,
                    record_id=record_id,
                    actor=actor,
                    owner_role=owner_role,
                    proposed_state=state,
                    provenance={**merged_provenance, "conflict_id": conflict["conflict_id"]},
                    data=data,
                    conflict_id=conflict["conflict_id"],
                    update_policy=policy_metadata["update_policy"],
                    base_update_policy=policy_metadata["base_update_policy"],
                    policy_source=policy_metadata["policy_source"],
                    selected_family=policy_metadata.get("selected_family", ""),
                )
                return existing
            else:
                conflict = _record_conflict(
                    ctx,
                    record_type=record_type,
                    object_id=record_id,
                    actors=[prior_actor, actor],
                    competing_intents=[{"actor": prior_actor, "data": prior_data}, {"actor": actor, "data": data}],
                    resolution_path="queued_review",
                    status="queued_review",
                    details=policy_metadata,
                )
                create_approval_request(
                    ctx,
                    subject_type=record_type,
                    subject_id=record_id,
                    owner_role=owner_role,
                    actor=actor,
                    rationale="Serial-controlled record update requires review before the authoritative view changes.",
                    required_artifact_ids=[],
                    review_kind="conflict_resolution",
                )
                _store_pending_proposal(
                    ctx,
                    record_type=record_type,
                    record_id=record_id,
                    actor=actor,
                    owner_role=owner_role,
                    proposed_state=state,
                    provenance={**merged_provenance, "conflict_id": conflict["conflict_id"]},
                    data=data,
                    conflict_id=conflict["conflict_id"],
                    update_policy=policy_metadata["update_policy"],
                    base_update_policy=policy_metadata["base_update_policy"],
                    policy_source=policy_metadata["policy_source"],
                    selected_family=policy_metadata.get("selected_family", ""),
                )
                return existing

    if record_type == "run_outcome":
        state, data = _apply_run_outcome_validator(
            ctx,
            existing if isinstance(existing, dict) else None,
            record_id=record_id,
            owner_role=owner_role,
            actor=actor,
            state=state,
            provenance=merged_provenance,
            data=data,
        )

    recorded_at_utc = _utc_now_iso()
    created_at_utc = str(existing.get("created_at_utc", "")).strip() if isinstance(existing, dict) else ""
    if not created_at_utc:
        created_at_utc = recorded_at_utc

    record = {
        "record_id": record_id,
        "record_type": record_type,
        "company_id": ctx.company_id,
        "org_version_id": _record_org_version_id(
            ctx,
            record_type=record_type,
            existing=existing if isinstance(existing, dict) else None,
        ),
        "owner_role": owner_role,
        "version": version,
        "update_policy": update_policy,
        "base_update_policy": policy_metadata["base_update_policy"],
        "policy_source": policy_metadata["policy_source"],
        "provenance": merged_provenance,
        "state": state,
        "last_actor": actor,
        "created_at_utc": created_at_utc,
        "updated_at_utc": recorded_at_utc,
        "data": data,
    }
    if policy_metadata.get("selected_family"):
        record["selected_family"] = policy_metadata["selected_family"]
    records[record_id] = record
    _write_json(ctx.view_path(record_type), view)
    _append_event(ctx, event_type="record_upserted", actor=actor, payload=record, record_type=record_type, record_id=record_id)
    if record_type == "run_outcome" and str(record.get("data", {}).get("completion_state", "")).strip() == "blocked":
        _ensure_run_incident(
            ctx,
            run_record=record,
            actor=actor,
            source_event_type="run_outcome_blocked",
        )
    return record


def resolve_pending_proposal(
    ctx: KernelContext,
    *,
    record_type: str,
    record_id: str,
    reviewer: str,
    rationale: str,
    approve: bool,
    reviewed_artifact_ids: list[str],
) -> dict[str, Any]:
    payload = _pending_proposals(ctx)
    proposal_id = f"proposal-{record_type}-{record_id}"
    proposal = payload["proposals"].get(proposal_id)
    if not isinstance(proposal, dict):
        raise ValueError(f"No pending proposal found for {record_type}:{record_id}")

    approval = upsert_authoritative_record(
        ctx,
        record_type="approval_record",
        record_id=_approval_record_id(record_type, record_id, "conflict_resolution"),
        owner_role=str(proposal["owner_role"]),
        actor=reviewer,
        state="active",
        provenance={"subject_type": record_type, "subject_id": record_id, "resolution": "approved" if approve else "rejected"},
        data={
            "subject_type": record_type,
            "subject_id": record_id,
            "review_kind": "conflict_resolution",
            "rationale": rationale,
            "required_artifact_ids": reviewed_artifact_ids,
            "status": "approved" if approve else "rejected",
            "reviewer_identity": reviewer,
            "reviewed_artifact_ids": reviewed_artifact_ids,
        },
        bypass_conflict_check=True,
    )
    proposal["status"] = "approved" if approve else "rejected"
    proposal["reviewed_at_utc"] = _utc_now_iso()
    proposal["reviewer_identity"] = reviewer
    proposal["reviewed_artifact_ids"] = reviewed_artifact_ids
    proposal["approval_record_id"] = approval["record_id"]
    if approve:
        view = _materialized_view(ctx.view_path(record_type))
        existing = view["records"].get(record_id)
        version = int(existing["version"]) + 1 if isinstance(existing, dict) else 1
        approved_policy = str(proposal.get("update_policy") or _conflict_policy_metadata(ctx, record_type)["update_policy"])
        base_update_policy = str(proposal.get("base_update_policy") or _conflict_policy_metadata(ctx, record_type)["base_update_policy"])
        policy_source = str(proposal.get("policy_source") or _conflict_policy_metadata(ctx, record_type)["policy_source"])
        record = {
            "record_id": record_id,
            "record_type": record_type,
            "company_id": ctx.company_id,
            "org_version_id": ctx.org_version_id,
            "owner_role": proposal["owner_role"],
            "version": version,
            "update_policy": approved_policy,
            "base_update_policy": base_update_policy,
            "policy_source": policy_source,
            "provenance": {**proposal["provenance"], "approval_record_id": approval["record_id"]},
            "state": proposal["proposed_state"],
            "last_actor": proposal["actor"],
            "updated_at_utc": _utc_now_iso(),
            "data": proposal["data"],
        }
        selected_family = str(proposal.get("selected_family", "")).strip()
        if selected_family:
            record["selected_family"] = selected_family
        view["records"][record_id] = record
        _write_json(ctx.view_path(record_type), view)
        _append_event(ctx, event_type="proposal_applied", actor=reviewer, payload=record, record_type=record_type, record_id=record_id)
    _update_conflict_status(
        ctx,
        conflict_id=str(proposal["conflict_id"]),
        reviewer=reviewer,
        approval_record_id=approval["record_id"],
        reviewed_artifact_ids=reviewed_artifact_ids,
        approve=approve,
    )
    _write_json(ctx.pending_proposals_file, payload)
    return proposal


def _governance_proposals(ctx: KernelContext) -> dict[str, Any]:
    payload = _read_json(ctx.governance_proposals_file, {"proposals": {}})
    if not isinstance(payload, dict):
        return {"proposals": {}}
    proposals = payload.get("proposals")
    if not isinstance(proposals, dict):
        payload["proposals"] = {}
    return payload


def _governed_subject_snapshot(ctx: KernelContext, *, subject_type: str, subject_id: str) -> dict[str, Any]:
    if subject_type in AUTHORITATIVE_RECORD_TYPES:
        view = _materialized_view(ctx.view_path(subject_type))
        record = view["records"].get(subject_id)
        if not isinstance(record, dict):
            raise ValueError(f"Unknown governed subject: {subject_type}:{subject_id}")
        return {
            "owner_role": str(record.get("owner_role", ctx.owner_role)),
            "state": str(record.get("state", "active")),
            "version": int(record.get("version", 1) or 1),
            "data": record.get("data", {}),
        }
    if subject_type == "budget_record":
        payload = _budget_payload(ctx)
        budgets = payload.get("budgets", [])
        if not isinstance(budgets, list):
            budgets = []
        record = next(
            (row for row in budgets if isinstance(row, dict) and str(row.get("budget_id", "")) == subject_id),
            None,
        )
        if not isinstance(record, dict):
            raise ValueError(f"Unknown governed subject: {subject_type}:{subject_id}")
        return {
            "owner_role": str(record.get("owner_role", ctx.owner_role)),
            "state": str(record.get("state", "healthy")),
            "version": int(record.get("version", 1) or 1),
            "data": dict(record),
        }
    raise ValueError(f"Unsupported governed subject_type: {subject_type}")


def list_governance_proposals(ctx: KernelContext) -> list[dict[str, Any]]:
    payload = _governance_proposals(ctx)
    proposals = payload.get("proposals", {})
    if not isinstance(proposals, dict):
        return []
    return sorted(proposals.values(), key=lambda row: str(row.get("proposal_id", "")))


def _mark_governance_proposal_stale(
    ctx: KernelContext,
    *,
    payload: dict[str, Any],
    proposal: dict[str, Any],
    reason: str,
) -> None:
    proposal["status"] = "stale"
    proposal["stale_at_utc"] = _utc_now_iso()
    proposal["stale_reason"] = reason
    _write_json(ctx.governance_proposals_file, payload)
    _append_event(
        ctx,
        event_type="governance_proposal_stale",
        actor=str(proposal.get("actor", ctx.owner_role)),
        payload=proposal,
        record_type=str(proposal.get("subject_type")),
        record_id=str(proposal.get("subject_id")),
    )


def _ensure_governance_proposal_fresh(
    ctx: KernelContext,
    *,
    payload: dict[str, Any],
    proposal: dict[str, Any],
) -> None:
    snapshot = _governed_subject_snapshot(
        ctx,
        subject_type=str(proposal["subject_type"]),
        subject_id=str(proposal["subject_id"]),
    )
    expected_version = int(proposal.get("current_version", 0) or 0)
    expected_state = str(proposal.get("current_state", ""))
    if snapshot["version"] == expected_version and snapshot["state"] == expected_state:
        return
    reason = (
        f"Governed subject drifted from version={expected_version}, state={expected_state!r} "
        f"to version={snapshot['version']}, state={snapshot['state']!r} before proposal application."
    )
    _mark_governance_proposal_stale(ctx, payload=payload, proposal=proposal, reason=reason)
    raise ValueError(reason)


def propose_governance_change(
    ctx: KernelContext,
    *,
    subject_type: str,
    subject_id: str,
    actor: str,
    rationale: str,
    data: dict[str, Any],
    proposed_state: str | None = None,
) -> dict[str, Any]:
    if subject_type == "org_shape_record":
        raise ValueError("Org topology changes must use the dedicated reorg lifecycle.")
    snapshot = _governed_subject_snapshot(ctx, subject_type=subject_type, subject_id=subject_id)
    payload = _governance_proposals(ctx)
    proposal_id = f"governance-{subject_type}-{subject_id}-{uuid4().hex[:8]}"
    proposal = {
        "proposal_id": proposal_id,
        "subject_type": subject_type,
        "subject_id": subject_id,
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "owner_role": snapshot["owner_role"],
        "actor": actor,
        "rationale": rationale,
        "current_version": snapshot["version"],
        "current_state": snapshot["state"],
        "current_data": snapshot["data"],
        "proposed_state": proposed_state or snapshot["state"],
        "data": data,
        "created_at_utc": _utc_now_iso(),
        "status": "pending_approval",
    }
    payload["proposals"][proposal_id] = proposal
    _write_json(ctx.governance_proposals_file, payload)
    create_approval_request(
        ctx,
        subject_type="governance_proposal",
        subject_id=proposal_id,
        owner_role=str(snapshot["owner_role"]),
        actor=actor,
        rationale=rationale,
        required_artifact_ids=[],
        review_kind="governed_write",
    )
    _append_event(
        ctx,
        event_type="governance_proposal_created",
        actor=actor,
        payload=proposal,
        record_type=subject_type,
        record_id=subject_id,
    )
    return proposal


def review_governance_proposal(
    ctx: KernelContext,
    *,
    proposal_id: str,
    reviewer: str,
    rationale: str,
    approve: bool,
    reviewed_artifact_ids: list[str],
) -> dict[str, Any]:
    payload = _governance_proposals(ctx)
    proposal = payload["proposals"].get(proposal_id)
    if not isinstance(proposal, dict):
        raise ValueError(f"Unknown governance proposal: {proposal_id}")
    if str(proposal.get("subject_type", "")).strip() == "org_shape_record":
        raise ValueError("Org topology changes must use the dedicated reorg lifecycle.")
    if proposal.get("status") != "pending_approval":
        raise ValueError(f"Governance proposal '{proposal_id}' is not pending approval.")
    if approve:
        _ensure_governance_proposal_fresh(ctx, payload=payload, proposal=proposal)

    approval = upsert_authoritative_record(
        ctx,
        record_type="approval_record",
        record_id=_approval_record_id("governance_proposal", proposal_id, "governed_write"),
        owner_role=str(proposal["owner_role"]),
        actor=reviewer,
        state="active",
        provenance={
            "subject_type": "governance_proposal",
            "subject_id": proposal_id,
            "resolution": "approved" if approve else "rejected",
        },
        data={
            "subject_type": "governance_proposal",
            "subject_id": proposal_id,
            "review_kind": "governed_write",
            "rationale": rationale,
            "required_artifact_ids": reviewed_artifact_ids,
            "status": "approved" if approve else "rejected",
            "reviewer_identity": reviewer,
            "reviewed_artifact_ids": reviewed_artifact_ids,
        },
        bypass_conflict_check=True,
    )
    proposal["status"] = "approved" if approve else "rejected"
    proposal["reviewed_at_utc"] = _utc_now_iso()
    proposal["reviewer_identity"] = reviewer
    proposal["reviewed_artifact_ids"] = reviewed_artifact_ids
    proposal["approval_record_id"] = approval["record_id"]
    _write_json(ctx.governance_proposals_file, payload)
    _append_event(
        ctx,
        event_type="governance_proposal_reviewed",
        actor=reviewer,
        payload=proposal,
        record_type=str(proposal.get("subject_type")),
        record_id=str(proposal.get("subject_id")),
    )
    return proposal


def update_budget_definition(
    ctx: KernelContext,
    *,
    budget_id: str,
    actor: str,
    changes: dict[str, Any],
    governed_write: bool = False,
    provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _budget_payload(ctx)
    budgets = payload.get("budgets", [])
    if not isinstance(budgets, list):
        raise ValueError("Budget payload is invalid.")
    index = next(
        (
            position for position, row in enumerate(budgets)
            if isinstance(row, dict) and str(row.get("budget_id", "")) == budget_id
        ),
        None,
    )
    if index is None:
        raise ValueError(f"Unknown budget record: {budget_id}")
    current = budgets[index]
    owner_role = str(current.get("owner_role", ctx.owner_role))
    if actor != owner_role and not governed_write:
        raise PermissionError(f"Non-owner mutation for budget_record:{budget_id} requires an approved governance proposal.")
    updated = dict(current)
    updated.update(changes)
    updated["version"] = int(current.get("version", 1) or 1) + 1
    updated["updated_at_utc"] = _utc_now_iso()
    updated["updated_by"] = actor
    updated["provenance"] = provenance or {}
    _normalize_budget_row(ctx, updated)
    budgets[index] = updated
    _write_json(ctx.budgets_file, payload)
    _append_event(
        ctx,
        event_type="budget_definition_updated",
        actor=actor,
        payload=updated,
        record_type="budget_record",
        record_id=budget_id,
    )
    return updated


def apply_governance_proposal(
    ctx: KernelContext,
    *,
    proposal_id: str,
    actor: str,
) -> dict[str, Any]:
    payload = _governance_proposals(ctx)
    proposal = payload["proposals"].get(proposal_id)
    if not isinstance(proposal, dict):
        raise ValueError(f"Unknown governance proposal: {proposal_id}")
    if str(proposal.get("subject_type", "")).strip() == "org_shape_record":
        raise ValueError("Org topology changes must use the dedicated reorg lifecycle.")
    if proposal.get("status") != "approved":
        raise ValueError(f"Governance proposal '{proposal_id}' is not approved.")
    _ensure_governance_proposal_fresh(ctx, payload=payload, proposal=proposal)

    subject_type = str(proposal["subject_type"])
    subject_id = str(proposal["subject_id"])
    apply_provenance = {
        "proposal_id": proposal_id,
        "approval_record_id": proposal.get("approval_record_id"),
        "applied_by": actor,
        "proposer": proposal.get("actor"),
        "current_version": proposal.get("current_version"),
        "governed_write": True,
    }
    applied: dict[str, Any]
    if subject_type == "budget_record":
        applied = update_budget_definition(
            ctx,
            budget_id=subject_id,
            actor=actor,
            changes=dict(proposal.get("data", {})),
            governed_write=True,
            provenance=apply_provenance,
        )
    else:
        applied = upsert_authoritative_record(
            ctx,
            record_type=subject_type,
            record_id=subject_id,
            owner_role=str(proposal["owner_role"]),
            actor=actor,
            state=str(proposal.get("proposed_state", "active")),
            provenance=apply_provenance,
            data=dict(proposal.get("data", {})),
            bypass_conflict_check=True,
            governed_write=True,
        )
    proposal["status"] = "applied"
    proposal["applied_at_utc"] = _utc_now_iso()
    proposal["applied_by"] = actor
    proposal["applied_record_id"] = subject_id
    _write_json(ctx.governance_proposals_file, payload)
    _append_event(
        ctx,
        event_type="governance_proposal_applied",
        actor=actor,
        payload=proposal,
        record_type=subject_type,
        record_id=subject_id,
    )
    return proposal


def write_memory_entry(
    ctx: KernelContext,
    *,
    layer: str,
    memory_type: str,
    owner_scope: str,
    source_record_ids: list[str],
    content: dict[str, Any],
    retrieval_metadata: dict[str, Any],
    state: str,
) -> dict[str, Any]:
    if layer not in MEMORY_LAYER_POLICIES:
        raise ValueError(f"Unsupported memory layer: {layer}")
    memory_id = f"memory-{layer}-{uuid4().hex[:10]}"
    semantic_subject = ""
    if layer == "semantic":
        semantic_subject = _semantic_memory_subject(
            {
                "memory_type": memory_type,
                "owner_scope": owner_scope,
                "source_record_ids": source_record_ids,
                "retrieval_metadata": retrieval_metadata,
                "content": content,
            }
        )
        if state == "semantic_approved":
            _supersede_existing_semantic_entries(
                ctx,
                subject=semantic_subject,
                replacement_memory_id=memory_id,
                actor=owner_scope,
            )
    payload = {
        "memory_id": memory_id,
        "memory_type": memory_type,
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "owner_scope": owner_scope,
        "retention_policy": MEMORY_LAYER_POLICIES[layer],
        "retrieval_metadata": retrieval_metadata,
        "source_record_ids": source_record_ids,
        "state": state,
        "created_at_utc": _utc_now_iso(),
        "content": content,
    }
    if layer == "semantic":
        payload["semantic_subject"] = semantic_subject
        payload["is_current"] = state == "semantic_approved"
    _write_json(ctx.memory_root / layer / f"{memory_id}.json", payload)
    _append_event(ctx, event_type="memory_written", actor=owner_scope, payload=payload)
    return payload


def list_memory_entries(ctx: KernelContext, *, layer: str) -> list[dict[str, Any]]:
    layer_root = ctx.memory_root / layer
    entries = [_read_json(path, {}) for path in layer_root.glob("*.json")]
    return sorted(entries, key=_memory_sort_key)


def _move_memory_to_layer(ctx: KernelContext, *, source_path: Path, target_layer: str, state: str) -> dict[str, Any]:
    payload = _read_json(source_path, {})
    payload["state"] = state
    payload["promoted_at_utc"] = _utc_now_iso()
    target_path = ctx.memory_root / target_layer / source_path.name
    _write_json(target_path, payload)
    source_path.unlink(missing_ok=True)
    _append_event(ctx, event_type="memory_promoted", actor=ctx.owner_role, payload={"memory_id": payload.get("memory_id"), "target_layer": target_layer})
    return payload


def promote_stale_memory(ctx: KernelContext, *, source_layer: str, target_layer: str, keep: int) -> None:
    source_root = ctx.memory_root / source_layer
    entries = sorted(
        source_root.glob("*.json"),
        key=lambda path: (
            _parse_utc(str(_read_json(path, {}).get("created_at_utc"))),
            path.name,
        ),
    )
    while len(entries) > keep:
        oldest = entries.pop(0)
        target_state = "archive" if target_layer == "archive" else f"{target_layer}_summary"
        _move_memory_to_layer(ctx, source_path=oldest, target_layer=target_layer, state=target_state)


def retrieve_memory_entries(
    ctx: KernelContext,
    *,
    layer: str,
    reason: str,
    workflow_type: str,
    skill_id: str,
    limit: int = 5,
) -> dict[str, Any]:
    entries = list_memory_entries(ctx, layer=layer)
    if layer == "semantic":
        latest_by_subject: dict[str, dict[str, Any]] = {}
        for entry in entries:
            if entry.get("state") != "semantic_approved":
                continue
            subject = _semantic_memory_subject(entry)
            current = latest_by_subject.get(subject)
            if current is None or _memory_sort_key(entry) > _memory_sort_key(current):
                latest_by_subject[subject] = entry
        entries = sorted(latest_by_subject.values(), key=_memory_sort_key, reverse=True)
    entries = entries[:limit]
    payload = {
        "retrieval_id": f"retrieval-{uuid4().hex[:10]}",
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "layer": layer,
        "reason": reason,
        "workflow_type": workflow_type,
        "skill_id": skill_id,
        "memory_ids": [entry.get("memory_id") for entry in entries],
        "retrieved_at_utc": _utc_now_iso(),
    }
    _append_jsonl(ctx.retrieval_log, payload)
    _append_event(ctx, event_type="memory_retrieved", actor=ctx.owner_role, payload=payload)
    return {"retrieval": payload, "entries": entries}


def _budget_state(current_usage: float, limit: float) -> tuple[str, str]:
    if limit <= 0:
        return "stopped", "hard_stop"
    ratio = current_usage / limit
    if ratio >= 1.0:
        return "stopped", "hard_stop"
    if ratio >= 0.9:
        return "gated", "gate"
    if ratio >= 0.75:
        return "degraded", "degrade"
    if ratio >= 0.5:
        return "warning", "warn"
    return "healthy", "warn"


def budget_report(
    ctx: KernelContext,
    *,
    seed_defaults: bool = False,
    persist: bool = True,
) -> list[dict[str, Any]]:
    payload = _budget_payload(ctx, seed_defaults=seed_defaults, persist=persist)
    budgets = payload.get("budgets", [])
    if not isinstance(budgets, list):
        return []
    return sorted(
        budgets,
        key=lambda row: (
            str(row.get("scope", "")),
            str(row.get("scope_id", "")),
            str(row.get("resource_type", "")),
        ),
    )


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _safe_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _performance_filters_payload(filters: PerformanceFilters) -> dict[str, Any]:
    payload = {
        "since_utc": filters.since_utc,
        "until_utc": filters.until_utc,
        "cycle_id": filters.cycle_id,
        "workflow_type": filters.workflow_type,
        "role_id": filters.role_id,
        "skill_id": filters.skill_id,
        "agent_id": filters.agent_id,
        "org_version_id": filters.org_version_id,
    }
    return {key: value for key, value in payload.items() if value not in (None, "", [])}


def _should_persist_performance_ledger(filters: PerformanceFilters) -> bool:
    return not _performance_filters_payload(filters)


def _scope_budget_rows(
    *,
    scope_type: str,
    scope_id: str,
    entries: list[dict[str, Any]],
    budget_entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    run_ids = {
        str(entry.get("run_id", "")).strip()
        for entry in entries
        if str(entry.get("run_id", "")).strip()
    }
    if not run_ids:
        return []
    if scope_type == "company":
        return [
            row for row in budget_entries
            if str(row.get("scope", "")).strip() == "company"
            and str(row.get("run_id", "")).strip() in run_ids
        ]
    if scope_type in {"agent", "role"}:
        return [
            row for row in budget_entries
            if str(row.get("scope", "")).strip() == "agent"
            and str(row.get("scope_id", "")).strip() == scope_id
            and str(row.get("run_id", "")).strip() in run_ids
        ]
    return [
        row for row in budget_entries
        if str(row.get("scope", "")).strip() == "workflow"
        and str(row.get("scope_id", "")).strip() in run_ids
    ]


def _budget_consumption_entries(ctx: KernelContext) -> list[dict[str, Any]]:
    path = _budget_consumption_path(ctx)
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            payload = json.loads(text)
            if isinstance(payload, dict):
                entries.append(payload)
    return entries


def _aggregate_budget_rows(rows: list[dict[str, Any]]) -> tuple[float, dict[str, Any], list[str], list[str]]:
    budget_buckets: dict[str, dict[str, Any]] = {}
    anonymous_counter = 0
    for row in rows:
        budget_id = str(row.get("budget_id", "")).strip()
        if not budget_id:
            anonymous_counter += 1
            budget_id = f"anonymous-budget-{anonymous_counter}"
        resource_type = str(row.get("resource_type", "")).strip()
        if not resource_type:
            continue
        bucket = budget_buckets.setdefault(
            budget_id,
            {
                "resource_type": resource_type,
                "delta": 0.0,
                "limit": 0.0,
                "budget_usage_ids": [],
            },
        )
        bucket["resource_type"] = resource_type
        bucket["delta"] += _safe_float(row.get("delta"))
        limit = _safe_float(row.get("limit"))
        if limit > 0:
            bucket["limit"] = limit
        budget_usage_id = str(row.get("budget_usage_id", "")).strip()
        if budget_usage_id:
            bucket["budget_usage_ids"].append(budget_usage_id)

    resource_buckets: dict[str, dict[str, Any]] = {}
    source_budget_ids: list[str] = []
    source_budget_usage_ids: list[str] = []
    for budget_id in sorted(budget_buckets):
        bucket = budget_buckets[budget_id]
        resource_type = str(bucket.get("resource_type", "")).strip()
        if not resource_type:
            continue
        resource_bucket = resource_buckets.setdefault(
            resource_type,
            {"current_usage": 0.0, "limit": 0.0, "budget_ids": [], "budget_usage_ids": []},
        )
        resource_bucket["current_usage"] += float(bucket["delta"])
        resource_bucket["limit"] += float(bucket["limit"])
        resource_bucket["budget_ids"].append(budget_id)
        resource_bucket["budget_usage_ids"].extend(bucket["budget_usage_ids"])
        source_budget_ids.append(budget_id)
        source_budget_usage_ids.extend(bucket["budget_usage_ids"])

    details: dict[str, Any] = {}
    ratios: list[float] = []
    for resource_type in sorted(resource_buckets):
        bucket = resource_buckets[resource_type]
        limit = float(bucket["limit"])
        current_usage = float(bucket["current_usage"])
        burn_ratio = current_usage / limit if limit > 0 else 0.0
        ratios.append(min(max(burn_ratio, 0.0), 1.0))
        details[resource_type] = {
            "current_usage": round(current_usage, 4),
            "limit": round(limit, 4),
            "burn_ratio": round(burn_ratio, 4),
            "budget_ids": _stable_unique_ids(bucket["budget_ids"]),
            "budget_usage_ids": _stable_unique_ids(bucket["budget_usage_ids"]),
        }
    burn = round(sum(ratios) / len(ratios), 4) if ratios else 0.0
    return (
        burn,
        details,
        _stable_unique_ids(source_budget_ids),
        _stable_unique_ids(source_budget_usage_ids),
    )


def _aggregate_kpi_contribution(
    *,
    entries: list[dict[str, Any]],
    scope_type: str,
    scope_id: str,
) -> dict[str, Any]:
    run_count = len({str(entry.get("run_id", "")).strip() for entry in entries if str(entry.get("run_id", "")).strip()})
    if scope_type in {"agent", "role"}:
        token_usage = 0.0
        turn_count = 0
        artifact_count = 0
        acceptance_check_count = 0
        for entry in entries:
            agent_ids = entry.get("agent_ids", [])
            token_usage_by_agent = entry.get("token_usage_by_agent", {})
            turn_count_by_agent = entry.get("turn_count_by_agent", {})
            if scope_id in token_usage_by_agent:
                token_usage += _safe_float(token_usage_by_agent.get(scope_id))
            elif scope_id in agent_ids and agent_ids:
                token_usage += _safe_float(entry.get("token_usage")) / max(len(agent_ids), 1)
            if scope_id in turn_count_by_agent:
                turn_count += _safe_int(turn_count_by_agent.get(scope_id))
            elif scope_id in agent_ids:
                turn_count += 1
            if scope_id in agent_ids:
                artifact_count += len(entry.get("artifact_ids", []))
                acceptance_check_count += _safe_int(entry.get("acceptance_check_count"))
        return {
            "run_count": run_count,
            "token_usage": round(token_usage, 4),
            "turn_count": turn_count,
            "artifact_count": artifact_count,
            "acceptance_check_count": acceptance_check_count,
        }

    token_usage = sum(_safe_float(entry.get("token_usage")) for entry in entries)
    turn_count = sum(_safe_int(entry.get("turn_count")) for entry in entries)
    artifact_count = sum(len(entry.get("artifact_ids", [])) for entry in entries)
    acceptance_check_count = sum(_safe_int(entry.get("acceptance_check_count")) for entry in entries)
    return {
        "run_count": run_count,
        "token_usage": round(token_usage, 4),
        "turn_count": turn_count,
        "artifact_count": artifact_count,
        "acceptance_check_count": acceptance_check_count,
    }


def _scorecard_confidence(
    *,
    evidence_completion_rate: float,
    quality_pass_rate: float,
    handoff_quality: float,
    source_run_count: int,
    source_artifact_count: int,
) -> float:
    traceability = 1.0 if source_run_count > 0 and source_artifact_count > 0 else 0.5
    evidence_weight = min(max(evidence_completion_rate, 0.0), 1.0)
    quality_weight = min(max(quality_pass_rate, 0.0), 1.0)
    handoff_weight = min(max(handoff_quality, 0.0), 1.0)
    volume_weight = min(source_run_count / 3.0, 1.0)
    return round((evidence_weight + quality_weight + handoff_weight + traceability + volume_weight) / 5.0, 4)


def materialize_performance_ledger(
    ctx: KernelContext,
    *,
    filters: PerformanceFilters | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    filters = filters or PerformanceFilters()
    since_dt = _parse_utc(filters.since_utc) if filters.since_utc else datetime.fromtimestamp(0, tz=timezone.utc)
    until_dt = _parse_utc(filters.until_utc) if filters.until_utc else datetime.max.replace(tzinfo=timezone.utc)

    run_view = _materialized_view(ctx.view_path("run_outcome"))["records"]
    approval_view = _materialized_view(ctx.view_path("approval_record"))["records"]
    artifact_view = _materialized_view(ctx.view_path("artifact_record"))["records"]
    kpi_view = _materialized_view(ctx.view_path("kpi_snapshot"))["records"]
    budget_entries = _budget_consumption_entries(ctx)

    approvals_by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for approval in approval_view.values():
        if not isinstance(approval, dict):
            continue
        approval_data = approval.get("data", {})
        if not isinstance(approval_data, dict):
            continue
        if str(approval_data.get("subject_type", "")).strip() != "run_outcome":
            continue
        run_id = str(approval_data.get("subject_id", "")).strip()
        if run_id:
            approvals_by_run[run_id].append(approval)

    artifacts_by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for artifact_record in artifact_view.values():
        if not isinstance(artifact_record, dict):
            continue
        artifact_data = artifact_record.get("data", {})
        if not isinstance(artifact_data, dict):
            continue
        run_id = _artifact_run_id(artifact_data)
        if run_id:
            artifacts_by_run[run_id].append(artifact_record)

    kpi_by_run: dict[str, dict[str, Any]] = {}
    for kpi_record in kpi_view.values():
        if not isinstance(kpi_record, dict):
            continue
        kpi_data = kpi_record.get("data", {})
        if not isinstance(kpi_data, dict):
            continue
        run_id = str(kpi_data.get("run_id", "")).strip()
        if run_id:
            kpi_by_run[run_id] = kpi_record

    entries: list[dict[str, Any]] = []
    blueprint_cache: dict[str, dict[str, Any]] = {
        ctx.org_version_id: ctx.blueprint if isinstance(ctx.blueprint, dict) else {}
    }
    for run_record in run_view.values():
        if not isinstance(run_record, dict):
            continue
        run_data = run_record.get("data", {})
        run_provenance = run_record.get("provenance", {})
        if not isinstance(run_data, dict) or not isinstance(run_provenance, dict):
            continue
        run_data_provenance = run_data.get("provenance", {})
        if not isinstance(run_data_provenance, dict):
            run_data_provenance = {}

        run_id = (
            str(run_data.get("run_id", "")).strip()
            or str(run_provenance.get("run_id", "")).strip()
            or str(run_record.get("record_id", "")).replace("run-", "", 1).strip()
        )
        if not run_id:
            continue

        created_at_utc = (
            str(run_record.get("created_at_utc", "")).strip()
            or str(run_data.get("created_at_utc", "")).strip()
            or str(run_provenance.get("created_at_utc", "")).strip()
            or str(run_record.get("updated_at_utc", "")).strip()
            or _utc_now_iso()
        )
        updated_at_utc = str(run_record.get("updated_at_utc", "")).strip() or _utc_now_iso()
        created_at = _parse_utc(created_at_utc)
        if created_at < since_dt or created_at > until_dt:
            continue
        if filters.org_version_id and str(run_record.get("org_version_id", "")).strip() != filters.org_version_id:
            continue

        skill_id = (
            str(run_data.get("skill_id", "")).strip()
            or str(run_provenance.get("skill_id", "")).strip()
            or str(run_data_provenance.get("skill_id", "")).strip()
        )
        workflow_type = (
            str(run_data.get("workflow_type", "")).strip()
            or str(run_provenance.get("workflow_type", "")).strip()
            or str(run_data_provenance.get("workflow_type", "")).strip()
        )
        cycle_id = (
            str(run_data.get("cycle_id", "")).strip()
            or str(run_provenance.get("cycle_id", "")).strip()
        )
        if filters.skill_id and skill_id != filters.skill_id:
            continue
        if filters.workflow_type and workflow_type != filters.workflow_type:
            continue
        if filters.cycle_id and cycle_id != filters.cycle_id:
            continue

        run_org_version_id = str(run_record.get("org_version_id", ctx.org_version_id)).strip() or ctx.org_version_id
        skill_row = _skill_catalog_entry(
            ctx,
            skill_id,
            blueprint=_blueprint_for_org_version(ctx, run_org_version_id, cache=blueprint_cache),
        )
        kpi_record = kpi_by_run.get(run_id, {})
        kpi_data = kpi_record.get("data", {}) if isinstance(kpi_record, dict) else {}
        if not isinstance(kpi_data, dict):
            kpi_data = {}

        run_agent_ids = _stable_unique_ids(
            _string_list(run_data.get("agent_ids"))
            + _string_list(kpi_data.get("agent_ids"))
            + _string_list(skill_row.get("handoff_chain"))
            + _string_list(skill_row.get("default_agents"))
        )
        role_ids = _stable_unique_ids(
            _string_list(run_data.get("role_ids"))
            + _string_list(kpi_data.get("role_ids"))
            + list(run_agent_ids)
        )
        if filters.agent_id and filters.agent_id not in run_agent_ids:
            continue
        if filters.role_id and filters.role_id not in role_ids:
            continue

        token_usage_by_agent = {
            str(agent_id): round(_safe_float(value), 4)
            for agent_id, value in kpi_data.get("token_usage_by_agent", {}).items()
            if str(agent_id).strip()
        } if isinstance(kpi_data.get("token_usage_by_agent"), dict) else {}
        turn_count_by_agent = {
            str(agent_id): _safe_int(value)
            for agent_id, value in kpi_data.get("turn_count_by_agent", {}).items()
            if str(agent_id).strip()
        } if isinstance(kpi_data.get("turn_count_by_agent"), dict) else {}

        attached_artifact_ids = _stable_unique_ids(
            _string_list(run_data.get("attached_artifact_ids"))
            + [
                str(record.get("data", {}).get("artifact_id", "")).strip()
                for record in artifacts_by_run.get(run_id, [])
                if isinstance(record, dict) and isinstance(record.get("data"), dict)
            ]
        )
        approval_record_ids = _stable_unique_ids(
            [
                str(record.get("record_id", "")).strip()
                for record in approvals_by_run.get(run_id, [])
                if isinstance(record, dict)
            ]
        )
        policy_check_results = run_data.get("policy_check_results", {})
        if not isinstance(policy_check_results, dict):
            policy_check_results = {}
        expected_handoff_count = (
            _safe_int(kpi_data.get("expected_handoff_count"))
            or len(_string_list(skill_row.get("handoff_chain")))
            or len(_string_list(skill_row.get("default_agents")))
            or max(len(run_agent_ids), 1)
        )
        actual_handoff_count = (
            _safe_int(kpi_data.get("actual_handoff_count"))
            or _safe_int(kpi_data.get("turn_count"))
            or len(run_agent_ids)
        )
        handoff_quality = round(
            min(actual_handoff_count / expected_handoff_count, 1.0) if expected_handoff_count else 0.0,
            4,
        )
        entries.append(
            {
                "run_id": run_id,
                "company_id": str(run_record.get("company_id", ctx.company_id)).strip(),
                "org_version_id": run_org_version_id,
                "created_at_utc": created_at_utc,
                "updated_at_utc": updated_at_utc,
                "workflow_type": workflow_type,
                "skill_id": skill_id,
                "selected_family": (
                    _optional_text(run_data.get("selected_family"))
                    or _optional_text(run_provenance.get("selected_family"))
                    or _selected_family(ctx)
                ),
                "loop_id": _optional_text(run_data.get("loop_id")) or _optional_text(run_provenance.get("loop_id")),
                "stage_id": _optional_text(run_data.get("stage_id")) or _optional_text(run_provenance.get("stage_id")),
                "cycle_id": cycle_id,
                "completion_state": str(run_data.get("completion_state", run_record.get("state", ""))).strip(),
                "review_status": str(run_data.get("review_status", "")).strip(),
                "evidence_complete": bool(policy_check_results.get("evidence_complete", False)),
                "reviews_complete": bool(policy_check_results.get("reviews_complete", False)),
                "quality_pass": (
                    str(run_data.get("completion_state", run_record.get("state", ""))).strip() == "completed"
                    and str(run_data.get("review_status", "")).strip() == "approved"
                ),
                "handoff_quality": handoff_quality,
                "agent_ids": run_agent_ids,
                "role_ids": role_ids,
                "artifact_ids": attached_artifact_ids,
                "approval_record_ids": approval_record_ids,
                "token_usage": round(
                    _safe_float(kpi_data.get("token_usage")) or _safe_float(run_data.get("token_usage")),
                    4,
                ),
                "token_usage_by_agent": token_usage_by_agent,
                "turn_count": _safe_int(kpi_data.get("turn_count")) or _safe_int(run_data.get("turn_count")),
                "turn_count_by_agent": turn_count_by_agent,
                "artifact_count": _safe_int(kpi_data.get("artifact_count")) or _safe_int(run_data.get("artifact_count")),
                "acceptance_check_count": (
                    _safe_int(kpi_data.get("acceptance_check_count"))
                    or _safe_int(run_data.get("acceptance_check_count"))
                ),
                "expected_handoff_count": expected_handoff_count,
                "actual_handoff_count": actual_handoff_count,
            }
        )

    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        groups[("company", ctx.company_id)].append(entry)
        workflow_id = str(entry.get("workflow_type", "")).strip()
        if workflow_id:
            groups[("workflow", workflow_id)].append(entry)
        skill_id = str(entry.get("skill_id", "")).strip()
        if skill_id:
            groups[("skill", skill_id)].append(entry)
        for role_id in entry.get("role_ids", []):
            if filters.role_id and role_id != filters.role_id:
                continue
            groups[("role", role_id)].append(entry)
        for agent_id in entry.get("agent_ids", []):
            if filters.agent_id and agent_id != filters.agent_id:
                continue
            groups[("agent", agent_id)].append(entry)

    scorecards: list[dict[str, Any]] = []
    for (scope_type, scope_id), scope_entries in sorted(groups.items(), key=lambda item: (item[0][0], item[0][1])):
        source_run_ids = _stable_unique_ids([str(entry.get("run_id", "")).strip() for entry in scope_entries])
        source_artifact_ids = _stable_unique_ids(
            [
                str(artifact_id).strip()
                for entry in scope_entries
                for artifact_id in entry.get("artifact_ids", [])
                if str(artifact_id).strip()
            ]
        )
        source_approval_record_ids = _stable_unique_ids(
            [
                str(approval_id).strip()
                for entry in scope_entries
                for approval_id in entry.get("approval_record_ids", [])
                if str(approval_id).strip()
            ]
        )
        evidence_completion_rate = round(
            sum(1.0 for entry in scope_entries if entry.get("evidence_complete")) / len(scope_entries),
            4,
        ) if scope_entries else 0.0
        quality_pass_rate = round(
            sum(1.0 for entry in scope_entries if entry.get("quality_pass")) / len(scope_entries),
            4,
        ) if scope_entries else 0.0
        handoff_quality = round(
            sum(_safe_float(entry.get("handoff_quality")) for entry in scope_entries) / len(scope_entries),
            4,
        ) if scope_entries else 0.0
        budget_rows = _scope_budget_rows(
            scope_type=scope_type,
            scope_id=scope_id,
            entries=scope_entries,
            budget_entries=budget_entries,
        )
        budget_burn, budget_details, source_budget_ids, source_budget_usage_ids = _aggregate_budget_rows(budget_rows)
        kpi_contribution = _aggregate_kpi_contribution(
            entries=scope_entries,
            scope_type=scope_type,
            scope_id=scope_id,
        )
        execution_timestamps = [
            str(entry.get("created_at_utc", "")).strip() or str(entry.get("updated_at_utc", "")).strip()
            for entry in scope_entries
            if str(entry.get("created_at_utc", "")).strip() or str(entry.get("updated_at_utc", "")).strip()
        ]
        scorecards.append(
            {
                "scope_id": scope_id,
                "scope_type": scope_type,
                "time_window": {
                    "from_utc": min(execution_timestamps) if execution_timestamps else None,
                    "to_utc": max(execution_timestamps) if execution_timestamps else None,
                    "matched_run_count": len(source_run_ids),
                },
                "throughput": float(len(source_run_ids)),
                "evidence_completion_rate": evidence_completion_rate,
                "quality_pass_rate": quality_pass_rate,
                "budget_burn": budget_burn,
                "handoff_quality": handoff_quality,
                "kpi_contribution": kpi_contribution,
                "confidence": _scorecard_confidence(
                    evidence_completion_rate=evidence_completion_rate,
                    quality_pass_rate=quality_pass_rate,
                    handoff_quality=handoff_quality,
                    source_run_count=len(source_run_ids),
                    source_artifact_count=len(source_artifact_ids),
                ),
                "source_run_ids": source_run_ids,
                "source_artifact_ids": source_artifact_ids,
                "source_approval_record_ids": source_approval_record_ids,
                "source_budget_ids": source_budget_ids,
                "source_budget_usage_ids": source_budget_usage_ids,
                "budget_details": budget_details,
                "org_version_ids": sorted(
                    {
                        str(entry.get("org_version_id", "")).strip()
                        for entry in scope_entries
                        if str(entry.get("org_version_id", "")).strip()
                    }
                ),
                "filters": _performance_filters_payload(filters),
            }
        )

    payload = {
        "generated_at_utc": _utc_now_iso(),
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "filters": _performance_filters_payload(filters),
        "entries": entries,
        "scorecards": scorecards,
    }
    if persist and _should_persist_performance_ledger(filters):
        _write_json(_performance_ledger_path(ctx), payload)
    return payload


def performance_report(
    ctx: KernelContext,
    *,
    since_utc: str | None = None,
    until_utc: str | None = None,
    cycle_id: str | None = None,
    workflow_type: str | None = None,
    role_id: str | None = None,
    skill_id: str | None = None,
    agent_id: str | None = None,
    org_version_id: str | None = None,
    persist: bool = True,
) -> list[dict[str, Any]]:
    payload = materialize_performance_ledger(
        ctx,
        filters=PerformanceFilters(
            since_utc=since_utc,
            until_utc=until_utc,
            cycle_id=cycle_id,
            workflow_type=workflow_type,
            role_id=role_id,
            skill_id=skill_id,
            agent_id=agent_id,
            org_version_id=org_version_id,
        ),
        persist=persist,
    )
    scorecards = payload.get("scorecards", [])
    if not isinstance(scorecards, list):
        return []
    return scorecards


def _persist_org_version_snapshot(
    company_root: Path,
    *,
    org_version_id: str,
    blueprint: dict[str, Any],
    skill_catalog: dict[str, Any],
    tooling_snapshot: dict[str, Any] | None = None,
) -> None:
    from .migration_adapter import _write_generated_tool_definition_files

    org_version_root = company_root / "org-versions" / org_version_id
    tool_gates = blueprint.get("tool_gates", [])
    if not isinstance(tool_gates, list):
        tool_gates = []
    tooling_snapshot = tooling_snapshot if isinstance(tooling_snapshot, dict) else {}
    tool_catalog = tooling_snapshot.get("tool_catalog", {}) if isinstance(tooling_snapshot.get("tool_catalog", {}), dict) else {}
    tool_rows = tool_catalog.get("tools", []) if isinstance(tool_catalog.get("tools", []), list) else []
    tool_bindings = tooling_snapshot.get("tool_bindings", []) if isinstance(tooling_snapshot.get("tool_bindings", []), list) else []
    tool_readiness = tooling_snapshot.get("tool_readiness", []) if isinstance(tooling_snapshot.get("tool_readiness", []), list) else []
    _write_json(_org_version_blueprint_path(company_root, org_version_id), blueprint)
    _write_json(org_version_root / "skill-catalog.json", skill_catalog)
    _write_json(org_version_root / "tool-gates.json", {"tool_gates": tool_gates})
    _write_json(org_version_root / "tool-catalog.json", {"tools": tool_rows})
    _write_json(org_version_root / "tool-bindings.json", {"tool_bindings": tool_bindings})
    _write_json(org_version_root / "tool-readiness.json", {"tool_readiness": tool_readiness})
    if tool_rows and tool_bindings and tool_readiness:
        _write_generated_tool_definition_files(
            company_root,
            tool_rows=tool_rows,
            binding_rows=tool_bindings,
            readiness_rows=tool_readiness,
            org_version_id=org_version_id,
            include_active_root=False,
        )


def _ensure_org_version_tooling_snapshot(
    company_root: Path,
    *,
    org_version_id: str,
    tooling_snapshot: dict[str, Any] | None = None,
) -> None:
    org_version_root = company_root / "org-versions" / org_version_id
    bindings_path = org_version_root / "tool-bindings.json"
    readiness_path = org_version_root / "tool-readiness.json"
    if bindings_path.exists() and readiness_path.exists():
        return
    blueprint, skill_catalog = _load_org_version_snapshot(company_root, org_version_id)
    rebuilt_blueprint = _rebuild_reorg_blueprint(
        blueprint,
        skill_catalog=skill_catalog,
    )
    _persist_org_version_snapshot(
        company_root,
        org_version_id=org_version_id,
        blueprint=rebuilt_blueprint,
        skill_catalog=skill_catalog,
        tooling_snapshot=tooling_snapshot,
    )


def _write_active_runtime_tooling_snapshot(
    company_root: Path,
    *,
    tooling_snapshot: dict[str, Any] | None = None,
) -> None:
    from .migration_adapter import _write_generated_tool_definition_files

    tooling_snapshot = tooling_snapshot if isinstance(tooling_snapshot, dict) else {}
    tool_catalog = tooling_snapshot.get("tool_catalog", {}) if isinstance(tooling_snapshot.get("tool_catalog", {}), dict) else {}
    tool_rows = tool_catalog.get("tools", []) if isinstance(tool_catalog.get("tools", []), list) else []
    tool_bindings = tooling_snapshot.get("tool_bindings", []) if isinstance(tooling_snapshot.get("tool_bindings", []), list) else []
    tool_readiness = tooling_snapshot.get("tool_readiness", []) if isinstance(tooling_snapshot.get("tool_readiness", []), list) else []
    _write_json(company_root / "runtime" / "tool-bindings.json", {"tool_bindings": tool_bindings})
    _write_json(company_root / "runtime" / "tool-readiness.json", {"tool_readiness": tool_readiness})
    if tool_rows and tool_bindings and tool_readiness:
        _write_generated_tool_definition_files(
            company_root,
            tool_rows=tool_rows,
            binding_rows=tool_bindings,
            readiness_rows=tool_readiness,
        )


def _tool_catalog_identity(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row.get("id", "")).strip(),
        "source_tool_id": str(row.get("source_tool_id", "")).strip(),
        "selected_family": str(row.get("selected_family", "")).strip(),
        "kind": str(row.get("kind", "")).strip(),
        "summary": str(row.get("summary", "")).strip(),
        "capabilities": _ordered_string_list(row.get("capabilities")),
        "required_runtime": _ordered_string_list(row.get("required_runtime")),
        "required_credentials": _ordered_string_list(row.get("required_credentials")),
        "strategy": str(row.get("strategy", "")).strip(),
        "source_type": str(row.get("source_type", "")).strip(),
        "source_id": str(row.get("source_id", "")).strip(),
    }


def _rows_by_tool_id(rows: Any, *, key: str) -> dict[str, dict[str, Any]]:
    if not isinstance(rows, list):
        return {}
    return {
        str(row.get(key, "")).strip(): dict(row)
        for row in rows
        if isinstance(row, dict) and str(row.get(key, "")).strip()
    }


def _sync_tool_catalog_runtime_state(
    tool_rows: list[dict[str, Any]],
    *,
    binding_rows: list[dict[str, Any]],
    readiness_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    binding_by_tool = _rows_by_tool_id(binding_rows, key="tool_id")
    readiness_by_tool = _rows_by_tool_id(readiness_rows, key="tool_id")
    synced_rows: list[dict[str, Any]] = []
    for raw_row in tool_rows:
        if not isinstance(raw_row, dict):
            continue
        row = dict(raw_row)
        tool_id = str(row.get("id", "")).strip()
        if not tool_id:
            continue
        binding = binding_by_tool.get(tool_id, {})
        readiness = readiness_by_tool.get(tool_id, {})
        missing_requirements = _stable_unique_ids(
            _string_list(binding.get("missing_requirements"))
            + _string_list(readiness.get("missing_requirements"))
        )
        row["missing_requirements"] = missing_requirements
        readiness_status = str(readiness.get("status", row.get("readiness", ""))).strip()
        if readiness_status:
            row["readiness"] = readiness_status
        validation_status = str(readiness.get("validation_status", row.get("validation_status", ""))).strip()
        if validation_status:
            row["validation_status"] = validation_status
        provenance = dict(row.get("provenance", {})) if isinstance(row.get("provenance", {}), dict) else {}
        binding_target = str(binding.get("binding_target", "")).strip()
        if binding_target:
            provenance["binding_target"] = binding_target
        binding_state = str(binding.get("binding_state", "")).strip()
        if binding_state:
            provenance["binding_state"] = binding_state
        if provenance:
            row["provenance"] = provenance
        synced_rows.append(row)
    return synced_rows


def _resolved_reorg_tooling_snapshot(
    *,
    company_root: Path,
    blueprint: dict[str, Any],
    base_tooling: dict[str, Any] | None = None,
    tooling_override_intent: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from .tool_catalog import default_tool_bindings, default_tool_readiness, materialize_tool_runtime

    tool_catalog = blueprint.get("tool_catalog", {}) if isinstance(blueprint.get("tool_catalog", {}), dict) else {}
    blueprint_tool_rows = tool_catalog.get("tools", []) if isinstance(tool_catalog.get("tools", []), list) else []
    if not blueprint_tool_rows:
        return {
            "tool_catalog": {"tools": []},
            "tool_bindings": [],
            "tool_readiness": [],
        }

    base_tooling = base_tooling if isinstance(base_tooling, dict) else {}
    tooling_override_intent = tooling_override_intent if isinstance(tooling_override_intent, dict) else {}
    base_tool_catalog = base_tooling.get("tool_catalog", {}) if isinstance(base_tooling.get("tool_catalog", {}), dict) else {}
    base_tool_rows = base_tool_catalog.get("tools", []) if isinstance(base_tool_catalog.get("tools", []), list) else []
    blueprint_tool_by_id = _rows_by_tool_id(blueprint_tool_rows, key="id")
    base_tool_by_id = _rows_by_tool_id(base_tool_rows, key="id")
    tool_order = [tool_id for tool_id in blueprint_tool_by_id]
    catalog_matches_base = (
        bool(base_tool_by_id)
        and set(base_tool_by_id) == set(blueprint_tool_by_id)
        and all(
            _tool_catalog_identity(base_tool_by_id[tool_id]) == _tool_catalog_identity(blueprint_tool_by_id[tool_id])
            for tool_id in tool_order
        )
    )

    if catalog_matches_base:
        tool_rows = [dict(base_tool_by_id[tool_id]) for tool_id in tool_order]
        base_binding_by_tool = _rows_by_tool_id(base_tooling.get("tool_bindings", []), key="tool_id")
        base_readiness_by_tool = _rows_by_tool_id(base_tooling.get("tool_readiness", []), key="tool_id")
        tool_bindings = [
            dict(base_binding_by_tool[tool_id])
            for tool_id in tool_order
            if tool_id in base_binding_by_tool
        ]
        tool_readiness = [
            dict(base_readiness_by_tool[tool_id])
            for tool_id in tool_order
            if tool_id in base_readiness_by_tool
        ]
    else:
        tool_rows, tool_bindings, tool_readiness = materialize_tool_runtime(
            blueprint_tool_rows,
            repo_root=_repo_root_for_validation(),
            company_root=company_root,
            validated_at_utc=_utc_now_iso(),
        )
        if base_tool_by_id:
            base_binding_by_tool = _rows_by_tool_id(base_tooling.get("tool_bindings", []), key="tool_id")
            base_readiness_by_tool = _rows_by_tool_id(base_tooling.get("tool_readiness", []), key="tool_id")
            tool_row_by_id = _rows_by_tool_id(tool_rows, key="id")
            binding_by_tool = _rows_by_tool_id(tool_bindings, key="tool_id")
            readiness_by_tool = _rows_by_tool_id(tool_readiness, key="tool_id")
            for tool_id in tool_order:
                if (
                    tool_id not in base_tool_by_id
                    or _tool_catalog_identity(base_tool_by_id[tool_id]) != _tool_catalog_identity(blueprint_tool_by_id[tool_id])
                ):
                    continue
                tool_row_by_id[tool_id] = dict(base_tool_by_id[tool_id])
                if tool_id in base_binding_by_tool:
                    binding_by_tool[tool_id] = dict(base_binding_by_tool[tool_id])
                if tool_id in base_readiness_by_tool:
                    readiness_by_tool[tool_id] = dict(base_readiness_by_tool[tool_id])
            tool_rows = [
                dict(tool_row_by_id[tool_id])
                for tool_id in tool_order
                if tool_id in tool_row_by_id
            ]
            tool_bindings = [
                dict(binding_by_tool[tool_id])
                for tool_id in tool_order
                if tool_id in binding_by_tool
            ]
            tool_readiness = [
                dict(readiness_by_tool[tool_id])
                for tool_id in tool_order
                if tool_id in readiness_by_tool
            ]

    blueprint_binding_rows = blueprint.get("tool_bindings", []) if isinstance(blueprint.get("tool_bindings", []), list) else []
    blueprint_readiness_rows = blueprint.get("tool_readiness", []) if isinstance(blueprint.get("tool_readiness", []), list) else []
    default_binding_by_tool = _rows_by_tool_id(default_tool_bindings(blueprint_tool_rows), key="tool_id")
    default_readiness_by_tool = _rows_by_tool_id(default_tool_readiness(blueprint_tool_rows), key="tool_id")
    blueprint_binding_by_tool = _rows_by_tool_id(blueprint_binding_rows, key="tool_id")
    blueprint_readiness_by_tool = _rows_by_tool_id(blueprint_readiness_rows, key="tool_id")
    explicit_binding_overrides = bool(tooling_override_intent.get("tool_bindings"))
    explicit_readiness_overrides = bool(tooling_override_intent.get("tool_readiness"))
    if not explicit_binding_overrides:
        explicit_binding_overrides = bool(blueprint_binding_by_tool) and blueprint_binding_by_tool != default_binding_by_tool
    if not explicit_readiness_overrides:
        explicit_readiness_overrides = bool(blueprint_readiness_by_tool) and blueprint_readiness_by_tool != default_readiness_by_tool

    if explicit_binding_overrides or explicit_readiness_overrides:
        binding_by_tool = _rows_by_tool_id(tool_bindings, key="tool_id")
        readiness_by_tool = _rows_by_tool_id(tool_readiness, key="tool_id")
        for tool_id, row in blueprint_binding_by_tool.items():
            if tool_id in blueprint_tool_by_id:
                binding_by_tool[tool_id] = {**binding_by_tool.get(tool_id, {}), **row}
        for tool_id, row in blueprint_readiness_by_tool.items():
            if tool_id in blueprint_tool_by_id:
                readiness_by_tool[tool_id] = {**readiness_by_tool.get(tool_id, {}), **row}
        tool_bindings = [
            dict(binding_by_tool[tool_id])
            for tool_id in tool_order
            if tool_id in binding_by_tool
        ]
        tool_readiness = [
            dict(readiness_by_tool[tool_id])
            for tool_id in tool_order
            if tool_id in readiness_by_tool
        ]

    tool_rows = _sync_tool_catalog_runtime_state(
        tool_rows,
        binding_rows=tool_bindings,
        readiness_rows=tool_readiness,
    )
    return {
        "tool_catalog": {"tools": tool_rows},
        "tool_bindings": tool_bindings,
        "tool_readiness": tool_readiness,
    }


def _generated_agent_docs_payload(role_charters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for charter in role_charters:
        if not isinstance(charter, dict):
            continue
        role_id = str(charter.get("role_id", "")).strip()
        if not role_id:
            continue
        source_role_id = str(charter.get("source_role_id", "")).strip() or role_id
        display_name = str(charter.get("display_name", "")).strip() or role_id
        docs.append(
            {
                "agent_id": role_id,
                "source_role_id": source_role_id,
                "body": "\n".join(
                    [
                        "---",
                        "model: sonnet",
                        f"source_role_id: {source_role_id}",
                        "---",
                        "",
                        f"Role: {display_name}",
                        f"Charter: {str(charter.get('charter', '')).strip()}",
                        f"Decision Scope: {str(charter.get('decision_scope', '')).strip()}",
                        f"Primary KPIs: {', '.join(_string_list(charter.get('primary_kpis')))}",
                    ]
                ),
            }
        )
    return docs


def _generated_skill_docs_payload(skill_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in skill_rows:
        if not isinstance(row, dict):
            continue
        skill_id = str(row.get("id", "")).strip()
        if not skill_id:
            continue
        frontmatter = yaml.safe_dump(
            {
                "id": skill_id,
                "department": row.get("department", ""),
                "phase": row.get("phase", ""),
                "selected_family": row.get("selected_family", ""),
                "loop_id": row.get("loop_id", ""),
                "stage_id": row.get("stage_id", ""),
                "stage_order": row.get("stage_order", ""),
                "summary": row.get("summary", ""),
                "source_skill_id": row.get("source_skill_id", ""),
                "strategy": row.get("strategy", ""),
                "source_type": row.get("source_type", ""),
                "source_id": row.get("source_id", ""),
                "readiness": row.get("readiness", ""),
                "validation_status": row.get("validation_status", ""),
                "last_validated_at": row.get("last_validated_at", ""),
                "tool_gate_id": row.get("tool_gate_id", ""),
                "tool_policy": row.get("tool_policy", {}),
            },
            allow_unicode=True,
            sort_keys=False,
        ).strip()
        docs.append(
            {
                "skill_id": skill_id,
                "body": "\n".join(
                    [
                        "---",
                        frontmatter,
                        "---",
                        "",
                        "Operate this generated company workflow using the attached runtime metadata.",
                        f"Stage Required Artifacts: {', '.join(_string_list(row.get('stage_required_artifacts')))}",
                        f"Stage Required Reviews: {', '.join(_string_list(row.get('stage_required_reviews')))}",
                        f"Tool Gate: {row.get('tool_gate_id', '-')}",
                        f"Acceptance Checks: {', '.join(_string_list(row.get('acceptance_checks')))}",
                        f"Expected Outputs: {', '.join(_string_list(row.get('output')))}",
                    ]
                ),
            }
        )
    return docs


def _sync_generated_runtime_definitions(
    blueprint: dict[str, Any],
    *,
    skill_catalog: dict[str, Any],
) -> dict[str, Any]:
    role_charters = blueprint.get("role_charters", [])
    if not isinstance(role_charters, list):
        role_charters = []
    skill_rows = skill_catalog.get("skills", []) if isinstance(skill_catalog, dict) else []
    if not isinstance(skill_rows, list):
        skill_rows = []
    return {
        **blueprint,
        "generated_definitions": {
            "agents": _generated_agent_docs_payload(role_charters),
            "skills": _generated_skill_docs_payload(skill_rows),
        },
    }


def _preserved_reorg_skill_policy(
    *,
    blueprint: dict[str, Any],
    skill_row: dict[str, Any],
    generated_gate_row: dict[str, Any],
    available_tool_ids: set[str],
    available_tool_capabilities: set[str],
    filter_against_available_tools: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    existing_skill_rows = blueprint.get("skill_catalog", {}).get("skills", []) if isinstance(blueprint.get("skill_catalog", {}), dict) else []
    if not isinstance(existing_skill_rows, list):
        existing_skill_rows = []
    existing_tool_gates = blueprint.get("tool_gates", []) if isinstance(blueprint.get("tool_gates", []), list) else []
    existing_skill_by_id = {
        str(row.get("id", "")).strip(): row
        for row in existing_skill_rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    existing_skill_by_source = {
        str(row.get("source_skill_id", "")).strip(): row
        for row in existing_skill_rows
        if isinstance(row, dict) and str(row.get("source_skill_id", "")).strip()
    }
    existing_gate_by_skill = {
        str(row.get("skill_id", "")).strip(): row
        for row in existing_tool_gates
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    current_skill_id = str(skill_row.get("id", "")).strip()
    source_skill_id = str(skill_row.get("source_skill_id", "")).strip()
    existing_skill_row = (
        existing_skill_by_id.get(current_skill_id)
        or existing_skill_by_id.get(source_skill_id)
        or existing_skill_by_source.get(source_skill_id)
        or {}
    )
    existing_gate_row = existing_gate_by_skill.get(str(existing_skill_row.get("id", "")).strip()) or existing_gate_by_skill.get(source_skill_id) or {}
    generated_policy = _tool_policy_snapshot_from_gate(generated_gate_row)
    preserved_policy = (
        dict(skill_row.get("tool_policy", {}))
        if isinstance(skill_row.get("tool_policy", {}), dict) and skill_row.get("tool_policy")
        else (
            dict(existing_skill_row.get("tool_policy", {}))
            if isinstance(existing_skill_row.get("tool_policy", {}), dict) and existing_skill_row.get("tool_policy")
            else _tool_policy_snapshot_from_gate(existing_gate_row) if isinstance(existing_gate_row, dict) and existing_gate_row else {}
        )
    )
    filtered_preserved_policy = dict(preserved_policy)
    policy_list_filters = {
        "allowed_tool_ids": available_tool_ids,
        "required_tool_ids": available_tool_ids,
        "prohibited_tool_ids": available_tool_ids,
        "required_tool_capabilities": available_tool_capabilities,
        "prohibited_tool_capabilities": available_tool_capabilities,
    }
    for key, available_values in policy_list_filters.items():
        filtered_values = [
            value
            for value in _ordered_string_list(preserved_policy.get(key))
            if not filter_against_available_tools or value in available_values
        ]
        if filtered_values or key in preserved_policy:
            filtered_preserved_policy[key] = filtered_values
        else:
            filtered_preserved_policy.pop(key, None)
    merged_policy = {**generated_policy, **filtered_preserved_policy}
    preferred_tool_ids_specified = isinstance(existing_gate_row, dict) and "preferred_tool_ids" in existing_gate_row
    preferred_tool_ids = (
        [
            tool_id
            for tool_id in _ordered_string_list(existing_gate_row.get("preferred_tool_ids"))
            if not filter_against_available_tools or tool_id in available_tool_ids
        ]
        if preferred_tool_ids_specified
        else _ordered_string_list(generated_gate_row.get("preferred_tool_ids"))
    )
    merged_gate_row = {
        **generated_gate_row,
        "preferred_tool_ids": preferred_tool_ids,
        "allowed_tool_ids": _ordered_string_list(merged_policy.get("allowed_tool_ids")),
        "required_tool_ids": _ordered_string_list(merged_policy.get("required_tool_ids")),
        "prohibited_tool_ids": _ordered_string_list(merged_policy.get("prohibited_tool_ids")),
        "required_capabilities": _ordered_string_list(merged_policy.get("required_tool_capabilities")),
        "prohibited_capabilities": _ordered_string_list(merged_policy.get("prohibited_tool_capabilities")),
        "allow_degraded_tools": bool(merged_policy.get("allow_degraded_tools", generated_gate_row.get("allow_degraded_tools", False))),
        "execution_mode": str(merged_policy.get("execution_mode", generated_gate_row.get("execution_mode", ""))).strip()
        or str(generated_gate_row.get("execution_mode", "")).strip()
        or "best_effort",
    }
    return merged_policy, merged_gate_row


def _rebuild_reorg_blueprint(
    blueprint: dict[str, Any],
    *,
    skill_catalog: dict[str, Any],
) -> dict[str, Any]:
    normalized_skill_catalog = skill_catalog if isinstance(skill_catalog, dict) else {"skills": []}
    skill_rows = normalized_skill_catalog.get("skills", [])
    if not isinstance(skill_rows, list):
        skill_rows = []

    blueprint_selected_family = str(
        blueprint.get("selected_family") or blueprint.get("proposed_family") or ""
    ).strip()
    normalized_skill_rows = [
        row
        for row in skill_rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    ]
    tool_catalog = blueprint.get("tool_catalog", {})
    tool_catalog_rows = tool_catalog.get("tools") if isinstance(tool_catalog, dict) else None
    filter_against_available_tools = isinstance(tool_catalog_rows, list)
    tool_rows = tool_catalog_rows if filter_against_available_tools else []
    from .company_builder import build_company_tool_gates

    rebuilt_tool_gates = build_company_tool_gates(normalized_skill_rows, tool_rows)
    available_tool_ids = {
        str(row.get("id", "")).strip()
        for row in tool_rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    available_tool_capabilities = {
        capability
        for row in tool_rows
        if isinstance(row, dict)
        for capability in _ordered_string_list(row.get("capabilities"))
    }
    tool_gate_by_skill = {
        str(row.get("skill_id", "")).strip(): row
        for row in rebuilt_tool_gates
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    rebuilt_tool_gates = []
    for row in normalized_skill_rows:
        generated_gate_row = tool_gate_by_skill.get(str(row.get("id", "")).strip(), {})
        merged_policy, merged_gate_row = _preserved_reorg_skill_policy(
            blueprint=blueprint,
            skill_row=row,
            generated_gate_row=generated_gate_row,
            available_tool_ids=available_tool_ids,
            available_tool_capabilities=available_tool_capabilities,
            filter_against_available_tools=filter_against_available_tools,
        )
        row["tool_gate_id"] = str(merged_gate_row.get("tool_gate_id", "")).strip()
        row["tool_policy"] = merged_policy
        rebuilt_tool_gates.append(merged_gate_row)
    skill_graph_rows: list[dict[str, Any]] = []
    handoff_edges: list[dict[str, str]] = []
    review_gates: list[dict[str, Any]] = []
    for row in normalized_skill_rows:
        skill_id = str(row.get("id", "")).strip()
        handoff_chain = _ordered_string_list(row.get("handoff_chain"))
        required_artifacts = _ordered_string_list(row.get("stage_required_artifacts"))
        required_reviews = _ordered_string_list(row.get("stage_required_reviews"))
        required_checks = _ordered_string_list(row.get("acceptance_checks"))
        required_outputs = _ordered_string_list(row.get("output"))
        selected_family = str(row.get("selected_family", blueprint_selected_family)).strip()
        graph_row = {
            "skill_id": skill_id,
            "phase": str(row.get("phase", "")).strip(),
            "selected_family": selected_family,
            "loop_id": str(row.get("loop_id", "")).strip(),
            "stage_id": str(row.get("stage_id", "")).strip(),
            "stage_order": row.get("stage_order"),
            "stage_required_artifacts": required_artifacts,
            "stage_required_reviews": required_reviews,
            "handoff_chain": handoff_chain,
            "acceptance_checks": required_checks,
            "output": required_outputs,
        }
        skill_graph_rows.append(graph_row)
        handoff_edges.extend(
            {
                "skill_id": skill_id,
                "from": src,
                "to": dst,
            }
            for src, dst in zip(handoff_chain, handoff_chain[1:])
        )
        review_gates.append(
            {
                "skill_id": skill_id,
                "phase": graph_row["phase"],
                "selected_family": selected_family,
                "loop_id": graph_row["loop_id"],
                "stage_id": graph_row["stage_id"],
                "stage_order": graph_row["stage_order"],
                "stage_required_artifacts": required_artifacts,
                "stage_required_reviews": required_reviews,
                "required_checks": required_checks,
                "required_outputs": required_outputs,
            }
        )

    normalized_blueprint = {
        **blueprint,
        "skill_catalog": normalized_skill_catalog,
        "skills": [str(row["id"]).strip() for row in normalized_skill_rows],
        "skill_graph": {
            "skills": skill_graph_rows,
            "handoff_edges": handoff_edges,
        },
        "review_gates": review_gates,
        "tool_gates": rebuilt_tool_gates,
    }
    company_id = str(normalized_blueprint.get("company_id", "")).strip()
    selected_family = str(
        normalized_blueprint.get("selected_family") or normalized_blueprint.get("proposed_family") or ""
    ).strip()
    if company_id and selected_family:
        try:
            normalized_blueprint["operating_loop_templates"] = _reorg_operating_loop_templates(
                company_id=company_id,
                family_id=selected_family,
            )
        except KeyError as exc:
            raise ValueError(f"Unsupported reorg selected_family: {selected_family}") from exc
    return _sync_generated_runtime_definitions(
        normalized_blueprint,
        skill_catalog=normalized_skill_catalog,
    )


def _sync_policy_record_to_blueprint(
    ctx: KernelContext,
    *,
    blueprint: dict[str, Any],
    actor: str,
    provenance: dict[str, Any],
) -> dict[str, Any]:
    policy_payload = _policy_payload_from_blueprint(blueprint)
    policies_view = _materialized_view(ctx.view_path("policy_record"))
    current_record = policies_view["records"].get("policy-company-default")
    fallback_owner = (
        str(current_record.get("owner_role", ctx.owner_role))
        if isinstance(current_record, dict)
        else ctx.owner_role
    )
    owner_role = _policy_owner_role_from_blueprint(blueprint, fallback=fallback_owner)
    if (
        isinstance(current_record, dict)
        and current_record.get("data", {}) == policy_payload
        and str(current_record.get("owner_role", "")).strip() == owner_role
    ):
        return current_record
    state = str(current_record.get("state", "active")) if isinstance(current_record, dict) else "active"
    return upsert_authoritative_record(
        ctx,
        record_type="policy_record",
        record_id="policy-company-default",
        owner_role=owner_role,
        actor=actor,
        state=state,
        provenance=provenance,
        data=policy_payload,
        bypass_conflict_check=True,
        governed_write=True,
    )


def _policy_owner_role_from_blueprint(blueprint: dict[str, Any], *, fallback: str) -> str:
    decision_rights = blueprint.get("decision_rights", {})
    if isinstance(decision_rights, dict):
        org_owner = str(decision_rights.get("org_owner", "")).strip()
        if org_owner:
            return org_owner
    return str(fallback).strip()


def _write_generated_definitions(company_root: Path, blueprint: dict[str, Any]) -> None:
    generated = blueprint.get("generated_definitions", {})
    if not isinstance(generated, dict):
        return
    for agent_doc in generated.get("agents", []):
        if not isinstance(agent_doc, dict):
            continue
        agent_id = str(agent_doc.get("agent_id", "")).strip()
        body = str(agent_doc.get("body", "")).strip()
        if not agent_id or not body:
            continue
        path = company_root / "generated" / "agents" / f"{agent_id}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body + "\n", encoding="utf-8")
    for skill_doc in generated.get("skills", []):
        if not isinstance(skill_doc, dict):
            continue
        skill_id = str(skill_doc.get("skill_id", "")).strip()
        body = str(skill_doc.get("body", "")).strip()
        if not skill_id or not body:
            continue
        path = company_root / "generated" / "skills" / skill_id / "SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body + "\n", encoding="utf-8")


def _validate_reorg_snapshot(
    *,
    company_root: Path,
    company_id: str,
    blueprint: dict[str, Any],
    skill_catalog: dict[str, Any],
) -> None:
    repo_root = _repo_root_for_validation()
    validate_payload(repo_root, "blueprint", blueprint)
    _validate_blueprint_integrity(repo_root, blueprint)
    company_cfg, skills_cfg = _runtime_configs_for_validation(
        company_id=company_id,
        blueprint=blueprint,
        skill_catalog=skill_catalog,
    )
    company_root.mkdir(parents=True, exist_ok=True)
    staging_root = _create_validation_staging_root(
        company_root,
        prefix=".opentower-reorg-validate-",
    )
    try:
        _write_generated_definitions(staging_root, blueprint)
        try:
            validate_repository_integrity(
                repo_root,
                company_cfg,
                skills_cfg,
                extra_definition_roots=[staging_root / "generated"],
                enforce_department_minimums=False,
            )
        except ConfigError as exc:
            raise ValueError(f"Invalid reorg snapshot: {exc}") from exc
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)


def _update_org_history_status(
    ctx: KernelContext,
    *,
    org_version_id: str,
    status: str,
    extra: dict[str, Any] | None = None,
) -> None:
    payload = _org_history_payload(ctx)
    history = payload.get("history", [])
    for entry in history:
        if isinstance(entry, dict) and str(entry.get("org_version_id", "")).strip() == org_version_id:
            entry["status"] = status
            if extra:
                entry.update(extra)
            _write_json(ctx.org_history_file, payload)
            return


def list_reorg_proposals(ctx: KernelContext) -> list[dict[str, Any]]:
    payload = _reorg_proposals(ctx)
    proposals = payload.get("proposals", {})
    if not isinstance(proposals, dict):
        return []
    return sorted(
        proposals.values(),
        key=lambda row: (
            str(row.get("created_at_utc", "")),
            str(row.get("proposal_id", "")),
        ),
    )


def _tooling_records_for_run_ids(
    ctx: KernelContext,
    *,
    run_ids: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    run_id_set = {str(run_id).strip() for run_id in run_ids if str(run_id).strip()}
    run_id_order = {
        str(run_id).strip(): index
        for index, run_id in enumerate(run_ids)
        if str(run_id).strip()
    }
    run_records = [
        row
        for row in _materialized_view(ctx.view_path("run_outcome"))["records"].values()
        if isinstance(row, dict)
        and str(row.get("data", {}).get("run_id", row.get("record_id", "").replace("run-", "", 1))).strip() in run_id_set
    ]
    run_records.sort(
        key=lambda row: run_id_order.get(
            str(row.get("data", {}).get("run_id", row.get("record_id", "").replace("run-", "", 1))).strip(),
            len(run_id_order),
        )
    )
    backlog_records = [
        row
        for row in _materialized_view(ctx.view_path("backlog_item"))["records"].values()
        if isinstance(row, dict)
        and str(row.get("data", {}).get("run_id", "")).strip() in run_id_set
        and (
            str(row.get("record_id", "")).startswith("backlog-tooling-")
            or str(row.get("data", {}).get("summary", "")).strip()
        )
    ]
    tool_output_records = [
        row
        for row in _materialized_view(ctx.view_path("tool_output_record"))["records"].values()
        if isinstance(row, dict) and str(row.get("data", {}).get("run_id", "")).strip() in run_id_set
    ]
    incidents = [
        row
        for row in list_incidents(ctx)
        if str(row.get("data", {}).get("run_id", "")).strip() in run_id_set
        and str(row.get("data", {}).get("category", "")).strip() == "tooling"
    ]
    return run_records, backlog_records, tool_output_records, incidents


def _tooling_scope_state(
    ctx: KernelContext,
    *,
    scope_type: str,
    scope_id: str | None,
    filters: PerformanceFilters,
) -> dict[str, Any]:
    ledger_evidence = _select_scorecard_evidence(
        ctx,
        scope_type=scope_type,
        scope_id=scope_id,
        filters=filters,
    )
    source_run_ids = [str(run_id).strip() for run_id in ledger_evidence.get("source_run_ids", []) if str(run_id).strip()]
    run_records, backlog_records, tool_output_records, incidents = _tooling_records_for_run_ids(
        ctx,
        run_ids=source_run_ids,
    )

    tooling_runs: list[dict[str, Any]] = []
    for run_record in run_records:
        run_data = run_record.get("data", {}) if isinstance(run_record.get("data"), dict) else {}
        tooling_status = str(run_data.get("tooling_status", "")).strip()
        tooling_session_count = _safe_int(run_data.get("tooling_session_count"))
        if not tooling_status and tooling_session_count <= 0:
            continue
        tooling_runs.append(run_record)

    blocked_run_ids = _stable_unique_ids(
        [
            str(run_record.get("data", {}).get("run_id", "")).strip()
            for run_record in tooling_runs
            if isinstance(run_record.get("data"), dict)
            and str(run_record.get("data", {}).get("tooling_status", "")).strip() == "blocked"
        ]
    )
    degraded_run_ids = _stable_unique_ids(
        [
            str(run_record.get("data", {}).get("run_id", "")).strip()
            for run_record in tooling_runs
            if isinstance(run_record.get("data"), dict)
            and str(run_record.get("data", {}).get("tooling_status", "")).strip() == "degraded"
        ]
    )
    blocked_tool_ids = _stable_unique_ids(
        [
            str(tool_id).strip()
            for run_record in tooling_runs
            for session in run_record.get("data", {}).get("tooling_sessions", [])
            if isinstance(session, dict)
            for tool_id in session.get("blocked_tool_ids", [])
            if str(tool_id).strip()
        ]
    )
    degraded_tool_ids = _stable_unique_ids(
        [
            str(tool_id).strip()
            for run_record in tooling_runs
            for session in run_record.get("data", {}).get("tooling_sessions", [])
            if isinstance(session, dict)
            for tool_id in session.get("degraded_tool_ids", [])
            if str(tool_id).strip()
        ]
    )
    blocking_reasons = _stable_unique_ids(
        [
            str(reason).strip()
            for run_record in tooling_runs
            for session in run_record.get("data", {}).get("tooling_sessions", [])
            if isinstance(session, dict)
            for reason in session.get("blocking_reasons", [])
            if str(reason).strip()
        ]
    )
    remediation_actions = _stable_unique_ids(
        [
            str(action).strip()
            for record in tool_output_records
            if isinstance(record.get("data"), dict)
            for action in record.get("data", {}).get("remediation_actions", [])
            if str(action).strip()
        ]
    )
    source_incident_ids = _stable_unique_ids(
        [str(row.get("record_id", "")).strip() for row in incidents if str(row.get("record_id", "")).strip()]
    )
    source_backlog_record_ids = _stable_unique_ids(
        [str(row.get("record_id", "")).strip() for row in backlog_records if str(row.get("record_id", "")).strip()]
    )
    impacted_skill_ids = _stable_unique_ids(
        [
            str(run_record.get("data", {}).get("skill_id", "")).strip()
            for run_record in tooling_runs
            if isinstance(run_record.get("data"), dict) and str(run_record.get("data", {}).get("skill_id", "")).strip()
        ]
    )
    external_tool_usage = round(
        sum(
            _safe_float(run_record.get("data", {}).get("tooling_external_usage"))
            for run_record in tooling_runs
            if isinstance(run_record.get("data"), dict)
        ),
        4,
    )
    quota_decisions = _stable_unique_ids(
        [
            str(session.get("quota_decision", "")).strip()
            for run_record in tooling_runs
            for session in run_record.get("data", {}).get("tooling_sessions", [])
            if isinstance(session, dict) and str(session.get("quota_decision", "")).strip()
        ]
    )
    return {
        "ledger_evidence": ledger_evidence,
        "source_run_ids": source_run_ids,
        "tooling_runs": tooling_runs,
        "blocked_run_ids": blocked_run_ids,
        "degraded_run_ids": degraded_run_ids,
        "blocked_tool_ids": blocked_tool_ids,
        "degraded_tool_ids": degraded_tool_ids,
        "blocking_reasons": blocking_reasons,
        "remediation_actions": remediation_actions,
        "source_incident_ids": source_incident_ids,
        "source_backlog_record_ids": source_backlog_record_ids,
        "impacted_skill_ids": impacted_skill_ids,
        "external_tool_usage": external_tool_usage,
        "quota_decisions": quota_decisions,
    }


def _tool_policy_snapshot_from_gate(gate_row: dict[str, Any]) -> dict[str, Any]:
    return {
        "execution_mode": str(gate_row.get("execution_mode", "")).strip() or "best_effort",
        "allow_degraded_tools": bool(gate_row.get("allow_degraded_tools", False)),
        "allowed_tool_ids": _stable_unique_ids([str(item).strip() for item in gate_row.get("allowed_tool_ids", [])]),
        "required_tool_ids": _stable_unique_ids([str(item).strip() for item in gate_row.get("required_tool_ids", [])]),
        "prohibited_tool_ids": _stable_unique_ids([str(item).strip() for item in gate_row.get("prohibited_tool_ids", [])]),
        "required_tool_capabilities": _stable_unique_ids([str(item).strip() for item in gate_row.get("required_capabilities", [])]),
        "prohibited_tool_capabilities": _stable_unique_ids([str(item).strip() for item in gate_row.get("prohibited_capabilities", [])]),
    }


def _skill_policy_snapshots(
    ctx: KernelContext,
    *,
    skill_ids: list[str],
    org_version_id: str,
) -> list[dict[str, Any]]:
    from .migration_adapter import _backfill_tooling_governance, _tool_runtime_payload

    company_root = _company_root_from_ctx(ctx)
    blueprint, skill_catalog = _load_org_version_snapshot(company_root, org_version_id)
    tooling = _tool_runtime_payload(company_root, org_version_id)
    blueprint, skill_catalog, tooling = _backfill_tooling_governance(
        blueprint=blueprint,
        skills_cfg=skill_catalog,
        tooling=tooling,
    )
    catalog_rows = skill_catalog.get("skills", []) if isinstance(skill_catalog.get("skills", []), list) else []
    skill_by_id = {
        str(row.get("id", "")).strip(): row
        for row in catalog_rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    tool_gates = tooling.get("tool_gates", []) if isinstance(tooling.get("tool_gates", []), list) else []
    if not tool_gates:
        tool_gates = blueprint.get("tool_gates", []) if isinstance(blueprint.get("tool_gates", []), list) else []
    tool_gate_by_id = {
        str(row.get("tool_gate_id", "")).strip(): row
        for row in tool_gates
        if isinstance(row, dict) and str(row.get("tool_gate_id", "")).strip()
    }
    tool_gate_by_skill = {
        str(row.get("skill_id", "")).strip(): row
        for row in tool_gates
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    snapshots: list[dict[str, Any]] = []
    for skill_id in _stable_unique_ids(skill_ids):
        skill_row = skill_by_id.get(skill_id)
        if not isinstance(skill_row, dict):
            continue
        tool_gate_id = str(skill_row.get("tool_gate_id", "")).strip()
        tool_gate = tool_gate_by_id.get(tool_gate_id) or tool_gate_by_skill.get(skill_id) or {}
        tool_policy = (
            dict(skill_row.get("tool_policy", {}))
            if isinstance(skill_row.get("tool_policy", {}), dict)
            else {}
        )
        if not tool_policy and isinstance(tool_gate, dict):
            tool_policy = _tool_policy_snapshot_from_gate(tool_gate)
        snapshots.append(
            {
                "skill_id": skill_id,
                "department": str(skill_row.get("department", "")).strip(),
                "phase": str(skill_row.get("phase", "")).strip(),
                "selected_family": str(skill_row.get("selected_family", "")).strip(),
                "tool_gate_id": tool_gate_id or str(tool_gate.get("tool_gate_id", "")).strip(),
                "tool_policy": tool_policy,
                "tool_gate": dict(tool_gate) if isinstance(tool_gate, dict) else {},
            }
        )
    return snapshots


def _policy_org_version_id_for_tooling_scope(
    company_root: Path,
    *,
    scope_state: dict[str, Any],
    filters: PerformanceFilters,
) -> str:
    filtered_org_version_id = str(filters.org_version_id or "").strip()
    if filtered_org_version_id:
        return filtered_org_version_id
    source_org_version_ids = _stable_unique_ids(
        [
            str(run_record.get("org_version_id", "")).strip()
            for run_record in scope_state.get("tooling_runs", [])
            if isinstance(run_record, dict) and str(run_record.get("org_version_id", "")).strip()
        ]
    )
    if source_org_version_ids:
        org_history_path = company_root / "collaboration-kernel" / ORG_HISTORY_FILENAME
        org_history_payload = _read_json(org_history_path, {"history": []})
        history_rows = org_history_payload.get("history", []) if isinstance(org_history_payload, dict) else []
        history_order = {
            version_id: index
            for index, entry in enumerate(history_rows if isinstance(history_rows, list) else [])
            if isinstance(entry, dict)
            for version_id in [str(entry.get("org_version_id", "")).strip()]
            if version_id
        }
        ordered_source_org_version_ids = sorted(
            enumerate(source_org_version_ids),
            key=lambda item: (
                history_order.get(item[1], len(history_order)),
                item[0],
            ),
        )
        return ordered_source_org_version_ids[0][1]
    return _active_org_version_id(company_root)


def build_tooling_remediation_candidates(
    ctx: KernelContext,
    *,
    actor: str,
    scope_type: str,
    scope_id: str | None = None,
    filters: PerformanceFilters | None = None,
) -> list[dict[str, Any]]:
    filters = filters or PerformanceFilters()
    scope_state = _tooling_scope_state(
        ctx,
        scope_type=scope_type,
        scope_id=scope_id,
        filters=filters,
    )
    scope_key = str(scope_id).strip() if scope_id is not None else _default_reorg_scope_id(ctx, scope_type)
    if not scope_state["tooling_runs"]:
        return []
    company_root = _company_root_from_ctx(ctx)
    policy_org_version_id = _policy_org_version_id_for_tooling_scope(
        company_root,
        scope_state=scope_state,
        filters=filters,
    )
    skill_policy_snapshots = _skill_policy_snapshots(
        ctx,
        skill_ids=list(scope_state["impacted_skill_ids"]),
        org_version_id=policy_org_version_id,
    )

    blocking_reasons = list(scope_state["blocking_reasons"])
    remediation_actions = list(scope_state["remediation_actions"])
    missing_credentials = [reason for reason in blocking_reasons if "missing_credential:" in reason]
    quota_pressure = any(decision in {"block", "degrade"} for decision in scope_state["quota_decisions"])
    missing_capabilities = any(reason.startswith("missing_required_capabilities:") for reason in blocking_reasons)
    multi_skill_impact = len(scope_state["impacted_skill_ids"]) > 1
    repeated_blocking = len(scope_state["blocked_run_ids"]) >= 2 or len(scope_state["source_incident_ids"]) >= 2

    candidate_specs: list[tuple[str, str, list[str]]] = []
    if missing_credentials or scope_state["blocked_tool_ids"] or scope_state["degraded_tool_ids"]:
        candidate_specs.append(
            (
                "rebind",
                "Repair tool bindings and missing credentials before the next governed run.",
                remediation_actions
                or [
                    "Bind the missing credentials or repair the broken tool endpoint.",
                    "Re-run the affected stage after the binding recovers.",
                ],
            )
        )
    if quota_pressure:
        candidate_specs.append(
            (
                "strategy_switch",
                "Switch the tool strategy to reduce external-tool pressure or quota usage.",
                remediation_actions
                or [
                    "Prefer local or hybrid tools for the next iteration.",
                    "Raise external_tool_quota only with governance approval.",
                ],
            )
        )
    if missing_capabilities or (scope_state["blocked_tool_ids"] and not missing_credentials):
        candidate_specs.append(
            (
                "replace",
                "Replace the currently selected tool set with a candidate that satisfies the missing capabilities.",
                remediation_actions
                or [
                    "Replace the blocked tool with a capability-compatible alternative.",
                    "Persist the replacement choice back into the company tool catalog.",
                ],
            )
        )
    if multi_skill_impact or repeated_blocking:
        candidate_specs.append(
            (
                "reorg",
                "Create an org-level remediation path because tooling issues are affecting multiple runs or skills.",
                [
                    "Create a tooling remediation workstream or owner role.",
                    "Escalate repeated tooling failures into the next reorg/governance cycle.",
                ],
            )
        )

    candidates: list[dict[str, Any]] = []
    for candidate_type, summary, actions in candidate_specs:
        record_id = f"tooling-remediation-{scope_type}-{_slugify(scope_key)}-{candidate_type}"
        candidate = upsert_authoritative_record(
            ctx,
            record_type="tooling_remediation_record",
            record_id=record_id,
            owner_role=ctx.owner_role,
            actor=actor,
            state="active",
            provenance={
                "scope_type": scope_type,
                "scope_id": scope_key,
                "source_run_ids": list(scope_state["source_run_ids"]),
                "source_incident_ids": list(scope_state["source_incident_ids"]),
                "filters": _performance_filters_payload(filters),
                "policy_org_version_id": policy_org_version_id,
            },
            data={
                "candidate_id": record_id,
                "candidate_type": candidate_type,
                "scope_type": scope_type,
                "scope_id": scope_key,
                "summary": summary,
                "status": "recommended",
                "recommended_actions": _stable_unique_ids(actions),
                "source_run_ids": list(scope_state["source_run_ids"]),
                "source_incident_ids": list(scope_state["source_incident_ids"]),
                "source_backlog_record_ids": list(scope_state["source_backlog_record_ids"]),
                "blocked_run_ids": list(scope_state["blocked_run_ids"]),
                "degraded_run_ids": list(scope_state["degraded_run_ids"]),
                "blocked_tool_ids": list(scope_state["blocked_tool_ids"]),
                "degraded_tool_ids": list(scope_state["degraded_tool_ids"]),
                "blocking_reasons": list(scope_state["blocking_reasons"]),
                "external_tool_usage": scope_state["external_tool_usage"],
                "confidence": _safe_float(scope_state["ledger_evidence"].get("confidence")),
                "impacted_skill_ids": list(scope_state["impacted_skill_ids"]),
                "quota_decisions": list(scope_state["quota_decisions"]),
                "policy_org_version_id": policy_org_version_id,
                "skill_policy_snapshots": skill_policy_snapshots,
            },
        )
        candidates.append(candidate)
    return candidates


def list_org_history(ctx: KernelContext, *, seed: bool = True, persist: bool = True) -> list[dict[str, Any]]:
    payload = _org_history_payload(ctx)
    history = payload.get("history", [])
    if not isinstance(history, list):
        history = []
    if not history and seed:
        history = [_active_org_history_entry(ctx)]
        if persist:
            payload["history"] = history
            _write_json(ctx.org_history_file, payload)
    return sorted(
        history,
        key=lambda row: (
            str(row.get("effective_at_utc", "")),
            str(row.get("org_version_id", "")),
        ),
    )


def propose_reorg(
    ctx: KernelContext,
    *,
    actor: str,
    change_type: str,
    rationale: str,
    expected_kpi_impact: dict[str, Any],
    rollback_plan: dict[str, Any],
    changes: dict[str, Any],
    evidence_scope_type: str,
    evidence_scope_id: str | None = None,
    since_utc: str | None = None,
    until_utc: str | None = None,
    cycle_id: str | None = None,
    workflow_type: str | None = None,
    role_id: str | None = None,
    skill_id: str | None = None,
    agent_id: str | None = None,
    org_version_id: str | None = None,
) -> dict[str, Any]:
    from .tool_catalog import default_tool_bindings, default_tool_readiness

    if not isinstance(expected_kpi_impact, dict) or not expected_kpi_impact:
        raise ValueError("Reorg proposal requires non-empty expected_kpi_impact.")
    if not isinstance(rollback_plan, dict) or not rollback_plan:
        raise ValueError("Reorg proposal requires a non-empty rollback_plan.")
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Reorg proposal requires non-empty changes.")

    company_root = _company_root_from_ctx(ctx)
    current_org_version_id = _active_org_version_id(company_root)
    current_blueprint, current_skill_catalog = _load_org_version_snapshot(company_root, current_org_version_id)
    current_org_shape = _current_org_shape(ctx)

    blueprint_overrides = changes.get("blueprint_overrides", {}) if isinstance(changes.get("blueprint_overrides"), dict) else {}
    tooling_override_intent = {
        "tool_bindings": isinstance(blueprint_overrides.get("tool_bindings"), list),
        "tool_readiness": isinstance(blueprint_overrides.get("tool_readiness"), list),
    }
    proposed_blueprint = dict(current_blueprint)
    proposed_blueprint.update(blueprint_overrides)
    if isinstance(blueprint_overrides.get("tool_catalog"), dict):
        proposed_tool_catalog = proposed_blueprint.get("tool_catalog", {})
        proposed_tool_rows = proposed_tool_catalog.get("tools", []) if isinstance(proposed_tool_catalog, dict) else []
        if isinstance(proposed_tool_rows, list):
            if not tooling_override_intent["tool_bindings"]:
                proposed_blueprint["tool_bindings"] = default_tool_bindings(proposed_tool_rows)
            if not tooling_override_intent["tool_readiness"]:
                proposed_blueprint["tool_readiness"] = default_tool_readiness(proposed_tool_rows)
    proposed_blueprint["org_graph"] = changes.get("org_graph", current_org_shape.get("data", {}).get("org_graph", current_blueprint.get("org_graph", {})))
    proposed_blueprint["role_charters"] = changes.get("role_charters", current_org_shape.get("data", {}).get("role_charters", current_blueprint.get("role_charters", [])))
    proposed_blueprint["decision_rights"] = changes.get("decision_rights", current_org_shape.get("data", {}).get("decision_rights", current_blueprint.get("decision_rights", {})))
    if "selected_family" in changes:
        proposed_blueprint["selected_family"] = changes["selected_family"]
    proposed_blueprint["company_id"] = ctx.company_id

    proposed_skill_catalog = changes.get("skill_catalog", current_skill_catalog)
    if not isinstance(proposed_skill_catalog, dict):
        proposed_skill_catalog = current_skill_catalog
    proposed_blueprint = _rebuild_reorg_blueprint(
        proposed_blueprint,
        skill_catalog=proposed_skill_catalog,
    )
    _validate_blueprint_integrity(_repo_root_for_validation(), proposed_blueprint)

    filters = PerformanceFilters(
        since_utc=since_utc,
        until_utc=until_utc,
        cycle_id=cycle_id,
        workflow_type=workflow_type,
        role_id=role_id,
        skill_id=skill_id,
        agent_id=agent_id,
        org_version_id=org_version_id or current_org_version_id,
    )
    ledger_evidence = _select_scorecard_evidence(
        ctx,
        scope_type=evidence_scope_type,
        scope_id=evidence_scope_id,
        filters=filters,
    )
    tooling_recommendations = build_tooling_remediation_candidates(
        ctx,
        actor=actor,
        scope_type=evidence_scope_type,
        scope_id=evidence_scope_id,
        filters=filters,
    )
    ledger_evidence = {
        **ledger_evidence,
        "tooling_recommendation_ids": _stable_unique_ids(
            [
                str(record.get("record_id", "")).strip()
                for record in tooling_recommendations
                if isinstance(record, dict) and str(record.get("record_id", "")).strip()
            ]
        ),
        "tooling_recommendations": [
            dict(record.get("data", {}))
            for record in tooling_recommendations
            if isinstance(record, dict) and isinstance(record.get("data"), dict)
        ],
    }
    confidence = round(_safe_float(ledger_evidence.get("confidence")), 4)
    recommendation_state = "recommendation_only" if confidence < 0.6 else "governed_change"

    proposal_id = f"reorg-{change_type}-{uuid4().hex[:8]}"
    proposed_org_version_id = _next_org_version_id(company_root)
    proposal = {
        "proposal_id": proposal_id,
        "company_id": ctx.company_id,
        "current_org_version_id": current_org_version_id,
        "proposed_org_version_id": proposed_org_version_id,
        "change_type": change_type,
        "rationale": rationale,
        "expected_kpi_impact": expected_kpi_impact,
        "rollback_plan": {
            **rollback_plan,
            "restore_from_org_version_id": current_org_version_id,
        },
        "approval_state": "pending_approval",
        "status": "pending_approval",
        "actor": actor,
        "owner_role": ctx.owner_role,
        "confidence": confidence,
        "recommendation_state": recommendation_state,
        "created_at_utc": _utc_now_iso(),
        "ledger_evidence": ledger_evidence,
        "tooling_recommendations": list(ledger_evidence.get("tooling_recommendations", [])),
        "current_org_shape": dict(current_org_shape.get("data", {})),
        "proposed_org_shape": {
            "selected_family": proposed_blueprint.get("selected_family", current_org_shape.get("data", {}).get("selected_family")),
            "org_graph": proposed_blueprint.get("org_graph", {}),
            "role_charters": proposed_blueprint.get("role_charters", []),
            "decision_rights": proposed_blueprint.get("decision_rights", {}),
        },
        "proposed_blueprint": proposed_blueprint,
        "proposed_skill_catalog": proposed_skill_catalog,
        "tooling_override_intent": tooling_override_intent,
    }
    _validate_reorg_payload(proposal)
    payload = _reorg_proposals(ctx)
    payload["proposals"][proposal_id] = proposal
    _write_json(ctx.reorg_proposals_file, payload)
    create_approval_request(
        ctx,
        subject_type="reorg_proposal",
        subject_id=proposal_id,
        owner_role=ctx.owner_role,
        actor=actor,
        rationale=rationale,
        required_artifact_ids=list(ledger_evidence.get("source_artifact_ids", [])),
        review_kind="reorg_review",
    )
    _append_event(
        ctx,
        event_type="reorg_proposal_created",
        actor=actor,
        payload=proposal,
        record_type="org_shape_record",
        record_id="org-shape-current",
    )
    return proposal


def review_reorg_proposal(
    ctx: KernelContext,
    *,
    proposal_id: str,
    reviewer: str,
    rationale: str,
    approve: bool,
    reviewed_artifact_ids: list[str] | None = None,
) -> dict[str, Any]:
    payload = _reorg_proposals(ctx)
    proposal = payload["proposals"].get(proposal_id)
    if not isinstance(proposal, dict):
        raise ValueError(f"Unknown reorg proposal: {proposal_id}")
    if str(proposal.get("approval_state", "")).strip() != "pending_approval":
        raise ValueError(f"Reorg proposal '{proposal_id}' is not pending approval.")
    required_artifact_ids = list(proposal.get("ledger_evidence", {}).get("source_artifact_ids", []))
    reviewed_artifact_ids = _stable_unique_ids(
        [str(item).strip() for item in (reviewed_artifact_ids or []) if str(item).strip()]
    )
    if approve and set(reviewed_artifact_ids) != set(required_artifact_ids):
        raise ValueError(
            f"Reorg review must approve the exact required artifact IDs: {required_artifact_ids}"
        )
    if not approve:
        reviewed_artifact_ids = []
    approval = upsert_authoritative_record(
        ctx,
        record_type="approval_record",
        record_id=_approval_record_id("reorg_proposal", proposal_id, "reorg_review"),
        owner_role=ctx.owner_role,
        actor=reviewer,
        state="active",
        provenance={
            "subject_type": "reorg_proposal",
            "subject_id": proposal_id,
            "resolution": "approved" if approve else "rejected",
        },
        data={
            "subject_type": "reorg_proposal",
            "subject_id": proposal_id,
            "review_kind": "reorg_review",
            "rationale": rationale,
            "required_artifact_ids": required_artifact_ids,
            "status": "approved" if approve else "rejected",
            "reviewer_identity": reviewer,
            "reviewed_artifact_ids": reviewed_artifact_ids,
        },
        bypass_conflict_check=True,
    )
    proposal["approval_state"] = "approved" if approve else "rejected"
    proposal["status"] = "approved" if approve else "rejected"
    proposal["reviewed_at_utc"] = _utc_now_iso()
    proposal["reviewer_identity"] = reviewer
    proposal["approval_record_id"] = approval["record_id"]
    _validate_reorg_payload(proposal)
    _write_json(ctx.reorg_proposals_file, payload)
    _append_event(
        ctx,
        event_type="reorg_proposal_reviewed",
        actor=reviewer,
        payload=proposal,
        record_type="org_shape_record",
        record_id="org-shape-current",
    )
    return proposal


def apply_reorg(
    ctx: KernelContext,
    *,
    proposal_id: str,
    actor: str,
) -> dict[str, Any]:
    from .migration_adapter import _tool_runtime_payload

    payload = _reorg_proposals(ctx)
    proposal = payload["proposals"].get(proposal_id)
    if not isinstance(proposal, dict):
        raise ValueError(f"Unknown reorg proposal: {proposal_id}")
    if str(proposal.get("approval_state", "")).strip() != "approved":
        raise ValueError(f"Reorg proposal '{proposal_id}' is not approved.")
    if str(proposal.get("recommendation_state", "")).strip() == "recommendation_only":
        raise ValueError(f"Low-confidence reorg proposal '{proposal_id}' cannot be applied.")

    company_root = _company_root_from_ctx(ctx)
    current_org_version_id = _active_org_version_id(company_root)
    if current_org_version_id != str(proposal.get("current_org_version_id", "")).strip():
        raise ValueError("Active org version changed since the reorg proposal was created.")

    proposed_org_version_id = str(proposal.get("proposed_org_version_id", "")).strip()
    proposed_blueprint = proposal.get("proposed_blueprint", {})
    proposed_skill_catalog = proposal.get("proposed_skill_catalog", {"skills": []})
    if not isinstance(proposed_blueprint, dict) or not proposed_org_version_id:
        raise ValueError("Reorg proposal is missing the proposed org-version snapshot.")
    if not isinstance(proposed_skill_catalog, dict):
        proposed_skill_catalog = {"skills": []}

    _ensure_org_history_seed(ctx)
    current_tooling_snapshot = _tool_runtime_payload(company_root)
    _ensure_org_version_tooling_snapshot(
        company_root,
        org_version_id=current_org_version_id,
        tooling_snapshot=current_tooling_snapshot,
    )
    proposed_blueprint = _rebuild_reorg_blueprint(
        proposed_blueprint,
        skill_catalog=proposed_skill_catalog,
    )
    proposed_tooling_snapshot = _resolved_reorg_tooling_snapshot(
        company_root=company_root,
        blueprint=proposed_blueprint,
        base_tooling=current_tooling_snapshot,
        tooling_override_intent=proposal.get("tooling_override_intent"),
    )
    _validate_reorg_snapshot(
        company_root=company_root,
        company_id=ctx.company_id,
        blueprint=proposed_blueprint,
        skill_catalog=proposed_skill_catalog,
    )
    _persist_org_version_snapshot(
        company_root,
        org_version_id=proposed_org_version_id,
        blueprint=proposed_blueprint,
        skill_catalog=proposed_skill_catalog,
        tooling_snapshot=proposed_tooling_snapshot,
    )
    _write_json(company_root / "blueprint.json", proposed_blueprint)
    _write_generated_definitions(company_root, proposed_blueprint)
    _write_active_runtime_tooling_snapshot(
        company_root,
        tooling_snapshot=proposed_tooling_snapshot,
    )
    _write_json(
        company_root / "active-org-version.json",
        {
            "org_version_id": proposed_org_version_id,
            "company_id": ctx.company_id,
            "selected_family": proposed_blueprint.get("selected_family", _selected_family(ctx)),
            "status": "active",
            "effective_at_utc": _utc_now_iso(),
            "blueprint_snapshot": f"org-versions/{proposed_org_version_id}/blueprint.json",
            "proposal_id": proposal_id,
        },
    )
    lifecycle = _read_json(company_root / "lifecycle.json", {})
    if not isinstance(lifecycle, dict):
        lifecycle = {}
    lifecycle["last_transition"] = "apply_reorg"
    lifecycle["last_transition_at_utc"] = _utc_now_iso()
    lifecycle["active_org_version_id"] = proposed_org_version_id
    _write_json(company_root / "lifecycle.json", lifecycle)

    _update_org_history_status(ctx, org_version_id=current_org_version_id, status="superseded")
    history_payload = _org_history_payload(ctx)
    history_payload.setdefault("history", []).append(
        {
            "org_version_id": proposed_org_version_id,
            "parent_org_version_id": current_org_version_id,
            "change_type": proposal.get("change_type"),
            "status": "active",
            "effective_at_utc": _utc_now_iso(),
            "proposal_id": proposal_id,
            "confidence": proposal.get("confidence"),
            "source_run_ids": proposal.get("ledger_evidence", {}).get("source_run_ids", []),
            "source_artifact_ids": proposal.get("ledger_evidence", {}).get("source_artifact_ids", []),
        }
    )
    _write_json(ctx.org_history_file, history_payload)

    new_ctx = replace(ctx, org_version_id=proposed_org_version_id, blueprint=proposed_blueprint)
    _sync_policy_record_to_blueprint(
        new_ctx,
        blueprint=proposed_blueprint,
        actor=actor,
        provenance={
            "proposal_id": proposal_id,
            "approval_record_id": proposal.get("approval_record_id"),
            "applied_by": actor,
            "org_version_id": proposed_org_version_id,
            "governed_write": True,
            "source": "reorg_apply",
        },
    )
    upsert_authoritative_record(
        new_ctx,
        record_type="org_shape_record",
        record_id="org-shape-current",
        owner_role=ctx.owner_role,
        actor=actor,
        state="active",
        provenance={
            "proposal_id": proposal_id,
            "approval_record_id": proposal.get("approval_record_id"),
            "applied_by": actor,
            "org_version_id": proposed_org_version_id,
        },
        data=dict(proposal.get("proposed_org_shape", {})),
        bypass_conflict_check=True,
        governed_write=True,
    )

    proposal["approval_state"] = "applied"
    proposal["status"] = "applied"
    proposal["applied_at_utc"] = _utc_now_iso()
    proposal["applied_by"] = actor
    proposal["proposed_blueprint"] = proposed_blueprint
    _validate_reorg_payload(proposal)
    _write_json(ctx.reorg_proposals_file, payload)
    _append_event(
        new_ctx,
        event_type="reorg_applied",
        actor=actor,
        payload=proposal,
        record_type="org_shape_record",
        record_id="org-shape-current",
    )
    return proposal


def rollback_reorg(
    ctx: KernelContext,
    *,
    proposal_id: str,
    actor: str,
    rationale: str,
) -> dict[str, Any]:
    from .migration_adapter import _tool_runtime_payload

    payload = _reorg_proposals(ctx)
    proposal = payload["proposals"].get(proposal_id)
    if not isinstance(proposal, dict):
        raise ValueError(f"Unknown reorg proposal: {proposal_id}")
    if str(proposal.get("status", "")).strip() != "applied":
        raise ValueError(f"Reorg proposal '{proposal_id}' is not applied.")

    company_root = _company_root_from_ctx(ctx)
    active_org_version_id = _active_org_version_id(company_root)
    proposed_org_version_id = str(proposal.get("proposed_org_version_id", "")).strip()
    if active_org_version_id != proposed_org_version_id:
        raise ValueError("Only the currently active reorg version can be rolled back.")

    restore_org_version_id = str(proposal.get("current_org_version_id", "")).strip()
    restore_blueprint, restore_skill_catalog = _load_org_version_snapshot(company_root, restore_org_version_id)
    rollback_org_version_id = _next_org_version_id(company_root)
    restore_blueprint = _rebuild_reorg_blueprint(
        restore_blueprint,
        skill_catalog=restore_skill_catalog,
    )
    restore_snapshot_has_versioned_tooling = (
        (company_root / "org-versions" / restore_org_version_id / "tool-bindings.json").exists()
        and (company_root / "org-versions" / restore_org_version_id / "tool-readiness.json").exists()
    )
    restore_base_tooling = (
        _tool_runtime_payload(company_root, restore_org_version_id)
        if restore_snapshot_has_versioned_tooling
        else _tool_runtime_payload(company_root)
    )
    restore_tooling_snapshot = _resolved_reorg_tooling_snapshot(
        company_root=company_root,
        blueprint=restore_blueprint,
        base_tooling=restore_base_tooling,
    )
    _persist_org_version_snapshot(
        company_root,
        org_version_id=rollback_org_version_id,
        blueprint=restore_blueprint,
        skill_catalog=restore_skill_catalog,
        tooling_snapshot=restore_tooling_snapshot,
    )
    _write_json(company_root / "blueprint.json", restore_blueprint)
    _write_generated_definitions(company_root, restore_blueprint)
    _write_active_runtime_tooling_snapshot(
        company_root,
        tooling_snapshot=restore_tooling_snapshot,
    )
    _write_json(
        company_root / "active-org-version.json",
        {
            "org_version_id": rollback_org_version_id,
            "company_id": ctx.company_id,
            "selected_family": restore_blueprint.get("selected_family", _selected_family(ctx)),
            "status": "active",
            "effective_at_utc": _utc_now_iso(),
            "blueprint_snapshot": f"org-versions/{rollback_org_version_id}/blueprint.json",
            "rollback_of_proposal_id": proposal_id,
        },
    )
    lifecycle = _read_json(company_root / "lifecycle.json", {})
    if not isinstance(lifecycle, dict):
        lifecycle = {}
    lifecycle["last_transition"] = "rollback_reorg"
    lifecycle["last_transition_at_utc"] = _utc_now_iso()
    lifecycle["active_org_version_id"] = rollback_org_version_id
    _write_json(company_root / "lifecycle.json", lifecycle)

    _ensure_org_history_seed(ctx)
    _update_org_history_status(
        ctx,
        org_version_id=proposed_org_version_id,
        status="rolled_back",
        extra={"rolled_back_at_utc": _utc_now_iso(), "rolled_back_by": actor},
    )
    history_payload = _org_history_payload(ctx)
    history_payload.setdefault("history", []).append(
        {
            "org_version_id": rollback_org_version_id,
            "parent_org_version_id": proposed_org_version_id,
            "change_type": "rollback",
            "status": "active",
            "effective_at_utc": _utc_now_iso(),
            "proposal_id": proposal_id,
            "rollback_of_org_version_id": proposed_org_version_id,
            "restored_from_org_version_id": restore_org_version_id,
            "rationale": rationale,
            "confidence": proposal.get("confidence"),
        }
    )
    _write_json(ctx.org_history_file, history_payload)

    restored_org_shape = {
        "selected_family": restore_blueprint.get("selected_family", proposal.get("proposed_org_shape", {}).get("selected_family")),
        "org_graph": restore_blueprint.get("org_graph", {}),
        "role_charters": restore_blueprint.get("role_charters", []),
        "decision_rights": restore_blueprint.get("decision_rights", {}),
    }
    new_ctx = replace(ctx, org_version_id=rollback_org_version_id, blueprint=restore_blueprint)
    _sync_policy_record_to_blueprint(
        new_ctx,
        blueprint=restore_blueprint,
        actor=actor,
        provenance={
            "rollback_of_proposal_id": proposal_id,
            "restored_from_org_version_id": restore_org_version_id,
            "rolled_back_by": actor,
            "org_version_id": rollback_org_version_id,
            "governed_write": True,
            "source": "reorg_rollback",
            "rationale": rationale,
        },
    )
    upsert_authoritative_record(
        new_ctx,
        record_type="org_shape_record",
        record_id="org-shape-current",
        owner_role=ctx.owner_role,
        actor=actor,
        state="active",
        provenance={
            "rollback_of_proposal_id": proposal_id,
            "restored_from_org_version_id": restore_org_version_id,
            "rolled_back_by": actor,
            "rationale": rationale,
        },
        data=restored_org_shape,
        bypass_conflict_check=True,
        governed_write=True,
    )

    proposal["status"] = "rolled_back"
    proposal["approval_state"] = "rolled_back"
    proposal["rolled_back_at_utc"] = _utc_now_iso()
    proposal["rolled_back_by"] = actor
    proposal["rollback_org_version_id"] = rollback_org_version_id
    _validate_reorg_payload(proposal)
    _write_json(ctx.reorg_proposals_file, payload)
    _append_event(
        new_ctx,
        event_type="reorg_rolled_back",
        actor=actor,
        payload=proposal,
        record_type="org_shape_record",
        record_id="org-shape-current",
    )
    return proposal


def update_budget_usage(
    ctx: KernelContext,
    usage: dict[str, float],
    *,
    actor: str,
    workflow_id: str | None = None,
    agent_id: str | None = None,
) -> list[dict[str, Any]]:
    payload = _budget_payload(ctx)
    updated_records: list[dict[str, Any]] = []
    usage_records: list[dict[str, Any]] = []
    updated_at_utc = _utc_now_iso()
    for target in _budget_scope_targets(ctx, workflow_id=workflow_id, agent_id=agent_id, actor=actor):
        for resource_type, delta in usage.items():
            if float(delta) == 0.0:
                continue
            record = _ensure_budget_record(
                ctx,
                payload=payload,
                scope=target["scope"],
                scope_id=target["scope_id"],
                resource_type=resource_type,
                owner_role=target["owner_role"],
            )
            record["current_usage"] = round(float(record.get("current_usage", 0.0)) + float(delta), 4)
            record["state"], record["policy_tier"] = _budget_state(record["current_usage"], float(record.get("limit", 0.0)))
            record["updated_at_utc"] = updated_at_utc
            updated_snapshot = dict(record)
            updated_records.append(updated_snapshot)
            usage_record = {
                "budget_usage_id": f"budget-usage-{uuid4().hex[:12]}",
                "company_id": ctx.company_id,
                "org_version_id": ctx.org_version_id,
                "recorded_at_utc": updated_at_utc,
                "actor": actor,
                "run_id": workflow_id,
                "agent_id": agent_id,
                "budget_id": str(updated_snapshot.get("budget_id", "")).strip(),
                "scope": str(updated_snapshot.get("scope", "")).strip(),
                "scope_id": str(updated_snapshot.get("scope_id", "")).strip(),
                "resource_type": resource_type,
                "delta": round(float(delta), 4),
                "current_usage": round(_safe_float(updated_snapshot.get("current_usage")), 4),
                "limit": round(_safe_float(updated_snapshot.get("limit")), 4),
                "state": str(updated_snapshot.get("state", "")).strip(),
                "policy_tier": str(updated_snapshot.get("policy_tier", "")).strip(),
            }
            usage_records.append(usage_record)
            _append_jsonl(_budget_consumption_path(ctx), usage_record)
    _write_json(ctx.budgets_file, payload)
    _append_event(
        ctx,
        event_type="budget_updated",
        actor=actor,
        payload={"usage": usage, "budgets": updated_records, "budget_usage_records": usage_records},
    )
    return updated_records


def enforce_budget_preflight(
    ctx: KernelContext,
    usage: dict[str, float],
    *,
    actor: str,
    action: str,
    workflow_id: str | None = None,
    agent_id: str | None = None,
) -> dict[str, Any]:
    payload = _budget_payload(ctx)
    evaluations: list[dict[str, Any]] = []
    for target in _budget_scope_targets(ctx, workflow_id=workflow_id, agent_id=agent_id, actor=actor):
        for resource_type, delta in usage.items():
            if float(delta) == 0.0:
                continue
            record = _ensure_budget_record(
                ctx,
                payload=payload,
                scope=target["scope"],
                scope_id=target["scope_id"],
                resource_type=resource_type,
                owner_role=target["owner_role"],
            )
            projected_usage = round(float(record.get("current_usage", 0.0)) + float(delta), 4)
            projected_state, projected_tier = _budget_state(projected_usage, float(record.get("limit", 0.0)))
            evaluations.append(
                {
                    "scope": target["scope"],
                    "scope_id": target["scope_id"],
                    "resource_type": resource_type,
                    "current_usage": float(record.get("current_usage", 0.0)),
                    "projected_usage": projected_usage,
                    "limit": float(record.get("limit", 0.0)),
                    "projected_state": projected_state,
                    "projected_tier": projected_tier,
                }
            )
    blocking = [row for row in evaluations if row["projected_state"] in BUDGET_BLOCKING_STATES]
    degraded = [row for row in evaluations if row["projected_state"] == "degraded"]
    token_request = int(float(usage.get("tokens", 0.0))) if "tokens" in usage else None
    recommended_max_tokens = token_request
    if token_request is not None and degraded:
        recommended_max_tokens = token_request if token_request <= 64 else max(64, token_request // 2)
    decision = "allow"
    if degraded:
        decision = "degrade"
    if blocking:
        decision = "block"
    payload_for_event = {
        "action": action,
        "decision": decision,
        "usage": usage,
        "evaluations": evaluations,
    }
    if recommended_max_tokens is not None:
        payload_for_event["recommended_max_tokens"] = recommended_max_tokens
    _append_event(ctx, event_type="budget_preflight", actor=actor, payload=payload_for_event)
    if blocking:
        details = ", ".join(
            f"{row['scope']}:{row['scope_id']}:{row['resource_type']}->{row['projected_state']}"
            for row in blocking
        )
        raise ValueError(f"Budget gate blocked action '{action}': {details}")
    return {
        "decision": decision,
        "evaluations": evaluations,
        "recommended_max_tokens": recommended_max_tokens,
    }


def register_artifact(
    ctx: KernelContext,
    *,
    artifact_type: str,
    storage_path: Path,
    lineage: dict[str, Any] | list[dict[str, Any]],
    actor: str,
    review_records: list[dict[str, Any]] | None = None,
    state: str = "registered",
) -> dict[str, Any]:
    normalized_lineage = _normalize_artifact_lineage(lineage)
    workflow_id = ""
    for entry in normalized_lineage:
        workflow_id = str(entry.get("run_id", "")).strip()
        if workflow_id:
            break
    enforce_budget_preflight(
        ctx,
        {"artifact_volume": 1.0},
        actor=actor,
        action=f"register_artifact:{artifact_type}",
        workflow_id=workflow_id or None,
        agent_id=actor,
    )
    fingerprint = sha256(storage_path.read_bytes()).hexdigest()
    artifact_id = f"artifact-{artifact_type}-{uuid4().hex[:12]}"
    lifecycle_event = {
        "event_id": f"artifact-event-{uuid4().hex[:10]}",
        "event_type": "registered",
        "actor": actor,
        "timestamp_utc": _utc_now_iso(),
        "state": state,
    }
    artifact = {
        "artifact_id": artifact_id,
        "artifact_type": artifact_type,
        "company_id": ctx.company_id,
        "org_version_id": ctx.org_version_id,
        "content_fingerprint": fingerprint,
        "storage_path": storage_path.as_posix(),
        "lineage": normalized_lineage,
        "review_records": list(review_records or []),
        "feedback_records": [],
        "correction_queue": [],
        "lifecycle_state": state,
        "lifecycle_events": [lifecycle_event],
        "state": state,
        "registered_at_utc": _utc_now_iso(),
    }
    _persist_artifact(ctx, artifact=artifact, actor=actor, state=state, provenance_extra={"event_type": "registered"})
    update_budget_usage(
        ctx,
        {"artifact_volume": 1.0},
        actor=actor,
        workflow_id=workflow_id or None,
        agent_id=actor,
    )
    return artifact


def _artifact_registry_payload(ctx: KernelContext) -> dict[str, Any]:
    registry = _read_json(ctx.artifact_registry_file, {"artifacts": {}})
    if not isinstance(registry, dict):
        registry = {"artifacts": {}}
    artifacts = registry.get("artifacts")
    if not isinstance(artifacts, dict):
        registry["artifacts"] = {}
    return registry


def _persist_artifact(
    ctx: KernelContext,
    *,
    artifact: dict[str, Any],
    actor: str,
    state: str | None = None,
    provenance_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    registry = _artifact_registry_payload(ctx)
    registry["artifacts"][artifact["artifact_id"]] = artifact
    _write_json(ctx.artifact_registry_file, registry)
    upsert_authoritative_record(
        ctx,
        record_type="artifact_record",
        record_id=str(artifact["artifact_id"]),
        owner_role=ctx.owner_role,
        actor=actor,
        state=state or str(artifact.get("lifecycle_state", artifact.get("state", "registered"))),
        provenance={
            "source": "artifact_registry",
            "storage_path": str(artifact.get("storage_path", "")),
            **(provenance_extra or {}),
        },
        data=artifact,
        bypass_conflict_check=True,
    )
    return artifact


def list_registered_artifacts(ctx: KernelContext) -> list[dict[str, Any]]:
    registry = _artifact_registry_payload(ctx)
    artifacts = registry.get("artifacts", {})
    if not isinstance(artifacts, dict):
        return []
    return sorted(artifacts.values(), key=lambda row: str(row.get("artifact_id", "")))


def record_artifact_feedback(
    ctx: KernelContext,
    *,
    artifact_id: str,
    actor: str,
    summary: str,
    correction_artifact_id: str | None = None,
    related_artifact_ids: list[str] | None = None,
) -> dict[str, Any]:
    registry = _artifact_registry_payload(ctx)
    artifacts = registry["artifacts"]
    artifact = artifacts.get(artifact_id)
    if not isinstance(artifact, dict):
        raise ValueError(f"Unknown artifact_id: {artifact_id}")
    run_id = _artifact_run_id(artifact)
    normalized_related_ids = _stable_unique_ids(
        [str(item).strip() for item in (related_artifact_ids or []) if str(item).strip()]
        + ([str(correction_artifact_id).strip()] if str(correction_artifact_id or "").strip() else [])
    )
    for related_id in normalized_related_ids:
        related_artifact = artifacts.get(related_id)
        if not isinstance(related_artifact, dict):
            raise ValueError(f"Unknown artifact_id: {related_id}")
        related_run_id = _artifact_run_id(related_artifact)
        if run_id and related_run_id and related_run_id != run_id:
            raise ValueError(f"Artifact '{related_id}' does not belong to run '{run_id}'")

    feedback_record = {
        "feedback_id": f"feedback-{uuid4().hex[:10]}",
        "artifact_id": artifact_id,
        "artifact_version": str(artifact.get("content_fingerprint", "")),
        "actor": actor,
        "summary": summary,
        "related_artifact_ids": normalized_related_ids,
        "correction_artifact_id": correction_artifact_id,
        "created_at_utc": _utc_now_iso(),
    }
    queue_item = {
        "queue_id": f"correction-{uuid4().hex[:10]}",
        "artifact_id": artifact_id,
        "artifact_version": str(artifact.get("content_fingerprint", "")),
        "feedback_id": feedback_record["feedback_id"],
        "status": "resolved" if correction_artifact_id else "open",
        "correction_artifact_id": correction_artifact_id,
        "created_at_utc": feedback_record["created_at_utc"],
    }

    feedback_records = artifact.get("feedback_records", [])
    if not isinstance(feedback_records, list):
        feedback_records = []
    artifact["feedback_records"] = feedback_records + [feedback_record]
    correction_queue = artifact.get("correction_queue", [])
    if not isinstance(correction_queue, list):
        correction_queue = []
    artifact["correction_queue"] = correction_queue + [queue_item]
    artifact["lifecycle_state"] = "reviewed"
    artifact["state"] = "reviewed"
    lifecycle_events = artifact.get("lifecycle_events", [])
    if not isinstance(lifecycle_events, list):
        lifecycle_events = []
    lifecycle_events = lifecycle_events + [
        {
            "event_id": f"artifact-event-{uuid4().hex[:10]}",
            "event_type": "feedback_recorded",
            "actor": actor,
            "timestamp_utc": feedback_record["created_at_utc"],
            "feedback_id": feedback_record["feedback_id"],
        }
    ]
    if correction_artifact_id:
        lifecycle_events.append(
            {
                "event_id": f"artifact-event-{uuid4().hex[:10]}",
                "event_type": "correction_linked",
                "actor": actor,
                "timestamp_utc": _utc_now_iso(),
                "correction_artifact_id": correction_artifact_id,
                "queue_id": queue_item["queue_id"],
            }
        )
    artifact["lifecycle_events"] = lifecycle_events
    _persist_artifact(
        ctx,
        artifact=artifact,
        actor=actor,
        state="reviewed",
        provenance_extra={"event_type": "feedback_recorded", "feedback_id": feedback_record["feedback_id"]},
    )
    return {
        "artifact": artifact,
        "feedback_record": feedback_record,
        "correction_queue_item": queue_item,
    }


def inspect_artifact_lifecycle(ctx: KernelContext, *, artifact_id: str) -> dict[str, Any]:
    registry_index = _artifact_index(ctx)
    artifact = registry_index.get(artifact_id)
    if not isinstance(artifact, dict):
        raise ValueError(f"Unknown artifact_id: {artifact_id}")
    lifecycle = dict(artifact)
    lifecycle["lineage"] = _artifact_lineage_entries(artifact)
    lifecycle["feedback_records"] = list(artifact.get("feedback_records", [])) if isinstance(artifact.get("feedback_records"), list) else []
    lifecycle["correction_queue"] = list(artifact.get("correction_queue", [])) if isinstance(artifact.get("correction_queue"), list) else []
    lifecycle["lifecycle_events"] = list(artifact.get("lifecycle_events", [])) if isinstance(artifact.get("lifecycle_events"), list) else []
    lifecycle["descendant_artifact_ids"] = sorted(
        candidate["artifact_id"]
        for candidate in list_registered_artifacts(ctx)
        if artifact_id in _artifact_parent_ids(candidate)
    )
    return lifecycle


def _append_artifact_review_records(
    ctx: KernelContext,
    *,
    artifact_ids: list[str],
    actor: str,
    review_record: dict[str, Any],
) -> None:
    registry = _artifact_registry_payload(ctx)
    artifacts = registry["artifacts"]
    for artifact_id in _stable_unique_ids(artifact_ids):
        artifact = artifacts.get(artifact_id)
        if not isinstance(artifact, dict):
            raise ValueError(f"Unknown artifact_id: {artifact_id}")
        review_records = artifact.get("review_records", [])
        if not isinstance(review_records, list):
            review_records = []
        artifact_review_record = {
            **review_record,
            "artifact_id": artifact_id,
            "artifact_version": str(artifact.get("content_fingerprint", "")),
        }
        artifact["review_records"] = review_records + [artifact_review_record]
        artifact["lifecycle_state"] = "reviewed"
        artifact["state"] = "reviewed"
        lifecycle_events = artifact.get("lifecycle_events", [])
        if not isinstance(lifecycle_events, list):
            lifecycle_events = []
        artifact["lifecycle_events"] = lifecycle_events + [
            {
                "event_id": f"artifact-event-{uuid4().hex[:10]}",
                "event_type": "artifact_review_recorded",
                "actor": actor,
                "timestamp_utc": str(review_record.get("reviewed_at_utc", _utc_now_iso())),
                "approval_record_id": str(review_record.get("approval_record_id", "")),
                "review_kind": str(review_record.get("review_kind", "")),
                "status": str(review_record.get("status", "")),
            }
        ]
        _persist_artifact(
            ctx,
            artifact=artifact,
            actor=actor,
            state="reviewed",
            provenance_extra={
                "event_type": "artifact_review_recorded",
                "approval_record_id": str(review_record.get("approval_record_id", "")),
            },
        )


def _artifact_evidence_keys(artifact: dict[str, Any]) -> set[str]:
    keys = {str(artifact.get("artifact_type", "")).strip()}
    for lineage_entry in _artifact_lineage_entries(artifact):
        keys.add(str(lineage_entry.get("kind", "")).strip())
        keys.add(str(lineage_entry.get("evidence_key", "")).strip())
    return {key for key in keys if key}


def _evidence_contract(ctx: KernelContext) -> dict[str, Any]:
    return ctx.blueprint.get("evidence_contract", {}) if isinstance(ctx.blueprint, dict) else {}


def _skill_catalog_entry_from_blueprint(blueprint: dict[str, Any] | None, skill_id: str | None) -> dict[str, Any]:
    normalized_skill_id = str(skill_id or "").strip()
    if not normalized_skill_id or not isinstance(blueprint, dict):
        return {}
    skill_catalog = blueprint.get("skill_catalog", {})
    if not isinstance(skill_catalog, dict):
        return {}
    rows = skill_catalog.get("skills", [])
    if not isinstance(rows, list):
        return {}
    for row in rows:
        if isinstance(row, dict) and str(row.get("id", "")).strip() == normalized_skill_id:
            return row
    return {}


def _skill_catalog_entry(ctx: KernelContext, skill_id: str | None, *, blueprint: dict[str, Any] | None = None) -> dict[str, Any]:
    return _skill_catalog_entry_from_blueprint(blueprint if blueprint is not None else ctx.blueprint, skill_id)


def _optional_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _blueprint_for_org_version(
    ctx: KernelContext,
    org_version_id: str | None,
    *,
    cache: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    resolved_org_version_id = str(org_version_id or ctx.org_version_id).strip() or ctx.org_version_id
    if cache is not None and resolved_org_version_id in cache:
        return cache[resolved_org_version_id]
    blueprint: dict[str, Any] = {}
    if resolved_org_version_id == ctx.org_version_id and isinstance(ctx.blueprint, dict):
        blueprint = ctx.blueprint
    else:
        snapshot_blueprint, _snapshot_skills = _load_org_version_snapshot(ctx.root.parent, resolved_org_version_id)
        if isinstance(snapshot_blueprint, dict) and snapshot_blueprint:
            blueprint = snapshot_blueprint
        elif isinstance(ctx.blueprint, dict):
            blueprint = ctx.blueprint
    if cache is not None:
        cache[resolved_org_version_id] = blueprint
    return blueprint


def _run_stage_contract(
    ctx: KernelContext,
    *,
    data: dict[str, Any] | None = None,
    provenance: dict[str, Any] | None = None,
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_data = data if isinstance(data, dict) else {}
    normalized_provenance = provenance if isinstance(provenance, dict) else {}
    existing_data = existing.get("data", {}) if isinstance(existing, dict) and isinstance(existing.get("data"), dict) else {}
    existing_provenance = (
        existing.get("provenance", {})
        if isinstance(existing, dict) and isinstance(existing.get("provenance"), dict)
        else {}
    )
    skill_id = (
        _optional_text(normalized_data.get("skill_id"))
        or _optional_text(normalized_provenance.get("skill_id"))
        or _optional_text(existing_data.get("skill_id"))
        or _optional_text(existing_provenance.get("skill_id"))
    )
    skill_row = _skill_catalog_entry(ctx, skill_id)

    selected_family = (
        _optional_text(normalized_data.get("selected_family"))
        or _optional_text(existing_data.get("selected_family"))
        or _optional_text(skill_row.get("selected_family"))
        or _selected_family(ctx)
    )
    department = (
        _optional_text(normalized_data.get("department"))
        or _optional_text(normalized_provenance.get("department"))
        or _optional_text(existing_data.get("department"))
        or _optional_text(existing_provenance.get("department"))
        or _optional_text(skill_row.get("department"))
    )
    phase = (
        _optional_text(normalized_data.get("phase"))
        or _optional_text(existing_data.get("phase"))
        or _optional_text(normalized_provenance.get("workflow_type"))
        or _optional_text(existing_provenance.get("workflow_type"))
        or _optional_text(skill_row.get("phase"))
    )
    operating_loops = (
        _string_list(normalized_data.get("operating_loops"))
        or _string_list(existing_data.get("operating_loops"))
        or _string_list(skill_row.get("operating_loops"))
        or _string_list(ctx.blueprint.get("operating_loops", []))
    )
    loop_id = (
        _optional_text(normalized_data.get("loop_id"))
        or _optional_text(existing_data.get("loop_id"))
        or _optional_text(normalized_provenance.get("loop_id"))
        or _optional_text(existing_provenance.get("loop_id"))
        or _optional_text(skill_row.get("loop_id"))
    )
    stage_id = (
        _optional_text(normalized_data.get("stage_id"))
        or _optional_text(existing_data.get("stage_id"))
        or _optional_text(normalized_provenance.get("stage_id"))
        or _optional_text(existing_provenance.get("stage_id"))
        or _optional_text(skill_row.get("stage_id"))
    )
    cycle_id = (
        _optional_text(normalized_data.get("cycle_id"))
        or _optional_text(existing_data.get("cycle_id"))
        or _optional_text(normalized_provenance.get("cycle_id"))
        or _optional_text(existing_provenance.get("cycle_id"))
    )
    if not selected_family and not loop_id and not stage_id:
        stage_id = phase or "dispatch"
        loop_id = f"{department}:{stage_id}" if department else stage_id
        if not operating_loops:
            operating_loops = [stage_id]
    stage_required_artifacts = (
        _string_list(normalized_data.get("stage_required_artifacts"))
        or _string_list(existing_data.get("stage_required_artifacts"))
        or _string_list(skill_row.get("stage_required_artifacts"))
        or _string_list(normalized_data.get("required_evidence"))
        or _string_list(existing_data.get("required_evidence"))
        or _string_list(_evidence_contract(ctx).get("required_artifacts"))
    )
    stage_required_reviews = (
        _string_list(normalized_data.get("stage_required_reviews"))
        or _string_list(existing_data.get("stage_required_reviews"))
        or _string_list(skill_row.get("stage_required_reviews"))
        or _string_list(_evidence_contract(ctx).get("required_reviews"))
    )
    return {
        "skill_id": skill_id,
        "selected_family": selected_family,
        "operating_loops": operating_loops,
        "loop_id": loop_id,
        "stage_id": stage_id,
        "cycle_id": cycle_id,
        "stage_required_artifacts": stage_required_artifacts,
        "stage_required_reviews": stage_required_reviews,
    }


def _stage_binding_validation_errors(stage_contract: dict[str, Any]) -> list[str]:
    stage_id = str(stage_contract.get("stage_id", "")).strip()
    operating_loops = _string_list(stage_contract.get("operating_loops"))
    if stage_id and operating_loops and stage_id not in operating_loops:
        return ["invalid_stage_id"]
    return []


def _required_evidence_artifact_ids(
    *,
    required_artifacts: list[str],
    artifacts: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    required_ids: list[str] = []
    missing_artifacts: list[str] = []
    for required_artifact in required_artifacts:
        match = next(
            (artifact for artifact in reversed(artifacts) if required_artifact in _artifact_evidence_keys(artifact)),
            None,
        )
        if match is None:
            missing_artifacts.append(required_artifact)
            continue
        required_ids.append(str(match.get("artifact_id", "")))
    return _stable_unique_ids(required_ids), sorted(missing_artifacts)


def _evaluate_evidence_gate_from_artifacts(
    ctx: KernelContext,
    *,
    artifacts: list[dict[str, Any]],
    approval_records: list[dict[str, Any]],
    required_artifacts: list[str] | None = None,
    required_reviews: list[str] | None = None,
) -> dict[str, Any]:
    resolved_required_artifacts = (
        _string_list(required_artifacts) if required_artifacts is not None else _string_list(_evidence_contract(ctx).get("required_artifacts"))
    )
    resolved_required_reviews = (
        _string_list(required_reviews) if required_reviews is not None else _string_list(_evidence_contract(ctx).get("required_reviews"))
    )
    required_artifact_ids, missing_artifacts = _required_evidence_artifact_ids(
        required_artifacts=resolved_required_artifacts,
        artifacts=artifacts,
    )
    approved_reviews = {
        str(record.get("data", {}).get("review_kind", ""))
        for record in approval_records
        if record.get("data", {}).get("status") == "approved"
    }
    missing_reviews = sorted(item for item in resolved_required_reviews if item not in approved_reviews)
    if missing_artifacts:
        completion_state = "awaiting_evidence"
        review_status = "awaiting_evidence"
    elif missing_reviews:
        completion_state = "review_required"
        review_status = "pending_review"
    else:
        completion_state = "completed"
        review_status = "approved"
    return {
        "required_artifacts": resolved_required_artifacts,
        "required_artifact_ids": required_artifact_ids,
        "required_reviews": resolved_required_reviews,
        "missing_artifacts": missing_artifacts,
        "missing_reviews": missing_reviews,
        "completion_state": completion_state,
        "review_status": review_status,
    }


def _evaluate_evidence_gate(
    ctx: KernelContext,
    *,
    run_id: str | None = None,
    artifact_ids: list[str],
    approval_records: list[dict[str, Any]],
    required_artifacts: list[str] | None = None,
    required_reviews: list[str] | None = None,
) -> dict[str, Any]:
    normalized_artifact_ids = _stable_unique_ids(artifact_ids)
    if run_id is not None:
        artifacts = _validate_run_bound_artifacts(ctx, run_id=run_id, artifact_ids=normalized_artifact_ids)
    else:
        registry_index = {artifact["artifact_id"]: artifact for artifact in list_registered_artifacts(ctx)}
        artifacts = [registry_index[artifact_id] for artifact_id in normalized_artifact_ids if artifact_id in registry_index]
    return _evaluate_evidence_gate_from_artifacts(
        ctx,
        artifacts=artifacts,
        approval_records=approval_records,
        required_artifacts=required_artifacts,
        required_reviews=required_reviews,
    )


def _build_policy_check_results(
    *,
    gate: dict[str, Any],
    attached_artifact_ids: list[str],
    budget_states: dict[str, str],
    semantic_retrieval_id: str | None = None,
) -> dict[str, Any]:
    evidence_complete = not gate["missing_artifacts"]
    reviews_complete = not gate["missing_reviews"]
    requires_exact_evidence = bool(gate["required_artifacts"])
    schema_valid = bool(attached_artifact_ids) and evidence_complete and (
        not requires_exact_evidence or len(gate["required_artifact_ids"]) == len(gate["required_artifacts"])
    )
    budget_ok = not any(state in BUDGET_BLOCKING_STATES for state in budget_states.values())
    payload = {
        "schema_valid": schema_valid,
        "evidence_complete": evidence_complete,
        "reviews_complete": reviews_complete,
        "budget_ok": budget_ok,
        "budget_states": budget_states,
        "missing_artifacts": gate["missing_artifacts"],
        "missing_reviews": gate["missing_reviews"],
        "required_artifact_ids": gate["required_artifact_ids"],
        "attached_artifact_ids": _stable_unique_ids(attached_artifact_ids),
    }
    if semantic_retrieval_id is not None:
        payload["semantic_retrieval_id"] = semantic_retrieval_id
    return payload


def _run_outcome_requested_completion_state(state: str, data: dict[str, Any]) -> str:
    completion_state = str(data.get("completion_state", state)).strip() or str(state).strip()
    return completion_state or "awaiting_evidence"


def _run_outcome_previous_completion_state(existing: dict[str, Any] | None) -> str:
    if not isinstance(existing, dict):
        return "running"
    existing_data = existing.get("data", {})
    if isinstance(existing_data, dict):
        completion_state = str(existing_data.get("completion_state", "")).strip()
        if completion_state:
            return completion_state
    state = str(existing.get("state", "")).strip()
    return state or "running"


def _run_outcome_id(record_id: str, data: dict[str, Any], provenance: dict[str, Any]) -> str:
    run_id = str(data.get("run_id", "")).strip() or str(provenance.get("run_id", "")).strip()
    if run_id:
        return run_id
    if record_id.startswith("run-"):
        return record_id[4:]
    return record_id


def _approval_records_for_run(ctx: KernelContext, run_id: str) -> list[dict[str, Any]]:
    return [
        record
        for record in _materialized_view(ctx.view_path("approval_record"))["records"].values()
        if isinstance(record, dict)
        and record.get("data", {}).get("subject_type") == "run_outcome"
        and record.get("data", {}).get("subject_id") == run_id
    ]


def _resolve_run_outcome_artifacts(
    ctx: KernelContext,
    *,
    run_id: str,
    artifact_ids: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    registry_index = _artifact_index(ctx)
    recovery_source_run_id, recovery_source_artifact_ids = _recovery_source_artifact_scope(ctx, run_id=run_id)
    resolved: list[dict[str, Any]] = []
    errors: list[str] = []
    for artifact_id in _stable_unique_ids(artifact_ids):
        artifact = registry_index.get(artifact_id)
        if artifact is None:
            errors.append(f"unknown_artifact_id:{artifact_id}")
            continue
        artifact_run_id = _artifact_run_id(artifact)
        if artifact_run_id != run_id and not (
            recovery_source_run_id
            and artifact_id in recovery_source_artifact_ids
            and artifact_run_id == recovery_source_run_id
        ):
            errors.append(f"foreign_run_artifact:{artifact_id}")
            continue
        resolved.append(artifact)
    return resolved, _stable_unique_ids(errors)


def _unsupported_run_claims(data: dict[str, Any], attached_artifact_ids: list[str]) -> list[str]:
    supported_ids = set(attached_artifact_ids)
    unsupported = [str(item).strip() for item in data.get("unsupported_claims", []) if str(item).strip()]
    claims = data.get("claims", [])
    if not isinstance(claims, list):
        return _stable_unique_ids(unsupported)
    for index, claim in enumerate(claims, start=1):
        if not isinstance(claim, dict):
            unsupported.append(f"claim_{index}")
            continue
        claim_label = (
            str(claim.get("claim_id", "")).strip()
            or str(claim.get("claim", "")).strip()
            or f"claim_{index}"
        )
        support_ids = _stable_unique_ids(
            [str(item).strip() for item in claim.get("supported_by_artifact_ids", []) if str(item).strip()]
        )
        if not support_ids or any(artifact_id not in supported_ids for artifact_id in support_ids):
            unsupported.append(claim_label)
    return _stable_unique_ids(unsupported)


def _run_outcome_provenance_issues(
    *,
    provenance: dict[str, Any],
    attached_artifact_ids: list[str],
    provenance_required: bool,
) -> list[str]:
    if not provenance_required:
        return []
    issues: list[str] = []
    for field in RUN_OUTCOME_REQUIRED_PROVENANCE_FIELDS:
        value = provenance.get(field)
        if field == "artifact_ids":
            if not isinstance(value, list):
                issues.append("missing_artifact_ids")
                continue
            normalized = _stable_unique_ids([str(item).strip() for item in value if str(item).strip()])
            if normalized != attached_artifact_ids:
                issues.append("artifact_ids_mismatch")
            continue
        if not str(value or "").strip():
            issues.append(f"missing_{field}")
    return issues


def _apply_run_outcome_validator(
    ctx: KernelContext,
    existing: dict[str, Any] | None,
    *,
    record_id: str,
    owner_role: str,
    actor: str,
    state: str,
    provenance: dict[str, Any],
    data: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    normalized_data = dict(data)
    requested_attached_artifact_ids = _stable_unique_ids(
        [str(item).strip() for item in normalized_data.get("attached_artifact_ids", []) if str(item).strip()]
    )
    run_id = _run_outcome_id(record_id, normalized_data, provenance)
    stage_contract = _run_stage_contract(
        ctx,
        data=normalized_data,
        provenance=provenance,
        existing=existing,
    )
    resolved_artifacts, artifact_validation_errors = _resolve_run_outcome_artifacts(
        ctx,
        run_id=run_id,
        artifact_ids=requested_attached_artifact_ids,
    )
    resolved_attached_artifact_ids = [str(artifact.get("artifact_id", "")) for artifact in resolved_artifacts]
    approval_records = _approval_records_for_run(ctx, run_id)
    gate = _evaluate_evidence_gate_from_artifacts(
        ctx,
        artifacts=resolved_artifacts,
        approval_records=approval_records,
        required_artifacts=stage_contract["stage_required_artifacts"],
        required_reviews=stage_contract["stage_required_reviews"],
    )
    prior_policy = normalized_data.get("policy_check_results", {})
    semantic_retrieval_id = None
    if isinstance(prior_policy, dict):
        semantic_retrieval_id = str(prior_policy.get("semantic_retrieval_id", "")).strip() or None
    semantic_retrieval_id = str(provenance.get("semantic_retrieval_id", semantic_retrieval_id or "")).strip() or semantic_retrieval_id
    budget_states = collect_budget_states(
        ctx,
        workflow_id=run_id,
        agent_ids=_stable_unique_ids(
            [actor, owner_role] + [str(item).strip() for item in normalized_data.get("agent_ids", []) if str(item).strip()]
        ),
    )
    policy_check_results = _build_policy_check_results(
        gate=gate,
        attached_artifact_ids=resolved_attached_artifact_ids,
        budget_states=budget_states,
        semantic_retrieval_id=semantic_retrieval_id,
    )
    requested_completion_state = _run_outcome_requested_completion_state(state, normalized_data)
    previous_completion_state = _run_outcome_previous_completion_state(existing)
    allowed_transitions = RUN_OUTCOME_ALLOWED_TRANSITIONS.get(previous_completion_state, {requested_completion_state})
    transition_valid = requested_completion_state in allowed_transitions
    provenance_required = existing is not None or requested_completion_state in {"review_required", "completed", "blocked"}
    provenance_issues = _run_outcome_provenance_issues(
        provenance=provenance,
        attached_artifact_ids=resolved_attached_artifact_ids,
        provenance_required=provenance_required,
    )
    unsupported_claims = _unsupported_run_claims(normalized_data, resolved_attached_artifact_ids)
    policy_check_results["requested_attached_artifact_ids"] = requested_attached_artifact_ids
    policy_check_results["resolved_attached_artifact_ids"] = resolved_attached_artifact_ids
    policy_check_results["artifact_validation_errors"] = artifact_validation_errors
    policy_check_results["artifact_registry_valid"] = not artifact_validation_errors and len(resolved_attached_artifact_ids) == len(requested_attached_artifact_ids)
    policy_check_results["approval_record_ids"] = [
        str(record.get("record_id", ""))
        for record in approval_records
        if isinstance(record, dict) and str(record.get("record_id", "")).strip()
    ]
    if artifact_validation_errors:
        policy_check_results["schema_valid"] = False
    policy_check_results["transition_source_state"] = previous_completion_state
    policy_check_results["transition_target_state"] = requested_completion_state
    policy_check_results["transition_valid"] = transition_valid
    policy_check_results["selected_family"] = stage_contract["selected_family"]
    policy_check_results["loop_id"] = stage_contract["loop_id"]
    policy_check_results["stage_id"] = stage_contract["stage_id"]
    policy_check_results["cycle_id"] = stage_contract["cycle_id"]
    policy_check_results["operating_loops"] = stage_contract["operating_loops"]
    policy_check_results["stage_required_artifacts"] = stage_contract["stage_required_artifacts"]
    policy_check_results["stage_required_reviews"] = stage_contract["stage_required_reviews"]
    policy_check_results["provenance_required"] = provenance_required
    policy_check_results["provenance_valid"] = not provenance_issues
    policy_check_results["provenance_issues"] = provenance_issues
    policy_check_results["unsupported_claims"] = unsupported_claims
    policy_check_results["grounding_ok"] = not unsupported_claims
    requested_tooling_status = (
        str(normalized_data.get("tooling_status", "")).strip()
        or str(prior_policy.get("tooling_status", "")).strip()
    )
    tooling_blocking_reasons = _stable_unique_ids(
        _ordered_string_list(normalized_data.get("tooling_blocking_reasons"))
        + _ordered_string_list(prior_policy.get("tooling_blocking_reasons"))
    )
    tooling_blocked = requested_tooling_status == "blocked" or int(
        normalized_data.get("tooling_blocked_turn_count", prior_policy.get("tooling_blocked_turn_count", 0)) or 0
    ) > 0
    policy_check_results["tooling_status"] = requested_tooling_status or ("blocked" if tooling_blocked else "ready")
    policy_check_results["tooling_blocking_reasons"] = tooling_blocking_reasons
    policy_check_results["tooling_blocked"] = tooling_blocked
    validation_errors: list[str] = []
    if artifact_validation_errors:
        validation_errors.extend(artifact_validation_errors)
    validation_errors.extend(_stage_binding_validation_errors(stage_contract))
    if not transition_valid:
        validation_errors.append("invalid_transition")
    if provenance_issues:
        validation_errors.extend(provenance_issues)
    if unsupported_claims:
        validation_errors.append("unsupported_claims")
    if tooling_blocked:
        validation_errors.append("tooling_blocked")
    policy_check_results["validation_errors"] = _stable_unique_ids(validation_errors)
    rejected = str(normalized_data.get("review_status", "")).strip() == "rejected"
    effective_completion_state, effective_review_status = _completion_state_from_policy(
        gate=gate,
        policy_check_results=policy_check_results,
        rejected=rejected,
    )
    normalized_data["policy_check_results"] = policy_check_results
    normalized_data["run_id"] = run_id
    normalized_data["skill_id"] = stage_contract["skill_id"] or normalized_data.get("skill_id")
    normalized_data["selected_family"] = stage_contract["selected_family"]
    normalized_data["operating_loops"] = stage_contract["operating_loops"]
    normalized_data["loop_id"] = stage_contract["loop_id"]
    normalized_data["stage_id"] = stage_contract["stage_id"]
    normalized_data["cycle_id"] = stage_contract["cycle_id"]
    normalized_data["stage_required_artifacts"] = stage_contract["stage_required_artifacts"]
    normalized_data["stage_required_reviews"] = stage_contract["stage_required_reviews"]
    normalized_data["required_evidence"] = gate["required_artifacts"]
    normalized_data["attached_artifact_ids"] = resolved_attached_artifact_ids
    if validation_errors:
        normalized_data["completion_state"] = "blocked"
        normalized_data["review_status"] = "rejected" if rejected else "blocked"
        return "blocked", normalized_data
    normalized_data["completion_state"] = effective_completion_state
    normalized_data["review_status"] = effective_review_status
    if existing is None and str(state).strip() == "active" and effective_completion_state == "awaiting_evidence":
        return state, normalized_data
    return effective_completion_state, normalized_data


def _completion_state_from_policy(
    *,
    gate: dict[str, Any],
    policy_check_results: dict[str, Any],
    rejected: bool = False,
) -> tuple[str, str]:
    if rejected:
        return "blocked", "rejected"
    if not policy_check_results.get("transition_valid", True):
        return "blocked", "blocked"
    if not policy_check_results.get("provenance_valid", True):
        return "blocked", "blocked"
    if not policy_check_results.get("grounding_ok", True):
        return "blocked", "blocked"
    if not policy_check_results["budget_ok"]:
        return "blocked", "budget_blocked"
    if not policy_check_results["schema_valid"] or not policy_check_results["evidence_complete"]:
        return "awaiting_evidence", "awaiting_evidence"
    if not policy_check_results["reviews_complete"]:
        return "review_required", "pending_review"
    return gate["completion_state"], gate["review_status"]


def _skill_owner(company_cfg: dict[str, Any], department: str) -> str:
    departments = company_cfg.get("departments", [])
    target = next((row for row in departments if isinstance(row, dict) and row.get("id") == department), None)
    if target and target.get("owner"):
        return str(target["owner"])
    return "system"


def _tooling_summary(tooling_sessions: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = [str(row.get("status", "")).strip() for row in tooling_sessions if isinstance(row, dict)]
    if any(status == "blocked" for status in statuses):
        tooling_status = "blocked"
    elif any(status == "degraded" for status in statuses):
        tooling_status = "degraded"
    elif tooling_sessions:
        tooling_status = "ready"
    else:
        tooling_status = ""
    return {
        "tooling_status": tooling_status,
        "tooling_artifact_ids": _stable_unique_ids(
            [str(row.get("artifact_id", "")).strip() for row in tooling_sessions if isinstance(row, dict)]
        ),
        "tooling_incident_ids": _stable_unique_ids(
            [str(row.get("incident_id", "")).strip() for row in tooling_sessions if isinstance(row, dict)]
        ),
        "tooling_resolution_record_ids": _stable_unique_ids(
            [str(row.get("tool_resolution_record_id", "")).strip() for row in tooling_sessions if isinstance(row, dict)]
        ),
        "tooling_output_record_ids": _stable_unique_ids(
            [str(row.get("tool_output_record_id", "")).strip() for row in tooling_sessions if isinstance(row, dict)]
        ),
        "tooling_session_count": len([row for row in tooling_sessions if isinstance(row, dict)]),
        "tooling_degraded_turn_count": len(
            [row for row in tooling_sessions if isinstance(row, dict) and str(row.get("status", "")).strip() == "degraded"]
        ),
        "tooling_blocked_turn_count": len(
            [row for row in tooling_sessions if isinstance(row, dict) and str(row.get("status", "")).strip() == "blocked"]
        ),
        "tooling_external_usage": round(
            sum(float(row.get("external_tool_usage", 0.0) or 0.0) for row in tooling_sessions if isinstance(row, dict)),
            4,
        ),
        "tooling_blocking_reasons": _stable_unique_ids(
            [
                str(reason).strip()
                for row in tooling_sessions
                if isinstance(row, dict)
                for reason in row.get("blocking_reasons", [])
                if str(reason).strip()
            ]
        ),
    }


def collect_budget_states(
    ctx: KernelContext,
    *,
    workflow_id: str | None = None,
    agent_ids: list[str] | None = None,
) -> dict[str, str]:
    selected_agents = set(agent_ids or [])
    states: dict[str, str] = {}
    for row in budget_report(ctx):
        if not isinstance(row, dict):
            continue
        scope = str(row.get("scope", ""))
        scope_id = str(row.get("scope_id", ""))
        include = scope == "company"
        if workflow_id and scope == "workflow" and scope_id == workflow_id:
            include = True
        if selected_agents and scope == "agent" and scope_id in selected_agents:
            include = True
        if include:
            key = f"{scope}:{scope_id}:{row.get('resource_type', '')}"
            states[key] = str(row.get("state", "healthy"))
    return states


def plan_agent_turn(
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    *,
    run_id: str,
    agent_id: str,
    requested_max_tokens: int,
    planned_input_tokens: int = 0,
    ctx: KernelContext | None = None,
) -> dict[str, Any]:
    ctx = ctx or load_or_init_kernel(layout, company_cfg)
    planned_output_tokens = max(int(requested_max_tokens), 1)
    reserved_input_tokens = max(int(planned_input_tokens), 0)
    planned_tokens = max(planned_output_tokens + reserved_input_tokens, 1)
    decision = enforce_budget_preflight(
        ctx,
        {
            "tokens": float(planned_tokens),
            "provider_spend": round(planned_tokens * 0.000001, 6),
            "runtime_seconds": 1.0,
        },
        actor=agent_id,
        action=f"agent_turn:{run_id}:{agent_id}",
        workflow_id=run_id,
        agent_id=agent_id,
    )
    recommended_total = int(decision.get("recommended_max_tokens") or planned_tokens)
    decision["recommended_max_tokens"] = max(1, recommended_total - reserved_input_tokens)
    decision["planned_input_tokens"] = reserved_input_tokens
    return decision


def record_agent_turn_usage(
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    *,
    run_id: str,
    agent_id: str,
    usage: dict[str, Any],
    ctx: KernelContext | None = None,
) -> list[dict[str, Any]]:
    ctx = ctx or load_or_init_kernel(layout, company_cfg)
    input_tokens = int(usage.get("input_tokens", 0) or 0)
    output_tokens = int(usage.get("output_tokens", 0) or 0)
    total_tokens = max(input_tokens + output_tokens, 0)
    return update_budget_usage(
        ctx,
        {
            "tokens": float(total_tokens),
            "provider_spend": round(total_tokens * 0.000001, 6),
            "runtime_seconds": 1.0,
        },
        actor=agent_id,
        workflow_id=run_id,
        agent_id=agent_id,
    )


def record_dispatch(
    *,
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    department: str,
    skill_cfg: dict[str, Any],
    run_id: str,
    objective: str,
    log_file: Path,
    cycle_id: str,
    ctx: KernelContext | None = None,
) -> None:
    ctx = ctx or load_or_init_kernel(layout, company_cfg)
    owner_role = _skill_owner(company_cfg, department)
    stage_contract = _run_stage_contract(
        ctx,
        data={
            "skill_id": skill_cfg.get("id"),
            "department": department,
            "phase": skill_cfg.get("phase"),
            "selected_family": skill_cfg.get("selected_family"),
            "operating_loops": skill_cfg.get("operating_loops"),
            "loop_id": skill_cfg.get("loop_id"),
            "stage_id": skill_cfg.get("stage_id"),
            "cycle_id": cycle_id,
            "stage_required_artifacts": skill_cfg.get("stage_required_artifacts"),
            "stage_required_reviews": skill_cfg.get("stage_required_reviews"),
        },
    )
    tool_context = _tool_runtime_context(company_cfg, selected_family=stage_contract["selected_family"])
    objective_id = f"objective-{run_id}"
    backlog_id = f"backlog-{run_id}"
    log_artifact = register_artifact(
        ctx,
        artifact_type="log",
        storage_path=log_file,
        lineage={
            "run_id": run_id,
            "kind": "dispatch_log",
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
        },
        actor=owner_role,
    )
    upsert_authoritative_record(
        ctx,
        record_type="objective",
        record_id=objective_id,
        owner_role=owner_role,
        actor=owner_role,
        state="active",
        provenance={
            "run_id": run_id,
            "department": department,
            "skill_id": skill_cfg["id"],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
            "selected_tool_ids": tool_context["selected_tool_ids"],
        },
        data={
            "objective": objective,
            "department": department,
            "skill_id": skill_cfg["id"],
            "phase": skill_cfg["phase"],
            "selected_family": stage_contract["selected_family"],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
            "tool_context": tool_context,
        },
    )
    upsert_authoritative_record(
        ctx,
        record_type="backlog_item",
        record_id=backlog_id,
        owner_role=owner_role,
        actor=owner_role,
        state="active",
        provenance={"run_id": run_id, "objective_id": objective_id},
        data={
            "objective_id": objective_id,
            "skill_id": skill_cfg["id"],
            "selected_family": stage_contract["selected_family"],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
            "tool_context": tool_context,
            "handoff_chain": list(skill_cfg.get("handoff_chain", [])),
            "acceptance_checks": list(skill_cfg.get("acceptance_checks", [])),
        },
    )
    upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id=f"run-{run_id}",
        owner_role=owner_role,
        actor=owner_role,
        state="active",
        provenance={
            "run_id": run_id,
            "dispatch_artifact_id": log_artifact["artifact_id"],
            "department": department,
            "skill_id": skill_cfg["id"],
            "workflow_type": skill_cfg["phase"],
            "artifact_ids": [log_artifact["artifact_id"]],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
            "selected_tool_ids": tool_context["selected_tool_ids"],
        },
        data={
            "run_id": run_id,
            "completion_state": "awaiting_evidence",
            "department": department,
            "phase": skill_cfg["phase"],
            "skill_id": skill_cfg["id"],
            "agent_ids": _string_list(skill_cfg.get("handoff_chain")) or _string_list(skill_cfg.get("default_agents")),
            "selected_family": stage_contract["selected_family"],
            "operating_loops": stage_contract["operating_loops"],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
            "stage_required_artifacts": stage_contract["stage_required_artifacts"],
            "stage_required_reviews": stage_contract["stage_required_reviews"],
            "required_evidence": list(stage_contract["stage_required_artifacts"]),
            "tool_context": tool_context,
            "attached_artifact_ids": [log_artifact["artifact_id"]],
            "review_status": "not_started",
            "policy_check_results": {"schema_valid": True, "budget_state": "healthy"},
        },
    )
    write_memory_entry(
        ctx,
        layer="working",
        memory_type="working",
        owner_scope=owner_role,
        source_record_ids=[objective_id, backlog_id],
        content={
            "run_id": run_id,
            "objective": objective,
            "department": department,
            "skill_id": skill_cfg["id"],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
        },
        retrieval_metadata={"reason": "dispatch_context"},
        state="working",
    )
    emit_checkpoint(
        ctx,
        run_id=run_id,
        checkpoint_kind="dispatch",
        actor=owner_role,
        recoverable=True,
    )
    run_record = _run_record(ctx, run_id)
    if isinstance(run_record, dict) and str(run_record.get("data", {}).get("completion_state", "")).strip() == "blocked":
        _ensure_run_incident(
            ctx,
            run_record=run_record,
            actor=owner_role,
            source_event_type="run_dispatch_blocked",
        )


def record_execution(
    *,
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    skill_cfg: dict[str, Any],
    department: str,
    run_id: str,
    transcript_file: Path,
    final_output_file: Path,
    turns: list[dict[str, Any]],
    tooling_sessions: list[dict[str, Any]] | None = None,
    ctx: KernelContext | None = None,
) -> dict[str, Any]:
    ctx = ctx or load_or_init_kernel(layout, company_cfg)
    owner_role = _skill_owner(company_cfg, department)
    existing_run_record = _run_record(ctx, run_id)
    lineage_data, lineage_provenance = _run_lineage_metadata(existing_run_record)
    cycle_id = (
        f"{skill_cfg.get('loop_id')}:{skill_cfg.get('stage_id', skill_cfg.get('phase'))}:{run_id}"
        if str(skill_cfg.get("loop_id", "")).strip()
        else f"{department}:{skill_cfg.get('phase')}:{run_id}"
    )
    stage_contract = _run_stage_contract(
        ctx,
        data={
            "skill_id": skill_cfg.get("id"),
            "department": department,
            "phase": skill_cfg.get("phase"),
            "selected_family": skill_cfg.get("selected_family"),
            "operating_loops": skill_cfg.get("operating_loops"),
            "loop_id": skill_cfg.get("loop_id"),
            "stage_id": skill_cfg.get("stage_id"),
            "cycle_id": cycle_id,
            "stage_required_artifacts": skill_cfg.get("stage_required_artifacts"),
            "stage_required_reviews": skill_cfg.get("stage_required_reviews"),
        },
    )
    tool_context = _tool_runtime_context(company_cfg, selected_family=stage_contract["selected_family"])
    turn_agent_ids = [
        str(turn.get("agent_id", "")).strip()
        for turn in turns
        if str(turn.get("agent_id", "")).strip()
    ]
    existing_tooling_sessions = (
        existing_run_record.get("data", {}).get("tooling_sessions", [])
        if isinstance(existing_run_record, dict)
        else []
    )
    active_tooling_sessions = [
        dict(row)
        for row in (tooling_sessions if tooling_sessions is not None else existing_tooling_sessions)
        if isinstance(row, dict)
    ]
    tooling_summary = _tooling_summary(active_tooling_sessions)
    transcript_artifact = register_artifact(
        ctx,
        artifact_type="transcript",
        storage_path=transcript_file,
        lineage={
            "run_id": run_id,
            "kind": "transcript",
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
        },
        actor=owner_role,
    )
    final_output_artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=final_output_file,
        lineage={
            "run_id": run_id,
            "kind": "final_output",
            "parents": [transcript_artifact["artifact_id"]],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
        },
        actor=owner_role,
    )
    retrieval = retrieve_memory_entries(
        ctx,
        layer="semantic",
        reason=f"validate_run:{run_id}",
        workflow_type=str(skill_cfg["phase"]),
        skill_id=str(skill_cfg["id"]),
    )

    total_tokens = 0
    token_usage_by_agent: dict[str, float] = {}
    turn_count_by_agent: dict[str, int] = {}
    for turn in turns:
        usage = turn.get("usage", {})
        turn_tokens = int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
        total_tokens += turn_tokens
        agent_id = str(turn.get("agent_id", "")).strip()
        if agent_id:
            token_usage_by_agent[agent_id] = round(token_usage_by_agent.get(agent_id, 0.0) + float(turn_tokens), 4)
            turn_count_by_agent[agent_id] = turn_count_by_agent.get(agent_id, 0) + 1
    existing_attached_artifact_ids = _stable_unique_ids(
        [
            str(item).strip()
            for item in (existing_run_record.get("data", {}).get("attached_artifact_ids", []) if isinstance(existing_run_record, dict) else [])
            if str(item).strip()
        ]
    )
    attached_artifact_ids = _stable_unique_ids(
        existing_attached_artifact_ids
        + tooling_summary["tooling_artifact_ids"]
        + [transcript_artifact["artifact_id"], final_output_artifact["artifact_id"]]
    )
    gate = _evaluate_evidence_gate(
        ctx,
        run_id=run_id,
        artifact_ids=attached_artifact_ids,
        approval_records=[],
        required_artifacts=stage_contract["stage_required_artifacts"],
        required_reviews=stage_contract["stage_required_reviews"],
    )
    required_reviews = list(stage_contract["stage_required_reviews"])
    if required_reviews:
        update_budget_usage(
            ctx,
            {"human_review_slots": float(len(required_reviews))},
            actor=owner_role,
            workflow_id=run_id,
            agent_id=owner_role,
        )
        for review_kind in required_reviews:
            create_approval_request(
                ctx,
                subject_type="run_outcome",
                subject_id=run_id,
                owner_role=owner_role,
                actor=owner_role,
                rationale=f"Run {run_id} requires {review_kind} before completion.",
                required_artifact_ids=gate["required_artifact_ids"],
                review_kind=review_kind,
            )
    approval_records = [
        record for record in _materialized_view(ctx.view_path("approval_record"))["records"].values()
        if isinstance(record, dict)
        and record.get("data", {}).get("subject_type") == "run_outcome"
        and record.get("data", {}).get("subject_id") == run_id
    ]
    gate = _evaluate_evidence_gate(
        ctx,
        run_id=run_id,
        artifact_ids=attached_artifact_ids,
        approval_records=approval_records,
        required_artifacts=stage_contract["stage_required_artifacts"],
        required_reviews=stage_contract["stage_required_reviews"],
    )
    budget_states = collect_budget_states(ctx, workflow_id=run_id, agent_ids=turn_agent_ids + [owner_role])
    policy_check_results = _build_policy_check_results(
        gate=gate,
        attached_artifact_ids=attached_artifact_ids,
        budget_states=budget_states,
        semantic_retrieval_id=retrieval["retrieval"]["retrieval_id"],
    )
    gate["completion_state"], gate["review_status"] = _completion_state_from_policy(
        gate=gate,
        policy_check_results=policy_check_results,
    )

    run_record = upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id=f"run-{run_id}",
        owner_role=owner_role,
        actor=owner_role,
        state=gate["completion_state"],
        provenance={
            "run_id": run_id,
            "semantic_retrieval_id": retrieval["retrieval"]["retrieval_id"],
            "skill_id": skill_cfg["id"],
            "workflow_type": skill_cfg["phase"],
            "artifact_ids": attached_artifact_ids,
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
            "selected_tool_ids": tool_context["selected_tool_ids"],
            "tooling_status": tooling_summary["tooling_status"],
            "tooling_artifact_ids": tooling_summary["tooling_artifact_ids"],
            **lineage_provenance,
        },
        data={
            "run_id": run_id,
            "skill_id": skill_cfg["id"],
            "workflow_type": skill_cfg["phase"],
            "agent_ids": turn_agent_ids,
            "completion_state": gate["completion_state"],
            "required_evidence": gate["required_artifacts"],
            "attached_artifact_ids": attached_artifact_ids,
            "review_status": gate["review_status"],
            "selected_family": stage_contract["selected_family"],
            "operating_loops": stage_contract["operating_loops"],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
            "turn_count": len(turns),
            "token_usage": total_tokens,
            "artifact_count": len(attached_artifact_ids),
            "acceptance_check_count": len(skill_cfg.get("acceptance_checks", [])),
            "stage_required_artifacts": stage_contract["stage_required_artifacts"],
            "stage_required_reviews": stage_contract["stage_required_reviews"],
            "tool_context": tool_context,
            "tooling_sessions": active_tooling_sessions,
            "tooling_status": tooling_summary["tooling_status"],
            "tooling_artifact_ids": tooling_summary["tooling_artifact_ids"],
            "tooling_incident_ids": tooling_summary["tooling_incident_ids"],
            "tooling_resolution_record_ids": tooling_summary["tooling_resolution_record_ids"],
            "tooling_output_record_ids": tooling_summary["tooling_output_record_ids"],
            "tooling_session_count": tooling_summary["tooling_session_count"],
            "tooling_degraded_turn_count": tooling_summary["tooling_degraded_turn_count"],
            "tooling_blocked_turn_count": tooling_summary["tooling_blocked_turn_count"],
            "tooling_external_usage": tooling_summary["tooling_external_usage"],
            "tooling_blocking_reasons": tooling_summary["tooling_blocking_reasons"],
            "provenance": {
                "semantic_retrieval_id": retrieval["retrieval"]["retrieval_id"],
                "skill_id": skill_cfg["id"],
                "workflow_type": skill_cfg["phase"],
                "loop_id": stage_contract["loop_id"],
                "stage_id": stage_contract["stage_id"],
                "cycle_id": stage_contract["cycle_id"],
            },
            "policy_check_results": policy_check_results,
            **lineage_data,
        },
    )
    kpi_record = upsert_authoritative_record(
        ctx,
        record_type="kpi_snapshot",
        record_id=f"kpi-{run_id}",
        owner_role=owner_role,
        actor=owner_role,
        state="active",
        provenance={"run_id": run_id},
        data={
            "run_id": run_id,
            "department": department,
            "skill_id": skill_cfg["id"],
            "selected_family": stage_contract["selected_family"],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
            "turn_count": len(turns),
            "artifact_count": len(attached_artifact_ids),
            "token_usage": total_tokens,
            "agent_ids": turn_agent_ids,
            "expected_handoff_count": len(_string_list(skill_cfg.get("handoff_chain")) or _string_list(skill_cfg.get("default_agents"))),
            "actual_handoff_count": len(turns),
            "token_usage_by_agent": token_usage_by_agent,
            "turn_count_by_agent": turn_count_by_agent,
            "acceptance_check_count": len(skill_cfg.get("acceptance_checks", [])),
            "tooling_session_count": tooling_summary["tooling_session_count"],
            "tooling_degraded_turn_count": tooling_summary["tooling_degraded_turn_count"],
            "tooling_blocked_turn_count": tooling_summary["tooling_blocked_turn_count"],
            "tooling_external_usage": tooling_summary["tooling_external_usage"],
            "tooling_status": tooling_summary["tooling_status"],
        },
    )
    episodic_memory = write_memory_entry(
        ctx,
        layer="episodic",
        memory_type="episodic",
        owner_scope=owner_role,
        source_record_ids=[run_record["record_id"], kpi_record["record_id"]],
        content={
            "run_id": run_id,
            "completion_state": gate["completion_state"],
            "review_status": gate["review_status"],
            "skill_id": skill_cfg["id"],
            "selected_family": stage_contract["selected_family"],
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
            "artifact_ids": attached_artifact_ids,
        },
        retrieval_metadata={"reason": "completed_run_summary"},
        state="episodic",
    )
    promote_stale_memory(ctx, source_layer="working", target_layer="archive", keep=1)
    promote_stale_memory(ctx, source_layer="episodic", target_layer="archive", keep=5)
    emit_checkpoint(
        ctx,
        run_id=run_id,
        checkpoint_kind="execution",
        actor=owner_role,
        recoverable=gate["completion_state"] != "completed",
    )
    if gate["completion_state"] == "blocked":
        _ensure_run_incident(
            ctx,
            run_record=_run_record(ctx, run_id) or run_record,
            actor=owner_role,
            source_event_type="run_execution_blocked",
        )
    return {
        "run_record": run_record,
        "kpi_record": kpi_record,
        "episodic_memory": episodic_memory,
        "artifact_ids": attached_artifact_ids,
        "budgets": budget_report(ctx),
    }


def review_run_outcome(
    ctx: KernelContext,
    *,
    run_id: str,
    reviewer: str,
    rationale: str,
    review_kind: str,
    reviewed_artifact_ids: list[str],
    approve: bool,
) -> dict[str, Any]:
    run_view = _materialized_view(ctx.view_path("run_outcome"))
    record_id = f"run-{run_id}"
    run_record = run_view["records"].get(record_id)
    if not isinstance(run_record, dict):
        raise ValueError(f"Run outcome not found: {run_id}")
    approval_id = _approval_record_id("run_outcome", run_id, review_kind)
    approval_request = _materialized_view(ctx.view_path("approval_record"))["records"].get(approval_id)
    if not isinstance(approval_request, dict):
        raise ValueError(f"Approval request not found for run '{run_id}' review '{review_kind}'")
    stage_contract = _run_stage_contract(
        ctx,
        data=run_record.get("data", {}),
        provenance=run_record.get("provenance", {}),
        existing=run_record,
    )
    reviewed_artifacts = _validate_run_bound_artifacts(
        ctx,
        run_id=run_id,
        artifact_ids=_stable_unique_ids(reviewed_artifact_ids),
    )
    reviewed_artifact_ids = [artifact["artifact_id"] for artifact in reviewed_artifacts]
    existing_attached_artifact_ids = _stable_unique_ids(
        [str(item) for item in run_record.get("data", {}).get("attached_artifact_ids", [])]
    )
    combined_artifact_ids = _stable_unique_ids(existing_attached_artifact_ids + reviewed_artifact_ids)
    _validate_run_bound_artifacts(ctx, run_id=run_id, artifact_ids=combined_artifact_ids)
    existing_approvals = [
        record for record in _materialized_view(ctx.view_path("approval_record"))["records"].values()
        if isinstance(record, dict)
        and record.get("data", {}).get("subject_type") == "run_outcome"
        and record.get("data", {}).get("subject_id") == run_id
        and record.get("record_id") != approval_id
    ]
    gate_preview = _evaluate_evidence_gate(
        ctx,
        run_id=run_id,
        artifact_ids=combined_artifact_ids,
        approval_records=existing_approvals,
        required_artifacts=stage_contract["stage_required_artifacts"],
        required_reviews=stage_contract["stage_required_reviews"],
    )
    requested_artifact_ids = gate_preview["required_artifact_ids"]
    if approve and gate_preview["missing_artifacts"]:
        raise ValueError(f"Run '{run_id}' is missing required evidence artifacts for review '{review_kind}'")
    if approve and set(reviewed_artifact_ids) != set(requested_artifact_ids):
        raise ValueError(
            f"Review '{review_kind}' must approve the exact required artifact IDs: {requested_artifact_ids}"
        )

    approval = upsert_authoritative_record(
        ctx,
        record_type="approval_record",
        record_id=approval_id,
        owner_role=str(approval_request.get("owner_role", ctx.owner_role)),
        actor=reviewer,
        state="active",
        provenance={"subject_type": "run_outcome", "subject_id": run_id, "review_kind": review_kind},
        data={
            "subject_type": "run_outcome",
            "subject_id": run_id,
            "review_kind": review_kind,
            "rationale": rationale,
            "required_artifact_ids": requested_artifact_ids,
            "status": "approved" if approve else "rejected",
            "reviewer_identity": reviewer,
            "reviewed_artifact_ids": reviewed_artifact_ids,
        },
        bypass_conflict_check=True,
    )
    _append_artifact_review_records(
        ctx,
        artifact_ids=reviewed_artifact_ids,
        actor=reviewer,
        review_record={
            "approval_record_id": approval["record_id"],
            "review_kind": review_kind,
            "status": "approved" if approve else "rejected",
            "reviewer_identity": reviewer,
            "reviewed_at_utc": _utc_now_iso(),
            "required_artifact_ids": requested_artifact_ids,
            "reviewed_artifact_ids": reviewed_artifact_ids,
        },
    )
    existing_approvals = [
        record for record in _materialized_view(ctx.view_path("approval_record"))["records"].values()
        if isinstance(record, dict)
        and record.get("data", {}).get("subject_type") == "run_outcome"
        and record.get("data", {}).get("subject_id") == run_id
    ]
    gate = _evaluate_evidence_gate(
        ctx,
        run_id=run_id,
        artifact_ids=combined_artifact_ids,
        approval_records=existing_approvals,
        required_artifacts=stage_contract["stage_required_artifacts"],
        required_reviews=stage_contract["stage_required_reviews"],
    )
    policy_check_results = _build_policy_check_results(
        gate=gate,
        attached_artifact_ids=combined_artifact_ids,
        budget_states=run_record["data"].get("policy_check_results", {}).get("budget_states", {}),
        semantic_retrieval_id=run_record["data"].get("policy_check_results", {}).get("semantic_retrieval_id"),
    )
    gate["completion_state"], gate["review_status"] = _completion_state_from_policy(
        gate=gate,
        policy_check_results=policy_check_results,
        rejected=not approve,
    )

    updated = upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id=record_id,
        owner_role=str(run_record.get("owner_role", ctx.owner_role)),
        actor=reviewer,
        state=gate["completion_state"],
        provenance={
            **run_record.get("provenance", {}),
            "approval_record_id": approval["record_id"],
            "artifact_ids": combined_artifact_ids,
            "loop_id": stage_contract["loop_id"],
            "stage_id": stage_contract["stage_id"],
            "cycle_id": stage_contract["cycle_id"],
        },
        data={
            **run_record["data"],
            "completion_state": gate["completion_state"],
            "review_status": gate["review_status"],
            "attached_artifact_ids": combined_artifact_ids,
            "policy_check_results": policy_check_results,
        },
        bypass_conflict_check=True,
    )
    emit_checkpoint(
        ctx,
        run_id=run_id,
        checkpoint_kind=f"review-{review_kind}",
        actor=reviewer,
        recoverable=str(updated.get("data", {}).get("completion_state", "")).strip() != "completed",
    )
    if str(updated.get("data", {}).get("completion_state", "")).strip() == "blocked":
        _ensure_run_incident(
            ctx,
            run_record=_run_record(ctx, run_id) or updated,
            actor=reviewer,
            source_event_type="run_review_blocked",
        )
    return {"approval": approval, "run_record": updated}
