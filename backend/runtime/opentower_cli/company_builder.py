from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from .config_loader import ConfigError, validate_repository_integrity
from .catalog_contract import (
    DEFAULT_SKILL_READINESS,
    DEFAULT_SKILL_SOURCE_TYPE,
    DEFAULT_SKILL_STRATEGY,
    DEFAULT_SKILL_VALIDATION_STATUS,
    build_catalog_contract_fields,
)
from .migration_adapter import _runtime_departments
from .online_discovery import (
    discover_online_reference_entries,
    merge_reference_matches,
)
from .operator_contract import ensure_blueprint_company_operator
from .path_compat import ensure_safe_path_component, path_from_user_input
from .platform_bootstrap import INSTANCE_SKELETON_DIRS
from .reference_library import combined_reference_entries
from .rollout_control import require_family_activation
from .schema_validator import validate_payload
from .strategy_selector import skill_strategy_decision
from .tool_catalog import (
    build_family_tool_catalog,
    default_tool_bindings,
    default_tool_readiness,
    materialize_tool_runtime,
    tool_definition_payloads,
)


LEGACY_DEPARTMENT_IDS = {"game", "finance", "drama"}
LEGACY_PREFIXES = ("game-", "finance-", "drama-")
FAMILY_SUFFIXES = {
    "interactive_product_studio": "product-core",
    "narrative_content_studio": "studio-core",
    "regulated_analysis_risk": "risk-core",
    "project_delivery_firm": "delivery-core",
    "operations_heavy_operator": "operations-core",
}
FAMILY_PROFILES: dict[str, dict[str, Any]] = {
    "interactive_product_studio": {
        "label": "Interactive Product Studio",
        "business_types": {"product", "interactive"},
        "delivery_models": {"product", "platform"},
        "primary_artifacts": {"spec", "telemetry", "prototype", "build"},
        "required_control_roles": ["product_lead", "delivery_orchestrator", "quality_owner", "telemetry_owner"],
        "operating_cadence": {
            "daily": "Backlog, build, and QA sync",
            "weekly": "Playtest and telemetry review",
            "monthly": "Roadmap, KPI, and polish planning",
        },
        "kpi_profile": {
            "north_star": "retention_lift",
            "leading_indicators": ["prototype_velocity", "qa_pass_rate", "telemetry_coverage"],
            "lagging_indicators": ["retention", "stability", "event_conversion"],
        },
        "evidence_profile": {
            "required_artifacts": ["loop_spec", "qa_report", "telemetry_plan"],
            "required_reviews": ["design_review", "qa_review"],
            "completion_state_rules": ["missing_qc_blocks_completion", "missing_telemetry_blocks_operate_gate"],
        },
        "operating_loops": ["backlog", "build", "qa", "telemetry", "polish"],
        "policy_constraints": {
            "memory_policy": "Use bounded working memory plus telemetry-backed episodic summaries.",
            "budget_policy": "Degrade drafting before QA or release gates.",
            "artifact_policy": "Gameplay and telemetry artifacts must be versioned before review.",
        },
    },
    "narrative_content_studio": {
        "label": "Narrative Content Studio",
        "business_types": {"content", "studio"},
        "delivery_models": {"studio", "content"},
        "primary_artifacts": {"script", "deck", "edit", "media"},
        "required_control_roles": ["creative_lead", "room_owner", "production_owner", "post_owner"],
        "operating_cadence": {
            "daily": "Room sync across writing, production, and edit",
            "weekly": "Greenlight, production board, and growth review",
            "monthly": "Slate review and release retrospective",
        },
        "kpi_profile": {
            "north_star": "episode_completion_rate",
            "leading_indicators": ["script_readiness", "edit_quality", "growth_experiment_velocity"],
            "lagging_indicators": ["completion", "retention", "release_roi"],
        },
        "evidence_profile": {
            "required_artifacts": ["season_arc_map", "production_board", "qc_report"],
            "required_reviews": ["greenlight_review", "editing_qc"],
            "completion_state_rules": ["missing_qc_blocks_release", "missing_schedule_blocks_production"],
        },
        "operating_loops": ["development", "greenlight", "production", "post", "release", "recap"],
        "policy_constraints": {
            "memory_policy": "Keep script revisions in episodic memory and canon rules in semantic memory.",
            "budget_policy": "Preserve final QC and release sign-off even when degrading drafts.",
            "artifact_policy": "Script, edit, and media artifacts require exact-version sign-off.",
        },
    },
    "regulated_analysis_risk": {
        "label": "Regulated Analysis and Risk",
        "business_types": {"regulated", "finance", "risk"},
        "delivery_models": {"regulated_analysis", "analysis"},
        "primary_artifacts": {"model", "memo", "risk_report", "execution_plan"},
        "required_control_roles": ["analysis_lead", "risk_owner", "compliance_owner", "validation_owner"],
        "operating_cadence": {
            "daily": "Research, risk, and compliance checkpoint",
            "weekly": "Portfolio and scenario review",
            "monthly": "Governance, attribution, and audit review",
        },
        "kpi_profile": {
            "north_star": "risk_adjusted_outcome",
            "leading_indicators": ["research_depth", "signal_stability", "audit_trail_completeness"],
            "lagging_indicators": ["risk_breaches", "drawdown", "policy_exceptions"],
        },
        "evidence_profile": {
            "required_artifacts": ["thesis_cards", "stress_report", "compliance_report"],
            "required_reviews": ["risk_review", "compliance_review", "model_validation"],
            "completion_state_rules": ["missing_compliance_blocks_completion", "missing_audit_trail_blocks_execution"],
        },
        "operating_loops": ["planning", "analysis", "risk_review", "approval", "audit"],
        "policy_constraints": {
            "memory_policy": "Only approved semantic memory may influence authoritative decisions.",
            "budget_policy": "High-risk actions must gate rather than degrade.",
            "artifact_policy": "Execution and risk artifacts are append-only with audit provenance.",
        },
    },
    "project_delivery_firm": {
        "label": "Project Delivery Firm",
        "business_types": {"delivery", "service"},
        "delivery_models": {"project"},
        "primary_artifacts": {"proposal", "plan", "report"},
        "required_control_roles": ["engagement_lead", "delivery_manager", "quality_reviewer"],
        "operating_cadence": {
            "daily": "Project standup and blocker review",
            "weekly": "Client checkpoint and delivery review",
            "monthly": "Portfolio margin and staffing review",
        },
        "kpi_profile": {
            "north_star": "delivery_predictability",
            "leading_indicators": ["handoff_quality", "review_turnaround", "scope_clarity"],
            "lagging_indicators": ["client_acceptance", "margin", "rework_rate"],
        },
        "evidence_profile": {
            "required_artifacts": ["delivery_plan", "review_log", "acceptance_package"],
            "required_reviews": ["delivery_review", "client_acceptance"],
            "completion_state_rules": ["missing_acceptance_blocks_closeout"],
        },
        "operating_loops": ["pipeline", "engagement", "delivery", "review", "acceptance"],
        "policy_constraints": {
            "memory_policy": "Project context expires by engagement stage and must be summarized per milestone.",
            "budget_policy": "Degrade drafting, not client-facing approval gates.",
            "artifact_policy": "Client deliverables and reviews require immutable lineage.",
        },
    },
    "operations_heavy_operator": {
        "label": "Operations Heavy Operator",
        "business_types": {"operations", "operator"},
        "delivery_models": {"operations"},
        "primary_artifacts": {"runbook", "dashboard", "incident_log"},
        "required_control_roles": ["ops_lead", "incident_manager", "quality_controller"],
        "operating_cadence": {
            "daily": "Operational control-room review",
            "weekly": "Throughput and incident review",
            "monthly": "Capacity and resilience planning",
        },
        "kpi_profile": {
            "north_star": "service_reliability",
            "leading_indicators": ["queue_health", "response_time", "handoff_accuracy"],
            "lagging_indicators": ["incident_volume", "sla_misses", "recovery_time"],
        },
        "evidence_profile": {
            "required_artifacts": ["runbook", "shift_log", "incident_summary"],
            "required_reviews": ["ops_review", "incident_postmortem"],
            "completion_state_rules": ["missing_incident_summary_blocks_recovery_closeout"],
        },
        "operating_loops": ["intake", "execution", "monitoring", "incident", "recap"],
        "policy_constraints": {
            "memory_policy": "Shift memory is bounded and summarized into incident history.",
            "budget_policy": "Operational safety gates always outrank cost degradation.",
            "artifact_policy": "Dashboards and incident records must be immutable snapshots.",
        },
    },
}

