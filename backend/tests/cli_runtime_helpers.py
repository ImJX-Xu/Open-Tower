from __future__ import annotations
import json
from pathlib import Path
import subprocess
import sys
from typing import Any
from urllib.parse import parse_qs, urlparse
import pytest
import yaml
from opentower_cli import cli as cli_mod
from opentower_cli.anthropic_client import AnthropicMessageResponse, AnthropicMessagesClient
from opentower_cli.cli import (
    ShellRuntime,
    _humanize_script_env,
    _humanize_script_path,
    _preferred_flavors_from_codex_home,
    _probe_runtime,
    _resolve_humanize_root,
    _shell_command_text,
    _shell_path,
    _translate_posix_path_for_flavor,
)
from opentower_cli.collaboration_kernel import (
    attach_run_lineage,
    apply_reorg,
    apply_governance_proposal,
    budget_report,
    build_tooling_remediation_candidates,
    create_replay_lineage,
    create_resume_lineage,
    inspect_checkpoint,
    inspect_incident,
    inspect_artifact_lifecycle,
    latest_recoverable_checkpoint,
    list_checkpoints,
    list_incidents,
    list_memory_entries,
    list_org_history,
    list_governance_proposals,
    list_reorg_proposals,
    list_registered_artifacts,
    load_or_init_kernel,
    performance_report,
    promote_stale_memory,
    propose_reorg,
    propose_governance_change,
    record_artifact_feedback,
    register_artifact,
    retrieve_memory_entries,
    resolve_pending_proposal,
    review_reorg_proposal,
    review_governance_proposal,
    rollback_reorg,
    update_budget_definition,
    review_run_outcome,
    upsert_authoritative_record,
    write_memory_entry,
)
from opentower_cli.company_builder import (
    build_company_blueprint,
    discover_company_architecture,
    instantiate_company_from_blueprint,
    validate_blueprint,
)
from opentower_cli.config_loader import load_company_config, load_skills_catalog, validate_repository_integrity
from opentower_cli.engine import dispatch, list_agents, list_workflows
from opentower_cli.migration_adapter import (
    load_materialized_company_runtime,
    materialize_legacy_department_instance,
    resolve_materialized_company_root,
    verify_materialized_instances,
)
from opentower_cli.ollama_client import OllamaMessagesClient
from opentower_cli.openai_compatible_client import OpenAICompatibleMessagesClient
from opentower_cli.platform_bootstrap import (
    DETERMINISTIC_EXPORT_TIMESTAMP,
    build_migration_audit,
    build_reference_seed_packages,
    write_reference_fixtures,
    write_reference_seed_packages,
)
from opentower_cli.provider_runtime import anthropic_provider_status, ollama_provider_status, openai_compatible_provider_status
from opentower_cli.reference_library import store_reference_snapshot
from opentower_cli.rollout_control import (
    DEFAULT_REQUIRED_SIMULATION_SUITE_ID,
    require_family_activation,
    seed_rollout_manifest,
    show_rollout_gates,
)
from opentower_cli.runtime_layout import instance_runtime_layout
from opentower_cli.skill_catalog import list_skill_rows, require_skill_config
from opentower_cli import simulation_suite as simulation_suite_mod
from opentower_cli.simulation_suite import SIMULATION_CASES, run_simulations
from opentower_cli.schema_validator import validate_payload
from opentower_cli.tool_broker import ToolBrokerBlockedError
from opentower_cli.workflow_executor import execute_workflow
def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]
def write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
def cli_output_value(output: str, key: str) -> str:
    prefix = f"{key}: "
    return next(line.split(": ", 1)[1].strip() for line in output.splitlines() if line.startswith(prefix))
