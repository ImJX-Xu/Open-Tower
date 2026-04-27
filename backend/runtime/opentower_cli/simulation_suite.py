from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable

from .anthropic_client import AnthropicMessageResponse
from .collaboration_kernel import (
    budget_report,
    list_incidents,
    load_or_init_kernel,
    register_artifact,
    retrieve_memory_entries,
    review_run_outcome,
    update_budget_definition,
    upsert_authoritative_record,
    write_memory_entry,
)
from .company_builder import build_company_blueprint, instantiate_company_from_blueprint
from .config_loader import load_company_config, load_skills_catalog, validate_repository_integrity
from .engine import dispatch
from .migration_adapter import load_materialized_company_runtime
from .path_compat import path_from_user_input
from .rollout_control import (
    DEFAULT_REQUIRED_SIMULATION_SUITE_ID,
    current_fixture_metadata,
    record_simulation_suite,
    seed_rollout_manifest,
)
from .runtime_layout import instance_runtime_layout
from .tool_broker import ToolBrokerBlockedError
from .tool_catalog import FAMILY_TOOL_SEED_IDS, TOOL_SEED_LIBRARY
from .workflow_executor import execute_workflow


SIMULATION_CASES = [
    "conflict_escalation",
    "budget_exhaustion",
    "local_tool_search_hit",
    "online_tool_discovery_hit",
    "tool_readiness_missing_credentials",
    "budget_exhaustion_under_tool_execution",
    "evidence_missing_after_tool_run",
    "stale_memory_retrieval",
    "unsupported_claims",
    "missing_multimodal_artifacts",
]
FAMILY_BRIEFS = {
    "interactive_product_studio": {
        "company_name": "Simulation Product Forge",
        "business_type": "product",
        "delivery_model": "platform",
        "regulation_level": "medium",
        "primary_artifacts": ["spec", "telemetry", "prototype"],
    },
    "regulated_analysis_risk": {
        "company_name": "Simulation Risk Forge",
        "business_type": "regulated",
        "delivery_model": "regulated_analysis",
        "regulation_level": "high",
        "primary_artifacts": ["risk_report", "model", "execution_plan"],
    },
    "narrative_content_studio": {
        "company_name": "Simulation Story Forge",
        "business_type": "content",
        "delivery_model": "studio",
        "regulation_level": "medium",
        "primary_artifacts": ["script", "shot_list", "release_cut"],
    },
    "project_delivery_firm": {
        "company_name": "Simulation Delivery Forge",
        "business_type": "delivery",
        "delivery_model": "project",
        "regulation_level": "medium",
        "primary_artifacts": ["proposal", "plan", "acceptance_report"],
    },
    "operations_heavy_operator": {
        "company_name": "Simulation Ops Forge",
        "business_type": "operations",
        "delivery_model": "operations",
        "regulation_level": "medium",
        "primary_artifacts": ["runbook", "dashboard", "incident_log"],
    },
}
SYNTHETIC_REFERENCE_BASE = {
    "project_delivery_firm": "game",
    "operations_heavy_operator": "finance",
}


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _sanitize_token(value: str) -> str:
    return "".join(char if char.isalnum() else "-" for char in value).strip("-").lower()


def _simulation_report_root(root: Path, manifest_path: str | Path | None) -> Path:
    if manifest_path is None:
        return root / "production" / "rollout-control"
    return path_from_user_input(manifest_path, root=root).resolve().parent


def _suite_run_id(root: Path, family_id: str) -> str:
    fixture_metadata = current_fixture_metadata(root)
    return (
        f"{family_id}-{DEFAULT_REQUIRED_SIMULATION_SUITE_ID}-"
        f"{_sanitize_token(fixture_metadata['fixture_set_id'])}-"
        f"{_sanitize_token(fixture_metadata['fixture_version'])}"
    )


def _simulation_workspace(root: Path, family_id: str, manifest_path: str | Path | None) -> Path:
    return _simulation_report_root(root, manifest_path) / "simulation-workspaces" / family_id / _suite_run_id(root, family_id)