FAMILY_STAGE_TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "interactive_product_studio": [
        {
            "stage_id": "backlog",
            "phase_aliases": ["discover", "design"],
            "required_artifacts": ["loop_spec", "qa_report", "telemetry_plan"],
            "required_reviews": ["design_review", "qa_review"],
        },
        {
            "stage_id": "build",
            "phase_aliases": ["build"],
            "required_artifacts": ["loop_spec", "qa_report"],
            "required_reviews": ["design_review"],
        },
        {
            "stage_id": "qa",
            "phase_aliases": ["validate"],
            "required_artifacts": ["qa_report"],
            "required_reviews": ["qa_review"],
        },
        {
            "stage_id": "telemetry",
            "phase_aliases": ["operate"],
            "required_artifacts": ["telemetry_plan"],
            "required_reviews": ["qa_review"],
        },
        {
            "stage_id": "polish",
            "phase_aliases": ["improve"],
            "required_artifacts": ["qa_report", "telemetry_plan"],
            "required_reviews": ["design_review", "qa_review"],
        },
    ],
    "narrative_content_studio": [
        {
            "stage_id": "development",
            "phase_aliases": ["discover"],
            "required_artifacts": ["season_arc_map"],
            "required_reviews": ["greenlight_review"],
        },
        {
            "stage_id": "greenlight",
            "phase_aliases": ["design"],
            "required_artifacts": ["season_arc_map", "production_board"],
            "required_reviews": ["greenlight_review"],
        },
        {
            "stage_id": "production",
            "phase_aliases": ["build"],
            "required_artifacts": ["production_board"],
            "required_reviews": ["greenlight_review"],
        },
        {
            "stage_id": "post",
            "phase_aliases": ["validate"],
            "required_artifacts": ["qc_report"],
            "required_reviews": ["editing_qc"],
        },
        {
            "stage_id": "release",
            "phase_aliases": ["operate"],
            "required_artifacts": ["production_board", "qc_report"],
            "required_reviews": ["editing_qc"],
        },
        {
            "stage_id": "recap",
            "phase_aliases": ["improve"],
            "required_artifacts": ["season_arc_map", "qc_report"],
            "required_reviews": ["greenlight_review", "editing_qc"],
        },
    ],
    "regulated_analysis_risk": [
        {
            "stage_id": "planning",
            "phase_aliases": ["discover"],
            "required_artifacts": ["thesis_cards"],
            "required_reviews": ["model_validation"],
        },
        {
            "stage_id": "analysis",
            "phase_aliases": ["design", "build"],
            "required_artifacts": ["thesis_cards", "stress_report"],
            "required_reviews": ["model_validation", "risk_review"],
        },
        {
            "stage_id": "risk_review",
            "phase_aliases": ["validate"],
            "required_artifacts": ["stress_report", "compliance_report"],
            "required_reviews": ["risk_review", "compliance_review"],
        },
        {
            "stage_id": "approval",
            "phase_aliases": ["operate"],
            "required_artifacts": ["compliance_report"],
            "required_reviews": ["compliance_review"],
        },
        {
            "stage_id": "audit",
            "phase_aliases": ["improve"],
            "required_artifacts": ["thesis_cards", "compliance_report"],
            "required_reviews": ["risk_review", "compliance_review", "model_validation"],
        },
    ],
    "project_delivery_firm": [
        {
            "stage_id": "pipeline",
            "phase_aliases": ["discover"],
            "required_artifacts": ["delivery_plan"],
            "required_reviews": ["delivery_review"],
        },
        {
            "stage_id": "engagement",
            "phase_aliases": ["design"],
            "required_artifacts": ["delivery_plan", "review_log"],
            "required_reviews": ["delivery_review"],
        },
        {
            "stage_id": "delivery",
            "phase_aliases": ["build", "operate"],
            "required_artifacts": ["delivery_plan"],
            "required_reviews": ["delivery_review"],
        },
        {
            "stage_id": "review",
            "phase_aliases": ["validate"],
            "required_artifacts": ["review_log"],
            "required_reviews": ["delivery_review"],
        },
        {
            "stage_id": "acceptance",
            "phase_aliases": ["improve"],
            "required_artifacts": ["acceptance_package"],
            "required_reviews": ["delivery_review", "client_acceptance"],
        },
    ],
    "operations_heavy_operator": [
        {
            "stage_id": "intake",
            "phase_aliases": ["discover", "design"],
            "required_artifacts": ["runbook"],
            "required_reviews": ["ops_review"],
        },
        {
            "stage_id": "execution",
            "phase_aliases": ["build"],
            "required_artifacts": ["runbook", "shift_log"],
            "required_reviews": ["ops_review"],
        },
        {
            "stage_id": "monitoring",
            "phase_aliases": ["validate"],
            "required_artifacts": ["shift_log"],
            "required_reviews": ["ops_review"],
        },
        {
            "stage_id": "incident",
            "phase_aliases": ["operate"],
            "required_artifacts": ["incident_summary"],
            "required_reviews": ["incident_postmortem"],
        },
        {
            "stage_id": "recap",
            "phase_aliases": ["improve"],
            "required_artifacts": ["shift_log", "incident_summary"],
            "required_reviews": ["ops_review", "incident_postmortem"],
        },
    ],
}

BUSINESS_TYPE_COMPATIBILITY = {
    "product": {"product", "platform"},
    "interactive": {"product", "platform"},
    "content": {"studio", "content"},
    "studio": {"studio", "content"},
    "regulated": {"regulated_analysis", "analysis"},
    "finance": {"regulated_analysis", "analysis"},
    "risk": {"regulated_analysis", "analysis"},
    "delivery": {"project"},
    "service": {"project"},
    "operations": {"operations"},
    "operator": {"operations"},
}