def api_json(root: Path, method: str, raw_path: str, payload: dict | None = None) -> tuple[int, dict]:
    from opentower_cli import api_server as api_server_mod

    parsed = urlparse(raw_path)
    query = api_server_mod._normalize_query(parse_qs(parsed.query, keep_blank_values=False))
    handler_cls = api_server_mod._handler_factory(root)
    handler = handler_cls.__new__(handler_cls)
    try:
        normalized_path = parsed.path.rstrip("/") or "/"
        return 200, handler._dispatch(method=method, path=normalized_path, query=query, body=payload or {})
    except KeyError as exc:
        missing = str(exc.args[0]).strip() if exc.args else "field"
        return 400, {"error": f"Missing required field: {missing}"}
    except ValueError as exc:
        return 400, {"error": str(exc)}
    except api_server_mod.ConfigError as exc:
        return 400, {"error": str(exc)}
    except api_server_mod.ProviderError as exc:
        return 502, {"error": str(exc)}
    except OSError as exc:
        return 500, {"error": str(exc)}
def configure_posix_drive_mapping(monkeypatch, mappings: dict[str, Path]) -> None:
    from opentower_cli import path_compat

    real_path = Path

    def fake_path(value: str | Path) -> Path:
        text = str(value).replace("\\", "/")
        mapped = mappings.get(text)
        if mapped is not None:
            return mapped
        return real_path(value)

    monkeypatch.setattr(path_compat, "_host_is_windows", lambda: False)
    monkeypatch.setattr(path_compat, "Path", fake_path)
def build_external_reference_package(
    *,
    root: Path,
    base_department_id: str,
    reference_id: str,
    source_department_id: str,
    proposed_family: str,
    applicability_boundaries: list[str],
    match_score: float = 9.0,
) -> dict:
    company = load_company_config(root)
    skills_cfg = load_skills_catalog(root)
    base_department = next(
        department for department in company["departments"]
        if department["id"] == base_department_id
    )
    base_skill_rows = [
        row for row in skills_cfg["skills"]
        if row["department"] == base_department_id
    ]

    def _rename_identifier(identifier: str) -> str:
        if identifier.startswith(f"{base_department_id}-"):
            return identifier.replace(f"{base_department_id}-", f"{source_department_id}-", 1)
        return f"{source_department_id}-{identifier}"

    department_snapshot = {
        "id": source_department_id,
        "name": f"External {_rename_identifier(base_department['name'].lower().replace(' ', '-'))}",
        "owner": _rename_identifier(base_department["owner"]),
        "agents": [_rename_identifier(agent) for agent in base_department["agents"]],
    }
    skill_rows = []
    for row in base_skill_rows:
        renamed_skill_id = _rename_identifier(row["id"])
        skill_rows.append(
            {
                "id": renamed_skill_id,
                "department": source_department_id,
                "phase": row["phase"],
                "summary": row["summary"],
                "command": f"/{renamed_skill_id}",
                "default_agents": [_rename_identifier(agent) for agent in row["default_agents"]],
                "handoff_chain": [_rename_identifier(agent) for agent in row["handoff_chain"]],
                "escalation_path": [_rename_identifier(agent) for agent in row["escalation_path"]],
                "acceptance_checks": list(row["acceptance_checks"]),
                "output": list(row["output"]),
            }
        )

    return {
        "reference_id": reference_id,
        "reference_level": "promoted_reference",
        "source_department_id": source_department_id,
        "source_department_name": department_snapshot["name"],
        "proposed_family": proposed_family,
        "match_score": match_score,
        "adaptation_rationale": ["External promoted exemplar package for company generation."],
        "applicability_boundaries": applicability_boundaries,
        "department_snapshot": department_snapshot,
        "skill_catalog": {"skills": skill_rows},
    }
def create_generated_instance(
    *,
    root: Path,
    tmp_path: Path,
    company_name: str = "Kernel Forge",
    business_type: str = "product",
    delivery_model: str = "platform",
    regulation_level: str = "medium",
    primary_artifacts: list[str] | None = None,
) -> tuple[Path, dict, dict]:
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": company_name,
            "business_type": business_type,
            "delivery_model": delivery_model,
            "regulation_level": regulation_level,
            "primary_artifacts": primary_artifacts or ["spec", "telemetry", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    from opentower_cli.company_builder import instantiate_company_from_blueprint

    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=tmp_path / "companies",
    )
    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    return instance_root, instance_company, instance_skills