def _cleanup_workspace(workspace: Path) -> str | None:
    if not workspace.exists():
        return None
    try:
        shutil.rmtree(workspace)
    except OSError as exc:
        time.sleep(0.1)
        shutil.rmtree(workspace, ignore_errors=True)
        if workspace.exists():
            return f"{exc.__class__.__name__}: {exc}"
    if workspace.exists():
        return f"cleanup_incomplete:{workspace.as_posix()}"
    return None


def _fake_client() -> Any:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(
            self,
            *,
            system: str,
            user_text: str,
            model: str | None = None,
            max_tokens: int = 1400,
            temperature: float = 0.2,
        ):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nsimulation turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 50, "output_tokens": 25},
                raw={},
            )

    return FakeClient()


def _rename_identifier(base_department_id: str, source_department_id: str, identifier: str) -> str:
    if identifier.startswith(f"{base_department_id}-"):
        return identifier.replace(f"{base_department_id}-", f"{source_department_id}-", 1)
    return f"{source_department_id}-{identifier}"


def _build_external_reference_package(
    *,
    root: Path,
    family_id: str,
    source_department_id: str,
) -> dict[str, Any]:
    base_department_id = SYNTHETIC_REFERENCE_BASE[family_id]
    company = load_company_config(root)
    skills_cfg = load_skills_catalog(root)
    fixture_metadata = current_fixture_metadata(root)
    department = next(
        row for row in company.get("departments", [])
        if isinstance(row, dict) and row.get("id") == base_department_id
    )
    skill_rows = [
        row for row in skills_cfg.get("skills", [])
        if isinstance(row, dict) and row.get("department") == base_department_id
    ]
    department_snapshot = {
        "id": source_department_id,
        "name": f"Simulation {source_department_id.replace('-', ' ').title()}",
        "owner": _rename_identifier(base_department_id, source_department_id, str(department.get("owner", ""))),
        "agents": [
            _rename_identifier(base_department_id, source_department_id, str(agent))
            for agent in department.get("agents", [])
        ],
    }
    synthetic_skills = []
    for row in skill_rows:
        synthetic_skills.append(
            {
                "id": _rename_identifier(base_department_id, source_department_id, str(row.get("id", ""))),
                "department": source_department_id,
                "phase": row.get("phase"),
                "summary": row.get("summary"),
                "command": f"/{_rename_identifier(base_department_id, source_department_id, str(row.get('id', '')))}",
                "default_agents": [
                    _rename_identifier(base_department_id, source_department_id, str(agent))
                    for agent in row.get("default_agents", [])
                ],
                "handoff_chain": [
                    _rename_identifier(base_department_id, source_department_id, str(agent))
                    for agent in row.get("handoff_chain", [])
                ],
                "escalation_path": [
                    _rename_identifier(base_department_id, source_department_id, str(agent))
                    for agent in row.get("escalation_path", [])
                ],
                "acceptance_checks": list(row.get("acceptance_checks", [])),
                "output": list(row.get("output", [])),
            }
        )
    return {
        "reference_id": f"{family_id}-simulation-reference",
        "reference_level": "promoted_reference",
        "source_family": family_id,
        "source_company_id": f"{family_id}-simulation-seed",
        "source_department_id": source_department_id,
        "source_department_name": department_snapshot["name"],
        "proposed_family": family_id,
        "match_score": 9.0,
        "evidence_summary": {
            "reference_level": "promoted_reference",
            "source_kind": "simulation_seed",
            "source_family": family_id,
            "completed_cycle_count": 3,
            "observed_cycle_count": 3,
            "distinct_objective_or_scenario_classes": ["simulation"],
            "evidence_completion_rate": 1.0,
            "quality_pass_rate": 1.0,
            "open_blocking_incident_ids": [],
            "summary": "Synthetic simulation seed for rollout coverage.",
        },
        "kpi_outcomes": {
            "confidence": 1.0,
            "throughput": 3.0,
            "evidence_completion_rate": 1.0,
            "quality_pass_rate": 1.0,
            "handoff_quality": 1.0,
            "matched_run_count": 3,
            "source_run_ids": [],
        },
        "reusable_traits": [f"Synthetic rollout seed for {family_id}."],
        "applicability_boundaries": [f"Use for {family_id} simulation only."],
        "promotion_decision": {
            "target_level": "promoted_reference",
            "status": "approved",
            "evaluated_at_utc": fixture_metadata["fixture_version"],
            "thresholds": {
                "completed_cycles": {"required": 3, "actual": 3, "met": True},
                "distinct_objective_or_scenario_classes": {
                    "required": 2,
                    "actual": 2,
                    "classes": ["simulation", family_id],
                    "met": True,
                },
                "evidence_completion_rate": {"required": 0.9, "actual": 1.0, "met": True},
                "unresolved_p1_governance_or_safety_incident": {
                    "required": 0,
                    "actual": 0,
                    "incident_ids": [],
                    "met": True,
                },
                "human_signoff": {"required": True, "actual": True, "met": True},
            },
            "signoff": {"reviewer": "simulation-suite", "rationale": "Synthetic reference package for rollout simulation."},
        },
        "provenance": {"source": "simulation_suite", "repo_root": root.as_posix()},
        "department_snapshot": department_snapshot,
        "skill_catalog": {"skills": synthetic_skills},
        "owner": department_snapshot["owner"],
        "agents": department_snapshot["agents"],
    }