REFERENCE_SKILL_REQUIRED_KEYS = {
    "id",
    "department",
    "phase",
    "summary",
    "command",
    "default_agents",
    "handoff_chain",
    "escalation_path",
    "acceptance_checks",
    "output",
}
NEGATIVE_BOUNDARY_MARKERS = (
    "not for",
    "not suitable for",
    "do not use for",
    "not compatible with",
    "incompatible with",
    "exclude",
    "avoid using for",
)
POSITIVE_ONLY_BOUNDARY_MARKERS = (
    "only for",
    "only use for",
    "exclusive to",
)
BOUNDARY_GROUP_KEYWORDS = {
    "product": {"product", "interactive", "platform", "prototype", "telemetry", "retention"},
    "content": {"content", "studio", "narrative", "script", "episode", "media"},
    "regulated": {"regulated", "analysis", "finance", "risk", "compliance", "audit"},
    "delivery": {"delivery", "project", "service", "client", "proposal", "acceptance"},
    "operations": {"operations", "operator", "runbook", "incident", "dashboard", "queue", "logistics"},
}
FAMILY_BOUNDARY_GROUPS = {
    "interactive_product_studio": "product",
    "narrative_content_studio": "content",
    "regulated_analysis_risk": "regulated",
    "project_delivery_firm": "delivery",
    "operations_heavy_operator": "operations",
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _catalog_missing_requirements(row: dict[str, Any]) -> list[str]:
    return [str(item).strip() for item in row.get("missing_requirements", []) if str(item).strip()]


TOOL_GATE_PREFERRED_KINDS_BY_PHASE: dict[str, set[str]] = {
    "discover": {"search", "browser", "analysis", "data_feed", "vcs", "workspace_io"},
    "design": {"search", "browser", "analysis", "data_feed", "editor", "workspace_io", "vcs"},
    "build": {"workspace_io", "editor", "shell", "vcs", "analysis", "asset_management"},
    "validate": {"review", "shell", "analysis", "browser", "vcs", "operations", "data_feed"},
    "operate": {"operations", "data_feed", "browser", "analysis", "workspace_io", "shell"},
    "improve": {"analysis", "search", "browser", "vcs", "review", "workspace_io"},
}
TOOL_GATE_STRICT_PHASES = {"build", "validate", "operate"}
TOOL_GATE_MANDATORY_LIVE_KINDS = {"workspace_io", "vcs"}
TOOL_GATE_EXPLORATORY_PHASES = {"discover", "design", "improve"}


def _normalized_tool_policy(
    policy_row: dict[str, Any] | None,
    *,
    defaults: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row = policy_row if isinstance(policy_row, dict) else {}
    default_row = defaults if isinstance(defaults, dict) else {}

    def _policy_list(key: str) -> list[str]:
        source = row[key] if key in row else default_row.get(key, [])
        if not isinstance(source, list):
            source = []
        return [str(item).strip() for item in source if str(item).strip()]

    execution_mode_source = row.get("execution_mode") if "execution_mode" in row else default_row.get("execution_mode", "")
    allow_degraded_source = row.get("allow_degraded_tools") if "allow_degraded_tools" in row else default_row.get("allow_degraded_tools", False)
    return {
        "execution_mode": str(execution_mode_source).strip()
        or str(default_row.get("execution_mode", "")).strip()
        or "best_effort",
        "allow_degraded_tools": bool(allow_degraded_source),
        "allowed_tool_ids": _policy_list("allowed_tool_ids"),
        "required_tool_ids": _policy_list("required_tool_ids"),
        "prohibited_tool_ids": _policy_list("prohibited_tool_ids"),
        "required_tool_capabilities": _policy_list("required_tool_capabilities"),
        "prohibited_tool_capabilities": _policy_list("prohibited_tool_capabilities"),
    }


def tool_policy_from_gate(gate_row: dict[str, Any]) -> dict[str, Any]:
    return _normalized_tool_policy(
        {
            "execution_mode": gate_row.get("execution_mode", ""),
            "allow_degraded_tools": gate_row.get("allow_degraded_tools", False),
            "allowed_tool_ids": gate_row.get("allowed_tool_ids", []),
            "required_tool_ids": gate_row.get("required_tool_ids", []),
            "prohibited_tool_ids": gate_row.get("prohibited_tool_ids", []),
            "required_tool_capabilities": gate_row.get("required_capabilities", []),
            "prohibited_tool_capabilities": gate_row.get("prohibited_capabilities", []),
        }
    )


def build_company_tool_gates(
    skill_rows: list[dict[str, Any]],
    tool_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    tool_rows_by_family: dict[str, list[dict[str, Any]]] = {}
    for row in tool_rows:
        if not isinstance(row, dict):
            continue
        selected_family = str(row.get("selected_family", "")).strip()
        if not selected_family:
            continue
        tool_rows_by_family.setdefault(selected_family, []).append(row)

    gate_rows: list[dict[str, Any]] = []
    for row in skill_rows:
        if not isinstance(row, dict):
            continue
        skill_id = str(row.get("id", "")).strip()
        selected_family = str(row.get("selected_family", "")).strip()
        phase = str(row.get("phase", "")).strip()
        family_tool_rows = tool_rows_by_family.get(selected_family, [])
        family_tool_ids = [
            str(tool_row.get("id", "")).strip()
            for tool_row in family_tool_rows
            if str(tool_row.get("id", "")).strip()
        ]
        preferred_kinds = TOOL_GATE_PREFERRED_KINDS_BY_PHASE.get(phase, set())
        preferred_tool_ids = [
            str(tool_row.get("id", "")).strip()
            for tool_row in family_tool_rows
            if str(tool_row.get("id", "")).strip()
            and (
                not preferred_kinds
                or str(tool_row.get("kind", "")).strip() in preferred_kinds
            )
        ]
        if not preferred_tool_ids:
            preferred_tool_ids = list(family_tool_ids)
        strict_allowed_tool_ids = [
            str(tool_row.get("id", "")).strip()
            for tool_row in family_tool_rows
            if str(tool_row.get("id", "")).strip() in preferred_tool_ids
            and not [str(item).strip() for item in tool_row.get("required_credentials", []) if str(item).strip()]
            and "network_access"
            not in [str(item).strip() for item in tool_row.get("required_runtime", []) if str(item).strip()]
        ]
        strict_default_tool_ids = [
            str(tool_row.get("id", "")).strip()
            for tool_row in family_tool_rows
            if str(tool_row.get("id", "")).strip() in strict_allowed_tool_ids
            and str(tool_row.get("kind", "")).strip() in TOOL_GATE_MANDATORY_LIVE_KINDS
        ]
        allowed_tool_ids = list(preferred_tool_ids)
        required_tool_ids: list[str] = []
        if phase in TOOL_GATE_STRICT_PHASES:
            if strict_allowed_tool_ids:
                allowed_tool_ids = list(strict_allowed_tool_ids)
                if strict_default_tool_ids:
                    required_tool_ids = list(strict_default_tool_ids)
                    execution_mode = "required"
                    rationale = [
                        "This stage is execution-adjacent, so require local tools that can be validated deterministically.",
                        "Default allowlists stay local and deterministic; external or credential-bound tools require explicit policy overrides.",
                    ]
                else:
                    execution_mode = "best_effort"
                    rationale = [
                        "This stage narrows execution to deterministic local tools, but no mandatory live-gated tool is available by default.",
                        "Execution remains best-effort until the operator pins a required live tool through an explicit policy override.",
                    ]
            else:
                allowed_tool_ids = []
                execution_mode = "best_effort"
                rationale = [
                    "This stage does not authorize preferred external or credential-bound tools by default when no deterministic local tool is available.",
                    "Operators must explicitly override policy before using network-backed or credential-bound tooling in this strict phase.",
                ]
        else:
            execution_mode = "best_effort"
            rationale = [
                "This stage allows degraded progress, so tool enforcement stays best-effort unless the operator overrides policy.",
            ]
        if preferred_tool_ids and preferred_tool_ids != family_tool_ids:
            rationale.append("Allowed tools are narrowed to kinds that fit the current workflow phase.")
        gate_rows.append(
            {
                "tool_gate_id": f"{skill_id}-tool-gate",
                "skill_id": skill_id,
                "phase": phase,
                "selected_family": selected_family,
                "loop_id": str(row.get("loop_id", "")).strip(),
                "stage_id": str(row.get("stage_id", "")).strip(),
                "stage_order": int(row.get("stage_order", 0) or 0),
                "stage_required_artifacts": [
                    str(item).strip()
                    for item in row.get("stage_required_artifacts", [])
                    if str(item).strip()
                ],
                "stage_required_reviews": [
                    str(item).strip()
                    for item in row.get("stage_required_reviews", [])
                    if str(item).strip()
                ],
                "allowed_tool_ids": list(allowed_tool_ids),
                "preferred_tool_ids": list(preferred_tool_ids),
                "required_tool_ids": list(required_tool_ids),
                "prohibited_tool_ids": [],
                "required_capabilities": [],
                "prohibited_capabilities": [],
                "allow_degraded_tools": phase in TOOL_GATE_EXPLORATORY_PHASES,
                "execution_mode": execution_mode,
                "rationale": rationale,
            }
        )
    return gate_rows


def _slugify(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return normalized or "generated-company"


def _display_name(identifier: str) -> str:
    return identifier.replace("-", " ").replace("_", " ").title()


def _load_structured_file(path: Path) -> dict[str, Any]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise ValueError(f"Structured payload must be a mapping: {path}")
    return payload


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _write_generated_tool_definition_files(
    company_root: Path,
    *,
    tool_rows: list[dict[str, Any]],
    binding_rows: list[dict[str, Any]],
    readiness_rows: list[dict[str, Any]],
    org_version_id: str | None = None,
) -> None:
    roots = [company_root / "generated" / "tools"]
    normalized_org_version_id = str(org_version_id or "").strip()
    if normalized_org_version_id:
        roots.insert(0, company_root / "org-versions" / normalized_org_version_id / "generated" / "tools")
    for row in tool_definition_payloads(tool_rows, binding_rows, readiness_rows):
        for root in roots:
            _write_json(root / f"{row['tool_id']}.json", row["payload"])


def load_brief(path: Path) -> dict[str, Any]:
    brief = _load_structured_file(path)
    constraints = brief.get("constraints")
    if isinstance(constraints, dict):
        reference_file = constraints.get("reference_library_file")
        if reference_file:
            constraints["reference_library_file"] = str(path_from_user_input(str(reference_file), root=path.parent).resolve())
        reference_root = constraints.get("reference_library_root")
        if reference_root:
            constraints["reference_library_root"] = str(path_from_user_input(str(reference_root), root=path.parent).resolve())
        rollout_manifest = constraints.get("rollout_manifest_file")
        if rollout_manifest:
            constraints["rollout_manifest_file"] = str(path_from_user_input(str(rollout_manifest), root=path.parent).resolve())
    brief.setdefault("company_name", "Generated Company")
    return brief


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip().lower() for item in value if str(item).strip()]


def _required_string_list(value: Any, *, label: str) -> list[str]:
    if not isinstance(value, list) or not value or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f"{label} must be a non-empty list of strings")
    return [item.strip() for item in value]


def _normalize_brief(brief: dict[str, Any]) -> dict[str, Any]:
    company_name = str(brief.get("company_name", "Generated Company")).strip() or "Generated Company"
    business_type = str(brief.get("business_type", "")).strip().lower()
    delivery_model = str(brief.get("delivery_model", "")).strip().lower()
    regulation_level = str(brief.get("regulation_level", "medium")).strip().lower()
    primary_artifacts = _string_list(brief.get("primary_artifacts"))
    narrative = str(brief.get("brief", "")).strip().lower()
    constraints = brief.get("constraints", {})
    if constraints is None:
        constraints = {}
    if not isinstance(constraints, dict):
        raise ValueError("brief.constraints must be a mapping when provided")

    if not business_type:
        if any(token in narrative for token in ("trade", "portfolio", "compliance", "risk")):
            business_type = "regulated"
        elif any(token in narrative for token in ("episode", "script", "show", "studio")):
            business_type = "content"
        elif any(token in narrative for token in ("operation", "queue", "support", "logistics")):
            business_type = "operations"
        elif any(token in narrative for token in ("client", "engagement", "delivery", "project")):
            business_type = "delivery"
        else:
            business_type = "product"

    if not delivery_model:
        compatibility = sorted(BUSINESS_TYPE_COMPATIBILITY.get(business_type, {"product"}))
        delivery_model = compatibility[0]

    return {
        "company_name": company_name,
        "company_id": _slugify(company_name),
        "business_type": business_type,
        "delivery_model": delivery_model,
        "regulation_level": regulation_level,
        "primary_artifacts": primary_artifacts,
        "brief": str(brief.get("brief", "")).strip(),
        "constraints": constraints,
    }


def _validate_normalized_brief(brief: dict[str, Any]) -> None:
    business_type = brief["business_type"]
    delivery_model = brief["delivery_model"]
    if business_type not in BUSINESS_TYPE_COMPATIBILITY:
        raise ValueError(f"Unsupported business_type: {business_type}")
    if delivery_model not in {"product", "platform", "studio", "content", "regulated_analysis", "analysis", "project", "operations"}:
        raise ValueError(f"Unsupported delivery_model: {delivery_model}")
    if delivery_model not in BUSINESS_TYPE_COMPATIBILITY[business_type]:
        raise ValueError(
            "Contradictory brief: delivery_model "
            f"'{delivery_model}' is incompatible with business_type '{business_type}'"
        )
    if brief["regulation_level"] not in {"low", "medium", "high"}:
        raise ValueError(f"Unsupported regulation_level: {brief['regulation_level']}")


def _score_family(family_id: str, brief: dict[str, Any]) -> tuple[int, list[str]]:
    profile = FAMILY_PROFILES[family_id]
    score = 0
    reasons: list[str] = []
    if brief["business_type"] in profile["business_types"]:
        score += 6
        reasons.append(f"business_type:{brief['business_type']}")
    if brief["delivery_model"] in profile["delivery_models"]:
        score += 5
        reasons.append(f"delivery_model:{brief['delivery_model']}")
    if brief["regulation_level"] == "high" and family_id == "regulated_analysis_risk":
        score += 3
        reasons.append("regulation:high")
    if brief["regulation_level"] == "high" and family_id != "regulated_analysis_risk":
        score -= 2
    artifact_matches = sorted(set(brief["primary_artifacts"]) & set(profile["primary_artifacts"]))
    if artifact_matches:
        score += len(artifact_matches)
        reasons.append(f"artifacts:{','.join(artifact_matches)}")
    if not reasons:
        reasons.append("fallback:lowest_regret_default")
    return score, reasons


def _boundary_groups(text: str) -> set[str]:
    lowered = text.lower()
    return {
        group
        for group, keywords in BOUNDARY_GROUP_KEYWORDS.items()
        if any(keyword in lowered for keyword in keywords)
    }


def _brief_boundary_groups(selected_family: str, brief: dict[str, Any]) -> set[str]:
    groups = {FAMILY_BOUNDARY_GROUPS[selected_family]}
    tokens = {
        str(brief.get("business_type", "")).lower(),
        str(brief.get("delivery_model", "")).lower(),
        selected_family.lower(),
        *[str(item).lower() for item in brief.get("primary_artifacts", [])],
    }
    narrative = str(brief.get("brief", "")).lower()
    for group, keywords in BOUNDARY_GROUP_KEYWORDS.items():
        if any(token in keywords for token in tokens if token):
            groups.add(group)
        elif any(keyword in narrative for keyword in keywords):
            groups.add(group)
    return groups


def _reference_conflicts_with_brief(reference: dict[str, Any], *, selected_family: str, brief: dict[str, Any]) -> bool:
    if str(reference.get("reference_level", "")) != "promoted_reference":
        return False
    brief_groups = _brief_boundary_groups(selected_family, brief)
    for boundary in reference.get("applicability_boundaries", []):
        text = str(boundary).strip().lower()
        if not text:
            continue
        groups = _boundary_groups(text)
        if not groups:
            continue
        if any(marker in text for marker in NEGATIVE_BOUNDARY_MARKERS) and brief_groups & groups:
            return True
        if any(marker in text for marker in POSITIVE_ONLY_BOUNDARY_MARKERS) and not (brief_groups & groups):
            return True
    return False


def _reference_adaptation_rationale(
    reference: dict[str, Any],
    *,
    selected_family: str,
    brief: dict[str, Any],
) -> list[str]:
    company_name = str(brief.get("company_name", "Generated Company")).strip() or "Generated Company"
    primary_artifacts = [str(item).strip() for item in brief.get("primary_artifacts", []) if str(item).strip()]
    reusable_traits = [str(item).strip() for item in reference.get("reusable_traits", []) if str(item).strip()]
    boundaries = [str(item).strip() for item in reference.get("applicability_boundaries", []) if str(item).strip()]
    reference_id = str(reference.get("reference_id", "")).strip()
    source_family = str(reference.get("source_family", reference.get("proposed_family", selected_family))).strip() or selected_family

    rationale = [
        (
            f"Reuse only the {source_family} operating-model scaffold from {reference_id} for {company_name}; "
            "rename departments, roles, skills, and artifacts to target-specific identities."
        ),
        (
            f"Adapt the exemplar to the target brief profile "
            f"{brief['business_type']}/{brief['delivery_model']}/{brief['regulation_level']} "
            f"within the selected family {selected_family}."
        ),
    ]
    if primary_artifacts:
        rationale.append(
            "Map reusable workflow structure to the target evidence and delivery artifacts: "
            + ", ".join(primary_artifacts)
            + "."
        )
    if reusable_traits:
        rationale.append(
            "Carry forward only the reusable traits that fit this brief: "
            + ", ".join(reusable_traits[:3])
            + "."
        )
    if boundaries:
        rationale.append(
            "Respect exemplar applicability boundaries during reuse: "
            + boundaries[0]
        )
    rationale.append("Document any additional deviations from the exemplar before treating the generated company as reference-stable.")
    return rationale


def _normalized_reference_skill_catalog(raw_catalog: Any, *, source_department_id: str) -> list[dict[str, Any]]:
    if raw_catalog is None:
        return []
    rows = raw_catalog.get("skills", []) if isinstance(raw_catalog, dict) else raw_catalog
    if not isinstance(rows, list):
        raise ValueError("reference skill_catalog must be a list or a mapping with a 'skills' list")

    normalized_rows: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"reference skill_catalog[{index}] must be a mapping")
        normalized_row = dict(row)
        normalized_row.setdefault("department", source_department_id)
        if str(normalized_row["department"]) != source_department_id:
            raise ValueError(
                "reference skill_catalog entry department does not match source_department_id: "
                f"{normalized_row['department']} != {source_department_id}"
            )
        if normalized_row.get("id"):
            normalized_row.setdefault("command", f"/{normalized_row['id']}")
        missing = sorted(field for field in REFERENCE_SKILL_REQUIRED_KEYS if field not in normalized_row)
        if missing:
            raise ValueError(
                "reference skill_catalog entry is missing required fields: "
                f"{', '.join(missing)}"
            )
        for key in ("default_agents", "handoff_chain", "escalation_path", "acceptance_checks", "output"):
            normalized_row[key] = _required_string_list(
                normalized_row.get(key),
                label=f"reference skill_catalog[{index}] field '{key}'",
            )
        normalized_row["id"] = str(normalized_row["id"]).strip()
        normalized_row["department"] = source_department_id
        normalized_row["phase"] = str(normalized_row["phase"]).strip()
        normalized_row["summary"] = str(normalized_row["summary"]).strip()
        normalized_row["command"] = str(normalized_row["command"]).strip()
        normalized_rows.append(normalized_row)
    return normalized_rows


def _normalized_reference_department_snapshot(reference: dict[str, Any]) -> dict[str, Any] | None:
    snapshot = reference.get("department_snapshot")
    if snapshot is None and reference.get("agents"):
        snapshot = {
            "id": reference["source_department_id"],
            "name": reference.get("source_department_name", _display_name(str(reference["source_department_id"]))),
            "owner": reference.get("owner"),
            "agents": reference.get("agents"),
        }
    if snapshot is None:
        return None
    if not isinstance(snapshot, dict):
        raise ValueError("reference department_snapshot must be a mapping")
    department_id = str(snapshot.get("id", reference["source_department_id"])).strip()
    if department_id != str(reference["source_department_id"]):
        raise ValueError(
            "reference department_snapshot.id must match source_department_id: "
            f"{department_id} != {reference['source_department_id']}"
        )
    owner = str(snapshot.get("owner", reference.get("owner", ""))).strip()
    agents = _required_string_list(
        snapshot.get("agents", reference.get("agents")),
        label=f"reference department_snapshot.agents for {department_id}",
    )
    if owner not in agents:
        raise ValueError(f"reference department_snapshot owner '{owner}' must appear in agents")
    return {
        "id": department_id,
        "name": str(snapshot.get("name", reference.get("source_department_name", _display_name(department_id)))).strip(),
        "owner": owner,
        "agents": agents,
    }


def _resolve_reference_runtime_seed(
    reference: dict[str, Any],
    *,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    source_department_id = str(reference["source_department_id"])
    has_self_contained_runtime = _reference_has_self_contained_runtime(reference)
    if has_self_contained_runtime:
        department_snapshot = _normalized_reference_department_snapshot(reference)
        skill_rows = _normalized_reference_skill_catalog(
            reference.get("skill_catalog", reference.get("skills")),
            source_department_id=source_department_id,
        )
        if department_snapshot is None or not skill_rows:
            raise ValueError(
                "Matched reference points to unavailable source_department_id "
                f"'{source_department_id}' in the local seed library and does not provide a self-contained package"
            )
        return department_snapshot, skill_rows

    local_department = next(
        (
            row for row in company_cfg.get("departments", [])
            if isinstance(row, dict) and row.get("id") == source_department_id
        ),
        None,
    )
    if local_department is not None:
        local_skill_rows = [
            row for row in skills_cfg.get("skills", [])
            if isinstance(row, dict) and row.get("department") == source_department_id
        ]
        if not local_skill_rows:
            raise ValueError(
                f"Matched reference source_department_id '{source_department_id}' has no compatible skill rows"
            )
        return local_department, local_skill_rows

    raise ValueError(
        "Matched reference points to unavailable source_department_id "
        f"'{source_department_id}' in the local seed library and does not provide a self-contained package"
    )


def _reference_can_seed_runtime(
    reference: dict[str, Any],
    *,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
) -> bool:
    source_department_id = str(reference["source_department_id"])
    has_self_contained_runtime = _reference_has_self_contained_runtime(reference)
    if has_self_contained_runtime:
        try:
            department_snapshot = _normalized_reference_department_snapshot(reference)
            skill_rows = _normalized_reference_skill_catalog(
                reference.get("skill_catalog", reference.get("skills")),
                source_department_id=source_department_id,
            )
        except ValueError:
            return False
        return department_snapshot is not None and bool(skill_rows)

    local_department = next(
        (
            row for row in company_cfg.get("departments", [])
            if isinstance(row, dict) and row.get("id") == source_department_id
        ),
        None,
    )
    if local_department is not None:
        return any(
            isinstance(row, dict) and row.get("department") == source_department_id
            for row in skills_cfg.get("skills", [])
        )

    return False


def _reference_has_self_contained_runtime(reference: dict[str, Any]) -> bool:
    skill_catalog = reference.get("skill_catalog", reference.get("skills"))
    skill_rows: list[Any] = []
    if isinstance(skill_catalog, dict):
        raw_rows = skill_catalog.get("skills", [])
        if isinstance(raw_rows, list):
            skill_rows = raw_rows
    elif isinstance(skill_catalog, list):
        skill_rows = skill_catalog
    if any(isinstance(row, dict) for row in skill_rows):
        return True

    department_snapshot = reference.get("department_snapshot")
    if isinstance(department_snapshot, dict):
        owner = department_snapshot.get("owner")
        if isinstance(owner, str) and owner.strip():
            return True
        agents = department_snapshot.get("agents", [])
        if isinstance(agents, list) and any(str(agent).strip() for agent in agents):
            return True
    return False


def _reference_matches(
    *,
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    selected_family: str,
    brief: dict[str, Any],
    constraints: dict[str, Any],
) -> list[dict[str, Any]]:
    local_matches = [
        row
        for row in combined_reference_entries(
            root=root,
            company_cfg=company_cfg,
            skills_cfg=skills_cfg,
            library_root=constraints.get("reference_library_root"),
            reference_file=constraints.get("reference_library_file"),
        )
        if row["proposed_family"] == selected_family
    ]
    local_matches = [
        row for row in local_matches
        if not _reference_conflicts_with_brief(row, selected_family=selected_family, brief=brief)
    ]
    local_matches = [
        row for row in local_matches
        if _reference_can_seed_runtime(
            row,
            company_cfg=company_cfg,
            skills_cfg=skills_cfg,
        )
    ]
    online_matches = discover_online_reference_entries(
        selected_family=selected_family,
        brief=brief,
        local_matches=local_matches,
    )
    matches = merge_reference_matches(
        brief=brief,
        local_matches=local_matches,
        online_matches=online_matches,
    )
    return [
        {
            **row,
            "adaptation_rationale": _reference_adaptation_rationale(
                row,
                selected_family=selected_family,
                brief=brief,
            ),
        }
        for row in matches
    ]


def _without_legacy_prefix(value: str) -> str:
    for prefix in LEGACY_PREFIXES:
        if value.startswith(prefix):
            return value[len(prefix) :]
    return value


def _generated_department_id(company_id: str, family_id: str) -> str:
    return f"{company_id}-{FAMILY_SUFFIXES[family_id]}"


def _generated_identifier(company_id: str, source_id: str) -> str:
    return f"{company_id}-{_without_legacy_prefix(source_id)}"


def _generated_loop_id(company_id: str, family_id: str) -> str:
    return f"{company_id}-{FAMILY_SUFFIXES[family_id]}-loop"


def _stage_template_map(family_id: str) -> dict[str, dict[str, Any]]:
    templates = FAMILY_STAGE_TEMPLATES.get(family_id, [])
    return {str(template["stage_id"]): template for template in templates}


def _resolve_stage_template(family_id: str, phase: str) -> tuple[int, dict[str, Any]]:
    normalized_phase = str(phase).strip().lower()
    for index, template in enumerate(FAMILY_STAGE_TEMPLATES.get(family_id, [])):
        aliases = {str(alias).strip().lower() for alias in template.get("phase_aliases", [])}
        if normalized_phase in aliases:
            return index, template
    raise ValueError(f"No stage template for family '{family_id}' phase '{phase}'")


def _operating_loop_templates(*, company_id: str, family_id: str) -> list[dict[str, Any]]:
    loop_id = _generated_loop_id(company_id, family_id)
    templates: list[dict[str, Any]] = []
    for index, template in enumerate(FAMILY_STAGE_TEMPLATES.get(family_id, [])):
        templates.append(
            {
                "loop_id": loop_id,
                "selected_family": family_id,
                "stage_id": template["stage_id"],
                "stage_order": index,
                "phase_aliases": list(template.get("phase_aliases", [])),
                "required_artifacts": list(template.get("required_artifacts", [])),
                "required_reviews": list(template.get("required_reviews", [])),
            }
        )
    return templates


def _validate_operating_loop_templates(
    *,
    blueprint: dict[str, Any],
    selected_family: str,
    operating_loops: list[str],
) -> tuple[dict[str, dict[str, Any]], str]:
    templates = blueprint.get("operating_loop_templates")
    if not isinstance(templates, list) or not templates:
        raise ValueError("Blueprint is missing operating_loop_templates")

    template_by_stage: dict[str, dict[str, Any]] = {}
    loop_ids: set[str] = set()
    stage_orders: set[int] = set()
    for template in templates:
        if not isinstance(template, dict):
            raise ValueError("Blueprint operating_loop_templates must contain mappings")
        stage_id = str(template.get("stage_id", "")).strip()
        if not stage_id:
            raise ValueError("Blueprint operating_loop_templates entry missing stage_id")
        if stage_id in template_by_stage:
            raise ValueError(f"Blueprint operating_loop_templates contains duplicate stage_id '{stage_id}'")
        if stage_id not in operating_loops:
            raise ValueError(
                f"Blueprint operating_loop_templates stage_id '{stage_id}' is not part of operating_loops {operating_loops}"
            )
        template_selected_family = str(template.get("selected_family", "")).strip()
        if template_selected_family != selected_family:
            raise ValueError(
                "Blueprint operating_loop_templates selected_family does not match blueprint selected_family: "
                f"{template_selected_family} != {selected_family}"
            )
        loop_id = str(template.get("loop_id", "")).strip()
        if not loop_id:
            raise ValueError(f"Blueprint operating_loop_templates entry for stage '{stage_id}' is missing loop_id")
        loop_ids.add(loop_id)
        stage_order = template.get("stage_order")
        if not isinstance(stage_order, int):
            raise ValueError(f"Blueprint operating_loop_templates entry for stage '{stage_id}' is missing integer stage_order")
        stage_orders.add(stage_order)
        phase_aliases = [str(item).strip() for item in template.get("phase_aliases", []) if str(item).strip()]
        required_artifacts = [str(item).strip() for item in template.get("required_artifacts", []) if str(item).strip()]
        required_reviews = [str(item).strip() for item in template.get("required_reviews", []) if str(item).strip()]
        if not phase_aliases:
            raise ValueError(f"Blueprint operating_loop_templates entry for stage '{stage_id}' is missing phase_aliases")
        if not required_artifacts:
            raise ValueError(f"Blueprint operating_loop_templates entry for stage '{stage_id}' is missing required_artifacts")
        if not required_reviews:
            raise ValueError(f"Blueprint operating_loop_templates entry for stage '{stage_id}' is missing required_reviews")
        template_by_stage[stage_id] = {
            "loop_id": loop_id,
            "selected_family": template_selected_family,
            "stage_order": stage_order,
            "phase_aliases": phase_aliases,
            "required_artifacts": required_artifacts,
            "required_reviews": required_reviews,
        }

    missing_stage_ids = sorted(set(operating_loops) - set(template_by_stage))
    extra_stage_ids = sorted(set(template_by_stage) - set(operating_loops))
    if missing_stage_ids or extra_stage_ids:
        raise ValueError(
            "Blueprint operating loop template coverage must exactly match operating_loops: "
            f"missing={missing_stage_ids}, extra={extra_stage_ids}"
        )
    if len(loop_ids) != 1:
        raise ValueError(f"Blueprint operating_loop_templates contains conflicting loop_ids: {sorted(loop_ids)}")
    expected_stage_orders = set(range(len(operating_loops)))
    if stage_orders != expected_stage_orders:
        raise ValueError(
            "Blueprint operating_loop_templates stage_order values must exactly cover "
            f"{sorted(expected_stage_orders)}, got {sorted(stage_orders)}"
        )
    return template_by_stage, next(iter(loop_ids))


def _is_legacy_runtime_identifier(value: str) -> bool:
    return value in LEGACY_DEPARTMENT_IDS or value.startswith(LEGACY_PREFIXES)


def _primary_reference_payload(references: list[dict[str, Any]]) -> dict[str, Any]:
    primary = references[0]
    return {
        "reference_id": str(primary["reference_id"]),
        "reference_level": str(primary["reference_level"]),
        "source_department_id": str(primary["source_department_id"]),
        "adaptation_rationale": [
            str(item).strip()
            for item in primary.get("adaptation_rationale", [])
            if str(item).strip()
        ],
    }


def _primary_reference_id(blueprint: dict[str, Any]) -> str:
    primary = blueprint.get("primary_reference")
    if isinstance(primary, dict) and primary.get("reference_id"):
        return str(primary["reference_id"])
    legacy = blueprint.get("legacy_seed_reference")
    if legacy:
        return str(legacy)
    raise ValueError("Blueprint is missing primary reference metadata")


def discover_company_architecture(
    *,
    root: Path,
    brief: dict[str, Any],
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
) -> dict[str, Any]:
    normalized = _normalize_brief(brief)
    _validate_normalized_brief(normalized)

    scored = []
    for family_id in FAMILY_PROFILES:
        score, reasons = _score_family(family_id, normalized)
        scored.append((score, family_id, reasons))
    score, selected_family, reasons = sorted(scored, key=lambda item: (-item[0], item[1]))[0]
    profile = FAMILY_PROFILES[selected_family]
    require_family_activation(
        root,
        family_id=selected_family,
        manifest_path=normalized["constraints"].get("rollout_manifest_file"),
    )
    references = _reference_matches(
        root=root,
        company_cfg=company_cfg,
        skills_cfg=skills_cfg,
        selected_family=selected_family,
        brief=normalized,
        constraints=normalized["constraints"],
    )
    if not references:
        raise ValueError(f"No compatible reference seed available for family '{selected_family}'")
    payload = {
        "schema_version": "1.0",
        "recommendation_id": f"architecture-{normalized['company_id']}",
        "company_name": normalized["company_name"],
        "selected_family": selected_family,
        "family_label": profile["label"],
        "selection_score": score,
        "rationale": {
            "signals": reasons,
            "business_type": normalized["business_type"],
            "delivery_model": normalized["delivery_model"],
            "regulation_level": normalized["regulation_level"],
            "primary_artifacts": normalized["primary_artifacts"],
        },
        "required_control_roles": profile["required_control_roles"],
        "expected_operating_cadence": profile["operating_cadence"],
        "kpi_profile": profile["kpi_profile"],
        "evidence_profile": profile["evidence_profile"],
        "matched_references": references,
        "normalized_brief": normalized,
    }
    validate_payload(root, "architecture-discovery", payload)
    return payload


def validate_blueprint(root: Path, blueprint: dict[str, Any]) -> None:
    validate_payload(root, "blueprint", blueprint)
    for label, value in (
        ("department_id", str(blueprint["source_department_id"])),
        ("owner", str(blueprint["owner"])),
    ):
        if _is_legacy_runtime_identifier(value):
            raise ValueError(f"Blueprint uses legacy runtime identifier for {label}: {value}")
    for role_id in blueprint["agents"]:
        if _is_legacy_runtime_identifier(str(role_id)):
            raise ValueError(f"Blueprint uses legacy runtime identifier for role_id: {role_id}")
    for skill_id in blueprint["skills"]:
        if _is_legacy_runtime_identifier(str(skill_id)):
            raise ValueError(f"Blueprint uses legacy runtime identifier for skill_id: {skill_id}")
    selected_family = str(blueprint.get("selected_family") or blueprint.get("proposed_family") or "").strip()
    operating_loops = [str(item).strip() for item in blueprint.get("operating_loops", []) if str(item).strip()]
    skill_rows = blueprint.get("skill_catalog", {}).get("skills", [])
    if not operating_loops or not isinstance(skill_rows, list):
        return
    template_by_stage, template_loop_id = _validate_operating_loop_templates(
        blueprint=blueprint,
        selected_family=selected_family,
        operating_loops=operating_loops,
    )
    top_level_skill_ids = {str(skill_id) for skill_id in blueprint.get("skills", [])}
    skill_catalog_ids = {
        str(row.get("id", "")).strip()
        for row in skill_rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    if top_level_skill_ids != skill_catalog_ids:
        raise ValueError("Blueprint skills list must match skill_catalog skill ids")
    graph_rows = blueprint.get("skill_graph", {}).get("skills", [])
    if not isinstance(graph_rows, list):
        raise ValueError("Blueprint skill_graph.skills must be a list")
    graph_by_skill = {
        str(row.get("skill_id", "")).strip(): row
        for row in graph_rows
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    gate_rows = blueprint.get("review_gates", [])
    if not isinstance(gate_rows, list):
        raise ValueError("Blueprint review_gates must be a list")
    gate_by_skill = {
        str(row.get("skill_id", "")).strip(): row
        for row in gate_rows
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    tool_gate_rows = blueprint.get("tool_gates", [])
    if not isinstance(tool_gate_rows, list):
        raise ValueError("Blueprint tool_gates must be a list")
    if not tool_gate_rows:
        tool_rows = blueprint.get("tool_catalog", {}).get("tools", [])
        tool_gate_rows = build_company_tool_gates(
            skill_rows if isinstance(skill_rows, list) else [],
            tool_rows if isinstance(tool_rows, list) else [],
        )
    tool_gate_by_skill = {
        str(row.get("skill_id", "")).strip(): row
        for row in tool_gate_rows
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    if set(graph_by_skill) != skill_catalog_ids:
        raise ValueError("Blueprint skill_graph.skills must align with skill_catalog skill ids")
    if set(gate_by_skill) != skill_catalog_ids:
        raise ValueError("Blueprint review_gates must align with skill_catalog skill ids")
    if set(tool_gate_by_skill) != skill_catalog_ids:
        raise ValueError("Blueprint tool_gates must align with skill_catalog skill ids")
    stage_coverage: set[str] = set()
    loop_ids: set[str] = set()
    for row in skill_rows:
        if not isinstance(row, dict):
            continue
        row_selected_family = str(row.get("selected_family", "")).strip()
        if row_selected_family and row_selected_family != selected_family:
            raise ValueError(
                "Blueprint skill selected_family does not match blueprint selected_family: "
                f"{row_selected_family} != {selected_family}"
            )
        row_stage_id = str(row.get("stage_id", "")).strip()
        if row_stage_id and row_stage_id not in operating_loops:
            raise ValueError(
                f"Blueprint skill stage_id '{row_stage_id}' is not part of operating_loops {operating_loops}"
            )
        row_loop_id = str(row.get("loop_id", "")).strip()
        if row_loop_id:
            loop_ids.add(row_loop_id)
        if not row_stage_id:
            raise ValueError(f"Blueprint skill '{row.get('id')}' is missing stage_id")
        if row_stage_id not in template_by_stage:
            raise ValueError(f"Blueprint skill '{row.get('id')}' stage_id '{row_stage_id}' is not covered by operating_loop_templates")
        template = template_by_stage[row_stage_id]
        if row_loop_id != template_loop_id:
            raise ValueError(
                f"Blueprint skill '{row.get('id')}' loop_id '{row_loop_id}' does not match operating loop template loop_id '{template_loop_id}'"
            )
        row_operating_loops = [str(item).strip() for item in row.get("operating_loops", []) if str(item).strip()]
        if row_operating_loops and row_operating_loops != operating_loops:
            raise ValueError(f"Blueprint skill '{row.get('id')}' operating_loops do not match blueprint operating_loops")
        if int(row.get("stage_order", -1)) != int(template["stage_order"]):
            raise ValueError(f"Blueprint skill '{row.get('id')}' stage_order does not match operating loop template")
        if [str(item).strip() for item in row.get("stage_required_artifacts", []) if str(item).strip()] != template["required_artifacts"]:
            raise ValueError(f"Blueprint skill '{row.get('id')}' stage_required_artifacts do not match operating loop template")
        if [str(item).strip() for item in row.get("stage_required_reviews", []) if str(item).strip()] != template["required_reviews"]:
            raise ValueError(f"Blueprint skill '{row.get('id')}' stage_required_reviews do not match operating loop template")
        graph_row = graph_by_skill.get(str(row.get("id", "")).strip())
        gate_row = gate_by_skill.get(str(row.get("id", "")).strip())
        tool_gate_row = tool_gate_by_skill.get(str(row.get("id", "")).strip())
        if not isinstance(graph_row, dict) or not isinstance(gate_row, dict) or not isinstance(tool_gate_row, dict):
            raise ValueError(f"Blueprint skill '{row.get('id')}' is missing aligned skill_graph/review_gates/tool_gates entries")
        for label, aligned_row in (("skill_graph", graph_row), ("review_gates", gate_row)):
            aligned_selected_family = str(aligned_row.get("selected_family", "")).strip()
            if aligned_selected_family != selected_family:
                raise ValueError(
                    f"Blueprint {label} entry for skill '{row.get('id')}' selected_family does not match blueprint selected_family"
                )
            if str(aligned_row.get("loop_id", "")).strip() != template_loop_id:
                raise ValueError(f"Blueprint {label} entry for skill '{row.get('id')}' loop_id does not match operating loop template")
            if str(aligned_row.get("stage_id", "")).strip() != row_stage_id:
                raise ValueError(f"Blueprint {label} entry for skill '{row.get('id')}' stage_id does not match skill_catalog")
            if int(aligned_row.get("stage_order", -1)) != int(template["stage_order"]):
                raise ValueError(f"Blueprint {label} entry for skill '{row.get('id')}' stage_order does not match operating loop template")
            if [str(item).strip() for item in aligned_row.get("stage_required_artifacts", []) if str(item).strip()] != template["required_artifacts"]:
                raise ValueError(f"Blueprint {label} entry for skill '{row.get('id')}' stage_required_artifacts do not match operating loop template")
            if [str(item).strip() for item in aligned_row.get("stage_required_reviews", []) if str(item).strip()] != template["required_reviews"]:
                raise ValueError(f"Blueprint {label} entry for skill '{row.get('id')}' stage_required_reviews do not match operating loop template")
        actual_tool_gate_id = str(row.get("tool_gate_id", "")).strip() or str(tool_gate_row.get("tool_gate_id", "")).strip()
        if str(tool_gate_row.get("tool_gate_id", "")).strip() != actual_tool_gate_id:
            raise ValueError(f"Blueprint tool_gates entry for skill '{row.get('id')}' does not match skill_catalog tool_gate_id")
        expected_tool_policy = tool_policy_from_gate(tool_gate_row)
        raw_tool_policy = row.get("tool_policy", {})
        actual_tool_policy = _normalized_tool_policy(raw_tool_policy, defaults=expected_tool_policy)
        if not isinstance(raw_tool_policy, dict) or not raw_tool_policy:
            actual_tool_policy = expected_tool_policy
        if expected_tool_policy != actual_tool_policy:
            raise ValueError(f"Blueprint skill '{row.get('id')}' tool_policy does not match tool_gates policy")
        aligned_selected_family = str(tool_gate_row.get("selected_family", "")).strip()
        if aligned_selected_family != selected_family:
            raise ValueError(
                f"Blueprint tool_gates entry for skill '{row.get('id')}' selected_family does not match blueprint selected_family"
            )
        if str(tool_gate_row.get("loop_id", "")).strip() != template_loop_id:
            raise ValueError(f"Blueprint tool_gates entry for skill '{row.get('id')}' loop_id does not match operating loop template")
        if str(tool_gate_row.get("stage_id", "")).strip() != row_stage_id:
            raise ValueError(f"Blueprint tool_gates entry for skill '{row.get('id')}' stage_id does not match skill_catalog")
        if int(tool_gate_row.get("stage_order", -1)) != int(template["stage_order"]):
            raise ValueError(f"Blueprint tool_gates entry for skill '{row.get('id')}' stage_order does not match operating loop template")
        if [str(item).strip() for item in tool_gate_row.get("stage_required_artifacts", []) if str(item).strip()] != template["required_artifacts"]:
            raise ValueError(f"Blueprint tool_gates entry for skill '{row.get('id')}' stage_required_artifacts do not match operating loop template")
        if [str(item).strip() for item in tool_gate_row.get("stage_required_reviews", []) if str(item).strip()] != template["required_reviews"]:
            raise ValueError(f"Blueprint tool_gates entry for skill '{row.get('id')}' stage_required_reviews do not match operating loop template")
        stage_coverage.add(row_stage_id)
    missing_loops = sorted(set(operating_loops) - stage_coverage)
    if missing_loops:
        raise ValueError(f"Blueprint skill catalog is missing operating loop coverage for: {', '.join(missing_loops)}")
    if loop_ids != {template_loop_id}:
        raise ValueError(f"Blueprint skill catalog contains conflicting loop_ids: {sorted(loop_ids)}")
    tool_rows = blueprint.get("tool_catalog", {}).get("tools", [])
    binding_rows = blueprint.get("tool_bindings", [])
    readiness_rows = blueprint.get("tool_readiness", [])
    if not isinstance(tool_rows, list):
        raise ValueError("Blueprint tool_catalog.tools must be a list")
    if not isinstance(binding_rows, list):
        raise ValueError("Blueprint tool_bindings must be a list")
    if not isinstance(readiness_rows, list):
        raise ValueError("Blueprint tool_readiness must be a list")
    tool_ids = {
        str(row.get("id", "")).strip()
        for row in tool_rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    tool_by_id = {
        str(row.get("id", "")).strip(): row
        for row in tool_rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    binding_tool_ids = {
        str(row.get("tool_id", "")).strip()
        for row in binding_rows
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    readiness_tool_ids = {
        str(row.get("tool_id", "")).strip()
        for row in readiness_rows
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    if tool_ids != binding_tool_ids:
        raise ValueError("Blueprint tool_bindings must align with tool_catalog tool ids")
    if tool_ids != readiness_tool_ids:
        raise ValueError("Blueprint tool_readiness must align with tool_catalog tool ids")
    for row in tool_gate_rows:
        if not isinstance(row, dict):
            continue
        skill_id = str(row.get("skill_id", "")).strip()
        row_selected_family = str(row.get("selected_family", "")).strip()
        if row_selected_family != selected_family:
            raise ValueError(f"Blueprint tool_gates entry for skill '{skill_id}' selected_family does not match blueprint selected_family")
        for key in ("allowed_tool_ids", "preferred_tool_ids", "required_tool_ids", "prohibited_tool_ids"):
            for tool_id in [str(item).strip() for item in row.get(key, []) if str(item).strip()]:
                tool_row = tool_by_id.get(tool_id)
                if not isinstance(tool_row, dict):
                    raise ValueError(f"Blueprint tool_gates entry for skill '{skill_id}' references unknown tool_id '{tool_id}'")
                if str(tool_row.get("selected_family", "")).strip() != selected_family:
                    raise ValueError(f"Blueprint tool_gates entry for skill '{skill_id}' references tool '{tool_id}' from another family")
    for row in tool_rows:
        if not isinstance(row, dict):
            continue
        tool_id = str(row.get("id", "")).strip()
        row_selected_family = str(row.get("selected_family", "")).strip()
        if row_selected_family != selected_family:
            raise ValueError(
                f"Blueprint tool '{tool_id}' selected_family does not match blueprint selected_family"
            )
        if str(row.get("readiness", "")).strip() == "ready" and _catalog_missing_requirements(row):
            raise ValueError(f"Blueprint tool '{tool_id}' cannot be ready while missing_requirements is non-empty")
    for label, aligned_rows, state_key, satisfied_state in (
        ("tool_bindings", binding_rows, "binding_state", "bound"),
        ("tool_readiness", readiness_rows, "status", "ready"),
    ):
        for row in aligned_rows:
            if not isinstance(row, dict):
                continue
            tool_id = str(row.get("tool_id", "")).strip()
            tool_row = tool_by_id.get(tool_id)
            if not isinstance(tool_row, dict):
                raise ValueError(f"Blueprint {label} entry references unknown tool_id '{tool_id}'")
            row_selected_family = str(row.get("selected_family", "")).strip()
            tool_selected_family = str(tool_row.get("selected_family", "")).strip()
            if row_selected_family != selected_family or row_selected_family != tool_selected_family:
                raise ValueError(
                    f"Blueprint {label} entry for tool '{tool_id}' selected_family does not match blueprint/tool catalog"
                )
            if str(row.get(state_key, "")).strip() == satisfied_state and _catalog_missing_requirements(row):
                raise ValueError(
                    f"Blueprint {label} entry for tool '{tool_id}' cannot be {satisfied_state} while missing_requirements is non-empty"
                )


def _generated_skill_rows(
    *,
    company_id: str,
    department_id: str,
    selected_family: str,
    source_skill_rows: list[dict[str, Any]],
    agent_id_map: dict[str, str],
    generated_at_utc: str,
    strategy_payload: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    generated_rows: list[dict[str, Any]] = []
    skill_id_map: dict[str, str] = {}
    operating_loops = list(FAMILY_PROFILES[selected_family]["operating_loops"])
    loop_id = _generated_loop_id(company_id, selected_family)
    strategy = str(strategy_payload.get("strategy", DEFAULT_SKILL_STRATEGY)).strip() or DEFAULT_SKILL_STRATEGY
    source_type = str(strategy_payload.get("source_type", DEFAULT_SKILL_SOURCE_TYPE)).strip() or DEFAULT_SKILL_SOURCE_TYPE
    source_id = str(strategy_payload.get("source_id", company_id)).strip() or company_id
    strategy_rationale = [
        str(item).strip()
        for item in strategy_payload.get("strategy_rationale", [])
        if str(item).strip()
    ]
    strategy_inputs = strategy_payload.get("strategy_inputs", {})
    if not isinstance(strategy_inputs, dict):
        strategy_inputs = {}
    for row in source_skill_rows:
        source_skill_id = str(row["id"])
        generated_skill_id = _generated_identifier(company_id, source_skill_id)
        skill_id_map[source_skill_id] = generated_skill_id
        stage_order, stage_template = _resolve_stage_template(selected_family, str(row["phase"]))
        generated_rows.append(
            {
                "id": generated_skill_id,
                "source_skill_id": source_skill_id,
                "department": department_id,
                "phase": row["phase"],
                "selected_family": selected_family,
                "operating_loops": operating_loops,
                "loop_id": loop_id,
                "stage_id": stage_template["stage_id"],
                "stage_order": stage_order,
                "stage_required_artifacts": list(stage_template["required_artifacts"]),
                "stage_required_reviews": list(stage_template["required_reviews"]),
                "summary": row["summary"],
                "command": f"/{generated_skill_id}",
                "default_agents": [agent_id_map[agent] for agent in row["default_agents"]],
                "handoff_chain": [agent_id_map[agent] for agent in row["handoff_chain"]],
                "escalation_path": [agent_id_map[agent] for agent in row["escalation_path"]],
                "acceptance_checks": list(row["acceptance_checks"]),
                "output": list(row["output"]),
                **build_catalog_contract_fields(
                    company_id=company_id,
                    selected_family=selected_family,
                    strategy=strategy,
                    source_type=source_type,
                    source_id=source_id,
                    readiness=DEFAULT_SKILL_READINESS,
                    validation_status=DEFAULT_SKILL_VALIDATION_STATUS,
                    validated_at_utc=generated_at_utc,
                    builder="company_builder._generated_skill_rows",
                    extra_provenance={
                        "source_skill_id": source_skill_id,
                        "department_id": department_id,
                        "strategy_rationale": list(strategy_rationale),
                        "strategy_inputs": dict(strategy_inputs),
                    },
                ),
            }
        )
    return generated_rows, skill_id_map


def _generated_agent_docs_payload(role_charters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs = []
    for charter in role_charters:
        docs.append(
            {
                "agent_id": charter["role_id"],
                "source_role_id": charter["source_role_id"],
                "body": "\n".join(
                    [
                        "---",
                        "model: sonnet",
                        f"source_role_id: {charter['source_role_id']}",
                        "---",
                        "",
                        f"Role: {charter['display_name']}",
                        f"Charter: {charter['charter']}",
                        f"Decision Scope: {charter['decision_scope']}",
                        f"Primary KPIs: {', '.join(charter['primary_kpis'])}",
                    ]
                ),
            }
        )
    return docs


def _generated_skill_docs_payload(skill_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs = []
    for row in skill_rows:
        frontmatter = yaml.safe_dump(
            {
                "id": row["id"],
                "department": row["department"],
                "phase": row["phase"],
                "selected_family": row["selected_family"],
                "loop_id": row["loop_id"],
                "stage_id": row["stage_id"],
                "stage_order": row["stage_order"],
                "summary": row["summary"],
                "source_skill_id": row["source_skill_id"],
                "strategy": row["strategy"],
                "source_type": row["source_type"],
                "source_id": row["source_id"],
                "readiness": row["readiness"],
                "validation_status": row["validation_status"],
                "last_validated_at": row["last_validated_at"],
                "tool_gate_id": row.get("tool_gate_id", ""),
                "tool_policy": row.get("tool_policy", {}),
            },
            allow_unicode=True,
            sort_keys=False,
        ).strip()
        docs.append(
            {
                "skill_id": row["id"],
                "body": "\n".join(
                    [
                        "---",
                        frontmatter,
                        "---",
                        "",
                        "Operate this generated company workflow using the attached runtime metadata.",
                        f"Stage Required Artifacts: {', '.join(row['stage_required_artifacts'])}",
                        f"Stage Required Reviews: {', '.join(row['stage_required_reviews'])}",
                        f"Tool Gate: {row.get('tool_gate_id', '-')}",
                        f"Acceptance Checks: {', '.join(row['acceptance_checks'])}",
                        f"Expected Outputs: {', '.join(row['output'])}",
                    ]
                ),
            }
        )
    return docs


def build_company_blueprint(
    *,
    root: Path,
    brief: dict[str, Any],
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    discovery: dict[str, Any] | None = None,
) -> dict[str, Any]:
    recommendation = discovery or discover_company_architecture(
        root=root,
        brief=brief,
        company_cfg=company_cfg,
        skills_cfg=skills_cfg,
    )
    normalized = recommendation["normalized_brief"]
    family_id = recommendation["selected_family"]
    require_family_activation(
        root,
        family_id=family_id,
        manifest_path=normalized.get("constraints", {}).get("rollout_manifest_file"),
    )
    references = recommendation["matched_references"]
    primary_reference = _primary_reference_payload(references)
    source_department, source_skill_rows = _resolve_reference_runtime_seed(
        references[0],
        company_cfg=company_cfg,
        skills_cfg=skills_cfg,
    )
    source_department_id = str(source_department["id"])

    company_id = normalized["company_id"]
    company_name = normalized["company_name"]
    profile = FAMILY_PROFILES[family_id]
    generated_department_id = _generated_department_id(company_id, family_id)
    generated_at_utc = _utc_now_iso()
    skill_strategy = skill_strategy_decision(
        brief=normalized,
        matched_references=references,
        selected_family=family_id,
    )

    source_agents = list(source_department.get("agents", []))
    source_owner = str(source_department.get("owner", "")).strip()
    if source_owner and source_owner not in source_agents:
        source_agents.insert(0, source_owner)
    for row in source_skill_rows:
        for key in ("default_agents", "handoff_chain", "escalation_path"):
            for agent in row[key]:
                if agent not in source_agents:
                    source_agents.append(agent)

    agent_id_map = {agent_id: _generated_identifier(company_id, agent_id) for agent_id in source_agents}
    generated_skill_rows, skill_id_map = _generated_skill_rows(
        company_id=company_id,
        department_id=generated_department_id,
        selected_family=family_id,
        source_skill_rows=source_skill_rows,
        agent_id_map=agent_id_map,
        generated_at_utc=generated_at_utc,
        strategy_payload=skill_strategy,
    )
    generated_tool_rows = build_family_tool_catalog(
        company_id=company_id,
        family_id=family_id,
        brief=normalized,
        generated_at_utc=generated_at_utc,
    )
    generated_tool_bindings = default_tool_bindings(generated_tool_rows)
    generated_tool_readiness = default_tool_readiness(generated_tool_rows)
    generated_tool_gates = build_company_tool_gates(generated_skill_rows, generated_tool_rows)
    tool_gate_by_skill = {
        str(row.get("skill_id", "")).strip(): row
        for row in generated_tool_gates
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    for row in generated_skill_rows:
        gate_row = tool_gate_by_skill.get(str(row.get("id", "")).strip(), {})
        row["tool_gate_id"] = str(gate_row.get("tool_gate_id", "")).strip()
        row["tool_policy"] = tool_policy_from_gate(gate_row)
    operating_loop_templates = _operating_loop_templates(company_id=company_id, family_id=family_id)

    owner = agent_id_map[source_owner]
    role_charters = []
    for source_agent in source_agents:
        generated_agent = agent_id_map[source_agent]
        role_charters.append(
            {
                "role_id": generated_agent,
                "source_role_id": source_agent,
                "display_name": _display_name(generated_agent),
                "department_id": generated_department_id,
                "charter": f"Operate the {family_id} workflow for {company_name}.",
                "decision_scope": "department_governance" if generated_agent == owner else "workflow_delivery",
                "primary_kpis": profile["kpi_profile"]["leading_indicators"],
            }
        )

    blueprint = {
        "schema_version": "1.0",
        "blueprint_id": f"blueprint-{company_id}-v1",
        "company_id": company_id,
        "company_name": company_name,
        "selected_family": family_id,
        "proposed_family": family_id,
        "source_department_id": generated_department_id,
        "reference_source_department_id": source_department_id,
        "primary_reference": primary_reference,
        "owner": owner,
        "agents": [agent_id_map[agent] for agent in source_agents],
        "skills": [row["id"] for row in generated_skill_rows],
        "matched_references": references,
        "reference_mappings": {
            "source_department_id": source_department_id,
            "agent_id_map": agent_id_map,
            "skill_id_map": skill_id_map,
        },
        "architecture_rationale": recommendation["rationale"],
        "org_graph": {
            "company_node": {"id": company_id, "type": "company"},
            "departments": [
                {
                    "department_id": generated_department_id,
                    "name": f"{company_name} {_display_name(FAMILY_SUFFIXES[family_id])}",
                    "owner": owner,
                    "agents": [agent_id_map[agent] for agent in source_agents],
                }
            ],
            "reporting_lines": [
                {"from": agent_id_map[agent], "to": owner}
                for agent in source_agents
                if agent_id_map[agent] != owner
            ],
        },
        "role_charters": role_charters,
        "skill_graph": {
            "skills": [
                {
                    "skill_id": row["id"],
                    "phase": row["phase"],
                    "selected_family": row["selected_family"],
                    "loop_id": row["loop_id"],
                    "stage_id": row["stage_id"],
                    "stage_order": row["stage_order"],
                    "stage_required_artifacts": row["stage_required_artifacts"],
                    "stage_required_reviews": row["stage_required_reviews"],
                    "handoff_chain": row["handoff_chain"],
                    "acceptance_checks": row["acceptance_checks"],
                    "output": row["output"],
                }
                for row in generated_skill_rows
            ],
            "handoff_edges": [
                {
                    "skill_id": row["id"],
                    "from": src,
                    "to": dst,
                }
                for row in generated_skill_rows
                for src, dst in zip(row["handoff_chain"], row["handoff_chain"][1:])
            ],
        },
        "operating_cadence": recommendation["expected_operating_cadence"],
        "operating_loops": profile["operating_loops"],
        "operating_loop_templates": operating_loop_templates,
        "kpi_model": profile["kpi_profile"],
        "evidence_contract": recommendation["evidence_profile"],
        "policy_constraints": profile["policy_constraints"],
        "decision_rights": {
            "org_owner": owner,
            "budget_owner": agent_id_map.get("operations-producer", owner),
            "evidence_owner": agent_id_map.get("workflow-auditor", owner),
            "escalation_path": generated_skill_rows[0]["escalation_path"],
        },
        "review_gates": [
            {
                "skill_id": row["id"],
                "phase": row["phase"],
                "selected_family": row["selected_family"],
                "loop_id": row["loop_id"],
                "stage_id": row["stage_id"],
                "stage_order": row["stage_order"],
                "stage_required_artifacts": row["stage_required_artifacts"],
                "stage_required_reviews": row["stage_required_reviews"],
                "required_checks": row["acceptance_checks"],
                "required_outputs": row["output"],
            }
            for row in generated_skill_rows
        ],
        "tool_gates": generated_tool_gates,
        "instance_defaults": {
            "storage_layout": {
                "logs": "logs/session-logs",
                "transcripts": "runs/session-transcripts",
                "outputs": "artifacts/session-outputs",
                "active_session": "runs/session-state/active.md",
                "active_org_version": "active-org-version.json",
                "skill_catalog": "org-versions/v1/skill-catalog.json",
                "tool_catalog": "org-versions/v1/tool-catalog.json",
                "tool_gates": "org-versions/v1/tool-gates.json",
                "tool_bindings": "runtime/tool-bindings.json",
                "tool_readiness": "runtime/tool-readiness.json",
            },
            "memory_layers": list(INSTANCE_SKELETON_DIRS[-4:]),
            "org_version_id": "v1",
        },
        "skill_catalog": {"skills": generated_skill_rows},
        "tool_catalog": {"tools": generated_tool_rows},
        "tool_bindings": generated_tool_bindings,
        "tool_readiness": generated_tool_readiness,
        "brief": normalized,
        "generated_definitions": {
            "agents": _generated_agent_docs_payload(role_charters),
            "skills": _generated_skill_docs_payload(generated_skill_rows),
        },
    }
    blueprint = ensure_blueprint_company_operator(blueprint)
    validate_blueprint(root, blueprint)
    return blueprint


def _write_generated_definitions(company_root: Path, blueprint: dict[str, Any]) -> None:
    generated = blueprint.get("generated_definitions", {})
    for agent_doc in generated.get("agents", []):
        path = company_root / "generated" / "agents" / f"{agent_doc['agent_id']}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(agent_doc["body"].strip() + "\n", encoding="utf-8")
    for skill_doc in generated.get("skills", []):
        path = company_root / "generated" / "skills" / skill_doc["skill_id"] / "SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(skill_doc["body"].strip() + "\n", encoding="utf-8")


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


def _validate_instantiable_blueprint(root: Path, blueprint: dict[str, Any], *, staging_parent: Path) -> None:
    skill_catalog = blueprint.get("skill_catalog", {"skills": []})
    if not isinstance(skill_catalog, dict):
        skill_catalog = {"skills": []}
    departments, agents, escalation_path = _runtime_departments(blueprint, skill_catalog)
    company_cfg = {
        "company": {
            "name": blueprint.get("company_name", "Generated Company"),
            "mode": "instance-generated",
            "company_id": blueprint.get("company_id"),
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
    staging_root = _create_validation_staging_root(
        staging_parent,
        prefix=".opentower-blueprint-validate-",
    )
    try:
        _write_generated_definitions(staging_root, blueprint)
        try:
            validate_repository_integrity(
                root,
                company_cfg,
                skill_catalog,
                extra_definition_roots=[staging_root / "generated"],
                enforce_department_minimums=False,
            )
        except ConfigError as exc:
            raise ValueError(f"Invalid blueprint runtime: {exc}") from exc
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)


def _rebase_generated_company_ids(value: Any, *, original_company_id: str, new_company_id: str) -> Any:
    if isinstance(value, dict):
        return {
            key: _rebase_generated_company_ids(item, original_company_id=original_company_id, new_company_id=new_company_id)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _rebase_generated_company_ids(item, original_company_id=original_company_id, new_company_id=new_company_id)
            for item in value
        ]
    if isinstance(value, str):
        if value == original_company_id:
            return new_company_id
        return value.replace(f"{original_company_id}-", f"{new_company_id}-")
    return value


def instantiate_company_from_blueprint(
    *,
    root: Path,
    blueprint: dict[str, Any],
    output_root: Path | None = None,
    company_id: str | None = None,
) -> Path:
    from .migration_adapter import _backfill_tooling_governance

    validate_blueprint(root, blueprint)
    original_company_id = str(blueprint["company_id"])
    final_company_id = ensure_safe_path_component(company_id or original_company_id, label="company_id")
    normalized_blueprint = (
        _rebase_generated_company_ids(
            blueprint,
            original_company_id=original_company_id,
            new_company_id=final_company_id,
        )
        if final_company_id != original_company_id
        else dict(blueprint)
    )
    normalized_blueprint["company_id"] = final_company_id
    normalized_blueprint = ensure_blueprint_company_operator(normalized_blueprint)
    normalized_skill_catalog = (
        dict(normalized_blueprint.get("skill_catalog", {}))
        if isinstance(normalized_blueprint.get("skill_catalog", {}), dict)
        else {"skills": []}
    )
    normalized_blueprint, normalized_skill_catalog, normalized_tooling = _backfill_tooling_governance(
        blueprint=normalized_blueprint,
        skills_cfg=normalized_skill_catalog,
        tooling={
            "tool_catalog": dict(normalized_blueprint.get("tool_catalog", {}))
            if isinstance(normalized_blueprint.get("tool_catalog", {}), dict)
            else {"tools": []},
            "tool_gates": list(normalized_blueprint.get("tool_gates", []))
            if isinstance(normalized_blueprint.get("tool_gates", []), list)
            else [],
            "tool_bindings": list(normalized_blueprint.get("tool_bindings", []))
            if isinstance(normalized_blueprint.get("tool_bindings", []), list)
            else [],
            "tool_readiness": list(normalized_blueprint.get("tool_readiness", []))
            if isinstance(normalized_blueprint.get("tool_readiness", []), list)
            else [],
        },
    )
    normalized_blueprint["skill_catalog"] = normalized_skill_catalog
    normalized_blueprint["tool_gates"] = (
        list(normalized_tooling.get("tool_gates", []))
        if isinstance(normalized_tooling.get("tool_gates", []), list)
        else []
    )
    validate_blueprint(root, normalized_blueprint)
    company_root_parent = output_root or (root / "production" / "companies")
    _validate_instantiable_blueprint(root, normalized_blueprint, staging_parent=company_root_parent)

    company_root = company_root_parent / final_company_id
    if company_root.exists():
        if not company_root.is_dir():
            raise ValueError(f"Instance root path already exists and is not a directory: {company_root.as_posix()}")
        if any(company_root.iterdir()):
            raise ValueError(f"Instance root already exists and is not empty: {company_root.as_posix()}")
    else:
        company_root.mkdir(parents=True, exist_ok=True)

    for rel_dir in INSTANCE_SKELETON_DIRS:
        (company_root / rel_dir).mkdir(parents=True, exist_ok=True)
    instantiated_at_utc = _utc_now_iso()
    resolved_tool_catalog, resolved_tool_bindings, resolved_tool_readiness = materialize_tool_runtime(
        normalized_blueprint.get("tool_catalog", {}).get("tools", []),
        repo_root=root,
        company_root=company_root,
        validated_at_utc=instantiated_at_utc,
    )

    org_version_payload = {
        "org_version_id": "v1",
        "company_id": final_company_id,
        "selected_family": normalized_blueprint["selected_family"],
        "status": "active",
        "effective_at_utc": instantiated_at_utc,
        "blueprint_snapshot": "org-versions/v1/blueprint.json",
    }
    lifecycle_payload = {
        "company_id": final_company_id,
        "status": "active",
        "created_at_utc": instantiated_at_utc,
        "last_transition": "instantiate_company",
        "selected_family": normalized_blueprint["selected_family"],
        "source_reference_id": _primary_reference_id(normalized_blueprint),
    }
    instance_payload = {
        "company_id": final_company_id,
        "company_name": normalized_blueprint["company_name"],
        "selected_family": normalized_blueprint["selected_family"],
        "instance_root": company_root.resolve().as_posix(),
        "active_org_version_id": "v1",
        "lifecycle_state": "active",
        "created_at_utc": instantiated_at_utc,
    }
    validate_payload(root, "instance", instance_payload)
    _write_json(company_root / "instance.json", instance_payload)
    _write_json(company_root / "blueprint.json", normalized_blueprint)
    _write_json(company_root / "active-org-version.json", org_version_payload)
    _write_json(company_root / "lifecycle.json", lifecycle_payload)
    _write_json(company_root / "org-versions" / "v1" / "blueprint.json", normalized_blueprint)
    _write_json(company_root / "org-versions" / "v1" / "skill-catalog.json", normalized_blueprint["skill_catalog"])
    _write_json(company_root / "org-versions" / "v1" / "tool-catalog.json", {"tools": resolved_tool_catalog})
    _write_json(company_root / "org-versions" / "v1" / "tool-gates.json", {"tool_gates": normalized_blueprint.get("tool_gates", [])})
    _write_json(company_root / "org-versions" / "v1" / "tool-bindings.json", {"tool_bindings": resolved_tool_bindings})
    _write_json(company_root / "org-versions" / "v1" / "tool-readiness.json", {"tool_readiness": resolved_tool_readiness})
    _write_json(company_root / "compatibility" / "skill-catalog.json", normalized_blueprint["skill_catalog"])
    _write_json(company_root / "compatibility" / "tool-catalog.json", {"tools": resolved_tool_catalog})
    _write_json(company_root / "compatibility" / "tool-gates.json", {"tool_gates": normalized_blueprint.get("tool_gates", [])})
    _write_json(company_root / "runtime" / "tool-bindings.json", {"tool_bindings": resolved_tool_bindings})
    _write_json(company_root / "runtime" / "tool-readiness.json", {"tool_readiness": resolved_tool_readiness})
    _write_json(
        company_root / "compatibility" / "reference-match.json",
        {
            "matched_references": normalized_blueprint.get("matched_references", []),
            "primary_reference": normalized_blueprint.get("primary_reference"),
            "legacy_seed_reference": normalized_blueprint.get("legacy_seed_reference"),
        },
    )
    _write_generated_definitions(company_root, normalized_blueprint)
    _write_generated_tool_definition_files(
        company_root,
        tool_rows=resolved_tool_catalog,
        binding_rows=resolved_tool_bindings,
        readiness_rows=resolved_tool_readiness,
        org_version_id="v1",
    )
    return company_root