def promotion_skill_ids(instance_skills: dict) -> tuple[str, str]:
    by_phase: dict[str, str] = {}
    for row in instance_skills.get("skills", []):
        if not isinstance(row, dict):
            continue
        phase = str(row.get("phase", "")).strip()
        skill_id = str(row.get("id", "")).strip()
        if phase and skill_id and phase not in by_phase:
            by_phase[phase] = skill_id
    selected = list(by_phase.values())
    if len(selected) < 2:
        raise ValueError("Need at least two distinct workflow phases for promotion tests")
    return selected[0], selected[1]
def prepare_reviewable_run_in_instance(
    *,
    root: Path,
    tmp_path: Path,
    instance_root: Path,
    instance_company: dict,
    instance_skills: dict,
    objective: str,
    skill_id: str | None = None,
    client: Any | None = None,
) -> tuple[dict, Any, list[str]]:
    skill_cfg = (
        next(
            (
                row for row in instance_skills["skills"]
                if isinstance(row, dict) and str(row.get("id", "")).strip() == str(skill_id).strip()
            ),
            None,
        )
        if skill_id
        else instance_skills["skills"][0]
    )
    if not isinstance(skill_cfg, dict):
        raise ValueError(f"Unknown skill_id for test helper: {skill_id}")
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective=objective,
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective=objective,
        run_id=dispatch_result.run_id,
        client=client,
        runtime_layout=layout,
    )
    ctx = load_or_init_kernel(layout, instance_company)
    evidence_ids: list[str] = []
    for evidence_key in skill_cfg.get("stage_required_artifacts", []):
        evidence_path = tmp_path / f"{dispatch_result.run_id}-{evidence_key}.md"
        evidence_path.write_text(f"{evidence_key}\n", encoding="utf-8")
        artifact = register_artifact(
            ctx,
            artifact_type="document",
            storage_path=evidence_path,
            lineage={"run_id": dispatch_result.run_id, "kind": "review-evidence", "evidence_key": evidence_key},
            actor=ctx.owner_role,
        )
        evidence_ids.append(artifact["artifact_id"])
    return skill_cfg, dispatch_result, evidence_ids
def complete_reviewed_run_in_instance(
    *,
    root: Path,
    tmp_path: Path,
    instance_root: Path,
    instance_company: dict,
    instance_skills: dict,
    objective: str,
    skill_id: str | None = None,
) -> tuple[dict, str, list[str]]:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nperformance turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 70, "output_tokens": 35},
                raw={},
            )

    skill_cfg, dispatch_result, evidence_ids = prepare_reviewable_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective=objective,
        skill_id=skill_id,
        client=FakeClient(),
    )
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    for review_kind in skill_cfg.get("stage_required_reviews", []):
        review_run_outcome(
            ctx,
            run_id=dispatch_result.run_id,
            reviewer=f"{review_kind}-reviewer",
            rationale=f"{review_kind} complete.",
            review_kind=review_kind,
            reviewed_artifact_ids=evidence_ids,
            approve=True,
        )
    return skill_cfg, dispatch_result.run_id, evidence_ids
def complete_reviewed_run(
    *,
    root: Path,
    tmp_path: Path,
    company_name: str,
    objective: str,
) -> tuple[Path, dict, dict, dict, str, list[str]]:
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name=company_name,
    )
    skill_cfg, run_id, evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective=objective,
    )
    return instance_root, instance_company, instance_skills, skill_cfg, run_id, evidence_ids
def review_reorg_with_evidence(
    ctx: Any,
    *,
    proposal: dict[str, Any],
    reviewer: str,
    rationale: str,
    approve: bool,
) -> dict[str, Any]:
    return review_reorg_proposal(
        ctx,
        proposal_id=proposal["proposal_id"],
        reviewer=reviewer,
        rationale=rationale,
        approve=approve,
        reviewed_artifact_ids=proposal["ledger_evidence"]["source_artifact_ids"] if approve else [],
    )

__all__ = [name for name in globals() if name not in {"__builtins__", "__doc__", "__file__", "__loader__", "__name__", "__package__", "__spec__"}]