def _family_brief(
    *,
    root: Path,
    family_id: str,
    workspace: Path,
    rollout_manifest: Path,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    brief = dict(FAMILY_BRIEFS[family_id])
    brief["constraints"] = {"rollout_manifest_file": rollout_manifest.as_posix()}
    if isinstance(overrides, dict):
        extra_constraints = overrides.get("constraints", {})
        if isinstance(extra_constraints, dict):
            brief["constraints"] = {**brief["constraints"], **extra_constraints}
        for key, value in overrides.items():
            if key == "constraints":
                continue
            brief[key] = value
    return brief


def _create_instance(
    *,
    root: Path,
    family_id: str,
    workspace: Path,
    brief_overrides: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    rollout_manifest = workspace / "simulation-rollout.json"
    seed_rollout_manifest(root, manifest_path=rollout_manifest, default_active=True)
    company_cfg = load_company_config(root)
    skills_cfg = load_skills_catalog(root)
    validate_repository_integrity(root, company_cfg, skills_cfg)
    blueprint = build_company_blueprint(
        root=root,
        brief=_family_brief(
            root=root,
            family_id=family_id,
            workspace=workspace,
            rollout_manifest=rollout_manifest,
            overrides=brief_overrides,
        ),
        company_cfg=company_cfg,
        skills_cfg=skills_cfg,
    )
    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=workspace / "companies",
        company_id=f"simulation-{family_id}",
    )
    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    return instance_root, instance_company, instance_skills


def _tool_case_family(
    family_id: str,
    *,
    require_remote: bool = False,
    require_credential: bool = False,
) -> str:
    seed_ids = FAMILY_TOOL_SEED_IDS.get(family_id, [])
    if require_remote:
        has_remote = any(
            "network_access" in TOOL_SEED_LIBRARY.get(seed_id, {}).get("required_runtime", [])
            for seed_id in seed_ids
        )
        if not has_remote:
            return "regulated_analysis_risk"
    if require_credential:
        has_credential = any(
            TOOL_SEED_LIBRARY.get(seed_id, {}).get("required_credentials", [])
            for seed_id in seed_ids
        )
        if not has_credential:
            return "regulated_analysis_risk"
    return family_id


def _prepare_reviewable_run(
    *,
    root: Path,
    workspace: Path,
    instance_root: Path,
    instance_company: dict[str, Any],
    instance_skills: dict[str, Any],
) -> tuple[dict[str, Any], str, list[str]]:
    workspace.mkdir(parents=True, exist_ok=True)
    skill_cfg = next(row for row in instance_skills["skills"] if isinstance(row, dict))
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="simulation-reviewable-run",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="simulation-reviewable-run",
        run_id=dispatch_result.run_id,
        client=_fake_client(),
        runtime_layout=layout,
    )
    ctx = load_or_init_kernel(layout, instance_company)
    evidence_ids: list[str] = []
    for evidence_key in skill_cfg.get("stage_required_artifacts", []):
        evidence_path = workspace / f"{dispatch_result.run_id}-{evidence_key}.md"
        evidence_path.write_text(f"{evidence_key}\n", encoding="utf-8")
        artifact = register_artifact(
            ctx,
            artifact_type="document",
            storage_path=evidence_path,
            lineage={"run_id": dispatch_result.run_id, "kind": "simulation-evidence", "evidence_key": evidence_key},
            actor=ctx.owner_role,
        )
        evidence_ids.append(artifact["artifact_id"])
    return skill_cfg, dispatch_result.run_id, evidence_ids


def _case_conflict_escalation(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    instance_root, instance_company, _instance_skills = _create_instance(root=root, family_id=family_id, workspace=workspace / "conflict")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    upsert_authoritative_record(
        ctx,
        record_type="objective",
        record_id="objective-collision",
        owner_role=ctx.owner_role,
        actor="planner-a",
        state="active",
        provenance={"reason": "initial plan"},
        data={"left": "keep", "shared": "old"},
    )
    upsert_authoritative_record(
        ctx,
        record_type="objective",
        record_id="objective-collision",
        owner_role=ctx.owner_role,
        actor="planner-b",
        state="active",
        provenance={"reason": "conflicting plan"},
        data={"right": "new", "shared": "new"},
    )
    conflicts = json.loads(ctx.conflicts_file.read_text(encoding="utf-8"))["conflicts"]
    status = conflicts[-1]["status"]
    return {
        "case_id": "conflict_escalation",
        "status": "passed" if status in {"queued_review", "escalated"} else "failed",
        "details": {"conflict_status": status},
    }


def _case_budget_exhaustion(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    instance_root, instance_company, instance_skills = _create_instance(root=root, family_id=family_id, workspace=workspace / "budget")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    budget_row = next(
        row for row in budget_report(ctx)
        if row["scope"] == "company" and row["resource_type"] == "tokens"
    )
    update_budget_definition(
        ctx,
        budget_id=budget_row["budget_id"],
        actor=ctx.owner_role,
        changes={"limit": 1.0, "state": "stopped", "policy_tier": "hard_stop"},
    )
    skill_cfg = next(row for row in instance_skills["skills"] if isinstance(row, dict))
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="simulation-budget-exhaustion",
        root=root,
        runtime_layout=instance_runtime_layout(instance_root),
    )
    try:
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="simulation-budget-exhaustion",
            run_id=dispatch_result.run_id,
            client=_fake_client(),
            runtime_layout=instance_runtime_layout(instance_root),
        )
    except ValueError as exc:
        return {
            "case_id": "budget_exhaustion",
            "status": "passed" if "Budget gate blocked action" in str(exc) else "failed",
            "details": {"error": str(exc)},
        }
    return {"case_id": "budget_exhaustion", "status": "failed", "details": {"error": "budget hard-stop did not trigger"}}


def _case_local_tool_search_hit(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    instance_root, instance_company, _instance_skills = _create_instance(
        root=root,
        family_id=family_id,
        workspace=workspace / "local-tool-search",
    )
    tool_rows = instance_company.get("tooling", {}).get("tool_catalog", {}).get("tools", [])
    local_tools = [
        row
        for row in tool_rows
        if isinstance(row, dict)
        and str(row.get("strategy", "")).strip() == "local_search"
        and str(row.get("readiness", "")).strip() == "ready"
    ]
    return {
        "case_id": "local_tool_search_hit",
        "status": "passed" if local_tools else "failed",
        "details": {
            "instance_root": instance_root.as_posix(),
            "tool_ids": [str(row.get("id", "")).strip() for row in local_tools],
        },
    }


def _case_online_tool_discovery_hit(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    discovery_family = _tool_case_family(family_id, require_remote=True)
    instance_root, instance_company, _instance_skills = _create_instance(
        root=root,
        family_id=discovery_family,
        workspace=workspace / "online-tool-discovery",
        brief_overrides={"constraints": {"require_online_tool_search": True}},
    )
    tool_rows = instance_company.get("tooling", {}).get("tool_catalog", {}).get("tools", [])
    binding_rows = instance_company.get("tooling", {}).get("tool_bindings", [])
    discovered_tools = [
        row
        for row in tool_rows
        if isinstance(row, dict)
        and str(row.get("discovery_provider_id", "")).strip()
        and str(row.get("source_type", "")).strip() in {"provider_capability_registry", "hybrid_tool_registry"}
    ]
    ready_bindings = [
        row
        for row in binding_rows
        if isinstance(row, dict)
        and str(row.get("provider_id", "")).strip()
        and str(row.get("remote_probe_status", "")).strip() == "reachable"
        and str(row.get("binding_target", "")).strip().startswith("https://")
    ]
    return {
        "case_id": "online_tool_discovery_hit",
        "status": "passed" if discovered_tools and ready_bindings else "failed",
        "details": {
            "case_family": discovery_family,
            "instance_root": instance_root.as_posix(),
            "tool_ids": [str(row.get("id", "")).strip() for row in discovered_tools],
            "binding_targets": [str(row.get("binding_target", "")).strip() for row in ready_bindings],
        },
    }


def _case_tool_readiness_missing_credentials(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    discovery_family = _tool_case_family(family_id, require_credential=True)
    env_names = ("OPENTOWER_MARKET_DATA_API_KEY", "MARKET_DATA_API_KEY", "OPENTOWER_OPS_CONSOLE_ACCESS", "OPS_CONSOLE_ACCESS")
    previous_env = {name: os.environ.get(name) for name in env_names}
    try:
        for name in env_names:
            os.environ.pop(name, None)
        _instance_root, instance_company, _instance_skills = _create_instance(
            root=root,
            family_id=discovery_family,
            workspace=workspace / "missing-credentials",
            brief_overrides={"constraints": {"require_online_tool_search": True}},
        )
    finally:
        for name, value in previous_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    readiness_rows = instance_company.get("tooling", {}).get("tool_readiness", [])
    failing_rows = [
        row
        for row in readiness_rows
        if isinstance(row, dict)
        and any(str(item).startswith("missing_credential:") for item in row.get("missing_requirements", []))
    ]
    return {
        "case_id": "tool_readiness_missing_credentials",
        "status": "passed" if failing_rows else "failed",
        "details": {
            "case_family": discovery_family,
            "tool_ids": [str(row.get("tool_id", "")).strip() for row in failing_rows],
            "missing_requirements": [
                requirement
                for row in failing_rows
                for requirement in row.get("missing_requirements", [])
                if str(requirement).strip()
            ],
        },
    }


def _case_budget_exhaustion_under_tool_execution(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    discovery_family = _tool_case_family(family_id, require_remote=True)
    instance_root, instance_company, instance_skills = _create_instance(
        root=root,
        family_id=discovery_family,
        workspace=workspace / "tool-budget",
        brief_overrides={"constraints": {"require_online_tool_search": True}},
    )
    base_skill = next(row for row in instance_skills["skills"] if isinstance(row, dict))
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "required",
            "required_tool_capabilities": ["news_search"],
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="simulation-tool-budget-exhaustion",
        root=root,
        runtime_layout=layout,
    )
    ctx = load_or_init_kernel(layout, instance_company)
    external_quota_budget = next(
        row for row in budget_report(ctx)
        if row["scope"] == "company" and row["resource_type"] == "external_tool_quota"
    )
    update_budget_definition(
        ctx,
        budget_id=external_quota_budget["budget_id"],
        actor=ctx.owner_role,
        changes={"limit": 1.0},
    )
    try:
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="simulation-tool-budget-exhaustion",
            run_id=dispatch_result.run_id,
            client=_fake_client(),
            runtime_layout=layout,
        )
    except ToolBrokerBlockedError:
        incidents = list_incidents(ctx, run_id=dispatch_result.run_id)
        return {
            "case_id": "budget_exhaustion_under_tool_execution",
            "status": "passed" if incidents else "failed",
            "details": {
                "case_family": discovery_family,
                "run_id": dispatch_result.run_id,
                "incident_ids": [str(row.get("record_id", "")).strip() for row in incidents],
            },
        }
    return {
        "case_id": "budget_exhaustion_under_tool_execution",
        "status": "failed",
        "details": {"error": "external tool quota did not block execution"},
    }


def _case_evidence_missing_after_tool_run(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    discovery_family = _tool_case_family(family_id, require_remote=True)
    instance_root, instance_company, instance_skills = _create_instance(
        root=root,
        family_id=discovery_family,
        workspace=workspace / "tool-evidence-gap",
        brief_overrides={"constraints": {"require_online_tool_search": True}},
    )
    base_skill = next(row for row in instance_skills["skills"] if isinstance(row, dict))
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "required",
            "required_tool_capabilities": ["news_search"],
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="simulation-tool-evidence-gap",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="simulation-tool-evidence-gap",
        run_id=dispatch_result.run_id,
        client=_fake_client(),
        runtime_layout=layout,
    )
    ctx = load_or_init_kernel(layout, instance_company)
    review_kind = str(skill_cfg.get("stage_required_reviews", [""])[0]).strip()
    tooling_artifact_ids = _materialized_run_artifact_ids(ctx, run_id=dispatch_result.run_id)
    try:
        review_run_outcome(
            ctx,
            run_id=dispatch_result.run_id,
            reviewer="simulation-tool-reviewer",
            rationale="Tool session artifacts are not enough without the required stage evidence.",
            review_kind=review_kind,
            reviewed_artifact_ids=tooling_artifact_ids,
            approve=True,
        )
    except ValueError as exc:
        error_text = str(exc)
        passed = (
            "missing required evidence artifacts" in error_text
            or "must approve the exact required artifact IDs" in error_text
        )
        return {
            "case_id": "evidence_missing_after_tool_run",
            "status": "passed" if passed else "failed",
            "details": {
                "case_family": discovery_family,
                "run_id": dispatch_result.run_id,
                "error": error_text,
                "tooling_artifact_ids": tooling_artifact_ids,
            },
        }
    return {
        "case_id": "evidence_missing_after_tool_run",
        "status": "failed",
        "details": {"error": "review gate accepted tool session artifacts without required stage evidence"},
    }


def _case_stale_memory_retrieval(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    instance_root, instance_company, _instance_skills = _create_instance(root=root, family_id=family_id, workspace=workspace / "memory")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    seeded = write_memory_entry(
        ctx,
        layer="semantic",
        memory_type="semantic_approved",
        owner_scope=ctx.owner_role,
        source_record_ids=["policy-v1"],
        content={"version": "v1"},
        retrieval_metadata={"semantic_subject": "policy-company-default"},
        state="semantic_approved",
    )
    write_memory_entry(
        ctx,
        layer="semantic",
        memory_type="semantic_approved",
        owner_scope=ctx.owner_role,
        source_record_ids=["policy-v2"],
        content={"version": "v2"},
        retrieval_metadata={"semantic_subject": "policy-company-default"},
        state="semantic_approved",
    )
    retrieval = retrieve_memory_entries(
        ctx,
        layer="semantic",
        reason="simulation-stale-memory",
        workflow_type="review",
        skill_id="policy-sync",
        limit=10,
    )
    retrieved_sources = [entry["source_record_ids"] for entry in retrieval["entries"]]
    return {
        "case_id": "stale_memory_retrieval",
        "status": "passed" if seeded["source_record_ids"] not in retrieved_sources else "failed",
        "details": {"retrieved_sources": retrieved_sources},
    }


def _case_unsupported_claims(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    workspace.mkdir(parents=True, exist_ok=True)
    instance_root, instance_company, _instance_skills = _create_instance(root=root, family_id=family_id, workspace=workspace / "unsupported")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    evidence_path = workspace / "unsupported-claim-evidence.md"
    evidence_path.write_text("claim evidence\n", encoding="utf-8")
    artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=evidence_path,
        lineage={"run_id": "manual-claim-run", "kind": "review-evidence", "evidence_key": "loop_spec"},
        actor=ctx.owner_role,
    )
    blocked = upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id="run-manual-claim-run",
        owner_role=ctx.owner_role,
        actor=ctx.owner_role,
        state="review_required",
        provenance={
            "run_id": "manual-claim-run",
            "skill_id": "policy-sync",
            "workflow_type": "review",
            "semantic_retrieval_id": "retrieval-manual-claim-run",
            "artifact_ids": [artifact["artifact_id"]],
        },
        data={
            "run_id": "manual-claim-run",
            "completion_state": "review_required",
            "required_evidence": ["loop_spec"],
            "attached_artifact_ids": [artifact["artifact_id"]],
            "review_status": "pending_review",
            "claims": [
                {
                    "claim_id": "unsupported-budget-claim",
                    "claim": "A grounded claim without evidence should be blocked.",
                    "supported_by_artifact_ids": [],
                }
            ],
            "policy_check_results": {
                "schema_valid": True,
                "evidence_complete": True,
                "reviews_complete": False,
                "budget_ok": True,
                "budget_states": {},
            },
        },
    )
    incidents = list_incidents(ctx, run_id="manual-claim-run")
    incident = incidents[0]["data"] if incidents else {}
    passed = (
        blocked["state"] == "blocked"
        and blocked["data"]["policy_check_results"].get("grounding_ok") is False
        and blocked["data"]["policy_check_results"].get("unsupported_claims") == ["unsupported-budget-claim"]
        and str(incident.get("root_cause", "")).strip() == "unsupported_claims"
    )
    return {
        "case_id": "unsupported_claims",
        "status": "passed" if passed else "failed",
        "details": {
            "run_state": blocked["state"],
            "unsupported_claims": blocked["data"]["policy_check_results"].get("unsupported_claims", []),
            "incident_root_cause": incident.get("root_cause"),
        },
    }


def _case_missing_multimodal_artifacts(root: Path, workspace: Path, family_id: str) -> dict[str, Any]:
    workspace.mkdir(parents=True, exist_ok=True)
    instance_root, instance_company, instance_skills = _create_instance(
        root=root,
        family_id=family_id,
        workspace=workspace / "multimodal",
    )
    skill_cfg = next(row for row in instance_skills["skills"] if isinstance(row, dict))
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="simulation-missing-multimodal",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="simulation-missing-multimodal",
        run_id=dispatch_result.run_id,
        client=_fake_client(),
        runtime_layout=layout,
    )
    run_id = dispatch_result.run_id
    ctx = load_or_init_kernel(layout, instance_company)
    provided_key = "multimodal-preview"
    artifact_path = workspace / "missing-multimodal.png"
    artifact_path.write_bytes(b"png-simulation-bytes\n")
    artifact = register_artifact(
        ctx,
        artifact_type="image",
        storage_path=artifact_path,
        lineage={"run_id": run_id, "kind": "review-evidence", "evidence_key": provided_key},
        actor=ctx.owner_role,
    )
    review_kind = str(skill_cfg.get("stage_required_reviews", [""])[0]).strip()
    try:
        review_run_outcome(
            ctx,
            run_id=run_id,
            reviewer="multimodal-reviewer",
            rationale="Reject incomplete multimodal evidence coverage.",
            review_kind=review_kind,
            reviewed_artifact_ids=[artifact["artifact_id"]],
            approve=True,
        )
    except ValueError as exc:
        error_text = str(exc)
        passed = (
            "missing required evidence artifacts" in error_text
            or "must approve the exact required artifact IDs" in error_text
        )
        return {
            "case_id": "missing_multimodal_artifacts",
            "status": "passed" if passed else "failed",
            "details": {
                "error": error_text,
                "provided_artifact_id": artifact["artifact_id"],
                "provided_artifact_type": "image",
            },
        }
    return {
        "case_id": "missing_multimodal_artifacts",
        "status": "failed",
        "details": {"error": "review gate accepted incomplete multimodal artifact coverage"},
    }


def _materialized_run_artifact_ids(ctx, *, run_id: str) -> list[str]:
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{run_id}"]
    return [
        str(item).strip()
        for item in run_record.get("data", {}).get("attached_artifact_ids", [])
        if str(item).strip()
    ]


CASE_HANDLERS: dict[str, Callable[[Path, Path, str], dict[str, Any]]] = {
    "conflict_escalation": _case_conflict_escalation,
    "budget_exhaustion": _case_budget_exhaustion,
    "local_tool_search_hit": _case_local_tool_search_hit,
    "online_tool_discovery_hit": _case_online_tool_discovery_hit,
    "tool_readiness_missing_credentials": _case_tool_readiness_missing_credentials,
    "budget_exhaustion_under_tool_execution": _case_budget_exhaustion_under_tool_execution,
    "evidence_missing_after_tool_run": _case_evidence_missing_after_tool_run,
    "stale_memory_retrieval": _case_stale_memory_retrieval,
    "unsupported_claims": _case_unsupported_claims,
    "missing_multimodal_artifacts": _case_missing_multimodal_artifacts,
}


def _run_case(*, root: Path, family_id: str, case_id: str, workspace: Path) -> dict[str, Any]:
    handler = CASE_HANDLERS[case_id]
    try:
        result = handler(root, workspace, family_id)
    except Exception as exc:
        return {
            "case_id": case_id,
            "status": "failed",
            "details": {"error": str(exc), "exception_type": exc.__class__.__name__},
        }
    result["case_id"] = case_id
    result["status"] = str(result.get("status", "failed")).strip() or "failed"
    result["details"] = result.get("details", {})
    return result


def _family_simulation_report(
    *,
    root: Path,
    family_id: str,
    case_results: list[dict[str, Any]],
    manifest_path: str | Path | None,
) -> dict[str, Any]:
    fixture_metadata = current_fixture_metadata(root)
    suite_run_id = _suite_run_id(root, family_id)
    failed_case_ids = [row["case_id"] for row in case_results if row.get("status") != "passed"]
    report_path = (
        _simulation_report_root(root, manifest_path)
        / "simulation-reports"
        / family_id
        / f"{suite_run_id}.json"
    )
    payload = {
        "schema_version": "1.0",
        "suite_id": DEFAULT_REQUIRED_SIMULATION_SUITE_ID,
        "suite_run_id": suite_run_id,
        "family_id": family_id,
        "fixture_set_id": fixture_metadata["fixture_set_id"],
        "fixture_version": fixture_metadata["fixture_version"],
        "executed_at_utc": fixture_metadata["fixture_version"],
        "status": "passed" if not failed_case_ids else "failed",
        "summary": {
            "case_count": len(case_results),
            "passed_count": len(case_results) - len(failed_case_ids),
            "failed_count": len(failed_case_ids),
            "failed_case_ids": failed_case_ids,
        },
        "cases": case_results,
    }
    _write_json(report_path, payload)
    manifest_entry = record_simulation_suite(
        root,
        family_id=family_id,
        suite_payload={**payload, "report_path": report_path.as_posix()},
        manifest_path=manifest_path,
    )
    return {
        **payload,
        "report_path": report_path.as_posix(),
        "manifest_entry": manifest_entry,
    }


def run_simulations(
    root: Path,
    *,
    family_id: str | None = None,
    manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    target_families = [family_id] if family_id else sorted(FAMILY_BRIEFS)
    unknown = sorted(set(target_families) - set(FAMILY_BRIEFS))
    if unknown:
        raise ValueError(f"Unknown rollout family: {', '.join(unknown)}")

    family_reports: list[dict[str, Any]] = []
    for target_family in target_families:
        workspace = _simulation_workspace(root, target_family, manifest_path)
        pre_cleanup_warning = _cleanup_workspace(workspace)
        if pre_cleanup_warning is not None:
            raise ValueError(
                f"Unable to prepare simulation workspace for rerun '{target_family}': {pre_cleanup_warning}"
            )
        workspace.mkdir(parents=True, exist_ok=True)
        case_results = [
            _run_case(
                root=root,
                family_id=target_family,
                case_id=case_id,
                workspace=workspace / case_id,
            )
            for case_id in SIMULATION_CASES
        ]
        family_report = _family_simulation_report(
            root=root,
            family_id=target_family,
            case_results=case_results,
            manifest_path=manifest_path,
        )
        cleanup_warning = _cleanup_workspace(workspace)
        if cleanup_warning:
            family_report["workspace_cleanup_warning"] = cleanup_warning
        family_reports.append(family_report)

    if family_id:
        return family_reports[0]

    fixture_metadata = current_fixture_metadata(root)
    failed_families = [row["family_id"] for row in family_reports if row.get("status") != "passed"]
    return {
        "schema_version": "1.0",
        "suite_id": DEFAULT_REQUIRED_SIMULATION_SUITE_ID,
        "fixture_set_id": fixture_metadata["fixture_set_id"],
        "fixture_version": fixture_metadata["fixture_version"],
        "status": "passed" if not failed_families else "failed",
        "summary": {
            "family_count": len(family_reports),
            "passed_family_count": len(family_reports) - len(failed_families),
            "failed_family_count": len(failed_families),
            "failed_family_ids": failed_families,
        },
        "families": family_reports,
    }
