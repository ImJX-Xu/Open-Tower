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


def test_resolve_materialized_company_root_accepts_drive_letter_style_paths(tmp_path, monkeypatch) -> None:
    from opentower_cli import path_compat

    actual_root = tmp_path / "demo-company"
    actual_root.mkdir(parents=True)

    real_path = Path

    class FauxMountedPath:
        def __init__(self, resolved: Path, text: str) -> None:
            self._resolved = resolved
            self._text = text

        def is_absolute(self) -> bool:
            return True

        def exists(self) -> bool:
            return self._resolved.exists()

        def resolve(self) -> Path:
            return self._resolved.resolve()

        def __str__(self) -> str:
            return self._text

    def fake_path(value: str | Path) -> Path:
        text = str(value).replace("\\", "/")
        if text == "/mnt/d/companies/demo":
            return FauxMountedPath(actual_root, text)  # type: ignore[return-value]
        return real_path(value)

    monkeypatch.setattr(path_compat, "_host_is_windows", lambda: False)
    monkeypatch.setattr(path_compat, "Path", fake_path)
    resolved = resolve_materialized_company_root(
        root=tmp_path,
        company_root=Path("D:/companies/demo"),
    )

    assert resolved == actual_root.resolve()


def test_path_from_user_input_translates_drive_letter_paths_on_posix(monkeypatch) -> None:
    from opentower_cli import path_compat

    monkeypatch.setattr(path_compat, "_host_is_windows", lambda: False)

    resolved = path_compat.path_from_user_input("D:/reference-library")

    assert str(resolved).replace("\\", "/").endswith("/mnt/d/reference-library")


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


def test_load_configs() -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    validate_repository_integrity(root, company, skills)
    assert company["company"]["name"] == "OpenTower Reference Group"
    assert len(skills["skills"]) >= 24


def test_dispatch_writes_log(tmp_path) -> None:
    source_root = repo_root()
    company = load_company_config(source_root)
    skills = load_skills_catalog(source_root)

    result = dispatch(
        company_cfg=company,
        skills_cfg=skills,
        department="game",
        skill_id="game-concept-lab",
        objective="validate concept scope",
        root=tmp_path,
    )
    assert result.log_file.exists()
    assert result.department == "game"
    assert result.phase == "discover"
    payload = json.loads(result.log_file.read_text(encoding="utf-8"))
    assert payload["phase"] == "discover"
    assert payload["handoff_chain"] == ["game-design-analyst", "game-lead", "game-producer"]
    active_file = tmp_path / "production" / "session-state" / "active.md"
    assert active_file.exists()
    assert "acceptance_checks" in active_file.read_text(encoding="utf-8")


def test_department_has_8_plus_roles() -> None:
    company = load_company_config(repo_root())
    for dept in company["departments"]:
        assert len(dept.get("agents", [])) >= 8


def test_department_has_8_plus_skills() -> None:
    skills = load_skills_catalog(repo_root())["skills"]
    counts: dict[str, int] = {}
    for skill in skills:
        dept = skill["department"]
        counts[dept] = counts.get(dept, 0) + 1
    assert counts["game"] >= 8
    assert counts["finance"] >= 8
    assert counts["drama"] >= 8


def test_workflow_listing() -> None:
    skills_cfg = load_skills_catalog(repo_root())
    rows = list_workflows(skills_cfg, department="finance")
    assert rows
    assert all(row["department"] == "finance" for row in rows)


def test_skill_catalog_module_filters_and_requires_skill() -> None:
    skills_cfg = load_skills_catalog(repo_root())

    rows = list_skill_rows(skills_cfg, department="finance", phase="design")
    assert rows
    assert all(row["department"] == "finance" for row in rows)
    assert all(row["phase"] == "design" for row in rows)

    skill = require_skill_config(skills_cfg, department="game", skill_id="game-core-loop-spec")
    assert skill["id"] == "game-core-loop-spec"
    assert skill["department"] == "game"

    with pytest.raises(ValueError, match="Unknown skill 'game-core-loop-spec' for department 'finance'"):
        require_skill_config(skills_cfg, department="finance", skill_id="game-core-loop-spec")


def test_blueprint_tool_catalog_and_instance_runtime_files(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Tool Ready Studio",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype", "build"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )

    tool_rows = blueprint["tool_catalog"]["tools"]
    skill_rows = blueprint["skill_catalog"]["skills"]
    assert tool_rows
    assert skill_rows
    assert {row["source_tool_id"] for row in tool_rows} >= {"filesystem", "git"}
    assert {row["id"] for row in tool_rows} == {row["tool_id"] for row in blueprint["tool_bindings"]}
    assert {row["id"] for row in tool_rows} == {row["tool_id"] for row in blueprint["tool_readiness"]}
    assert all(row["strategy"] and row["source_type"] and row["source_id"] for row in skill_rows)
    assert all(isinstance(row["provenance"], dict) for row in skill_rows)
    assert all(row["readiness"] == "ready" for row in skill_rows)
    assert all(row["validation_status"] == "validated" for row in skill_rows)
    assert all(row["strategy"] and row["source_type"] and row["source_id"] for row in tool_rows)
    assert all(isinstance(row["provenance"], dict) for row in tool_rows)

    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=tmp_path / "companies",
    )
    persisted_tool_catalog = json.loads((instance_root / "org-versions" / "v1" / "tool-catalog.json").read_text(encoding="utf-8"))
    persisted_tool_bindings = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_tool_readiness = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))

    assert persisted_tool_catalog["tools"] != blueprint["tool_catalog"]["tools"]
    assert all(row["readiness"] == "ready" for row in persisted_tool_catalog["tools"])
    assert all(row["validation_status"] == "validated" for row in persisted_tool_catalog["tools"])
    assert all(row["missing_requirements"] == [] for row in persisted_tool_catalog["tools"])
    assert all(row["binding_state"] == "bound" for row in persisted_tool_bindings["tool_bindings"])
    assert all(row["missing_requirements"] == [] for row in persisted_tool_bindings["tool_bindings"])
    assert all(row["status"] == "ready" for row in persisted_tool_readiness["tool_readiness"])
    assert all(row["validation_status"] == "validated" for row in persisted_tool_readiness["tool_readiness"])
    assert all(row["missing_requirements"] == [] for row in persisted_tool_readiness["tool_readiness"])
    assert all((instance_root / "generated" / "tools" / f"{row['id']}.json").exists() for row in persisted_tool_catalog["tools"])

    instance_company, _instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    assert instance_company["tooling"]["tool_catalog"]["tools"] == persisted_tool_catalog["tools"]
    assert instance_company["tooling"]["tool_bindings"] == persisted_tool_bindings["tool_bindings"]
    assert instance_company["tooling"]["tool_readiness"] == persisted_tool_readiness["tool_readiness"]
    assert {row["tool_id"] for row in instance_company["tooling"]["tool_definitions"]} == {
        row["id"] for row in persisted_tool_catalog["tools"]
    }


def test_build_company_blueprint_selects_runtime_strategies_from_constraints() -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Constraint Risk Forge",
            "business_type": "finance",
            "delivery_model": "analysis",
            "regulation_level": "high",
            "primary_artifacts": ["memo", "risk_report"],
            "constraints": {
                "prefer_online_skill_search": True,
                "require_online_tool_search": True,
            },
        },
        company_cfg=company,
        skills_cfg=skills,
    )

    skill_rows = blueprint["skill_catalog"]["skills"]
    tool_rows = blueprint["tool_catalog"]["tools"]
    tool_by_source = {row["source_tool_id"]: row for row in tool_rows}

    assert skill_rows
    assert all(row["strategy"] == "hybrid_search" for row in skill_rows)
    assert all(row["source_type"] == "hybrid_reference_set" for row in skill_rows)
    assert all(row["provenance"]["strategy_inputs"]["prefer_online"] is True for row in skill_rows)
    assert tool_by_source["market-data"]["strategy"] == "online_search"
    assert tool_by_source["news-search"]["strategy"] == "online_search"
    assert tool_by_source["browser-docs"]["strategy"] == "online_search"
    assert tool_by_source["spreadsheet-sql"]["strategy"] == "local_search"
    assert tool_by_source["market-data"]["provenance"]["strategy_inputs"]["require_online"] is True
    assert any(
        str(reference.get("provenance", {}).get("source", "")).strip() == "online_registry"
        for reference in blueprint["matched_references"]
        if isinstance(reference, dict)
    )


def test_build_company_blueprint_discovers_remote_reference_entries_for_online_skill_search() -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Remote Reference Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry"],
            "constraints": {
                "require_online_skill_search": True,
            },
        },
        company_cfg=company,
        skills_cfg=skills,
    )

    remote_references = [
        row
        for row in blueprint["matched_references"]
        if isinstance(row, dict)
        and str(row.get("provenance", {}).get("source", "")).strip() == "online_registry"
    ]
    assert remote_references
    assert blueprint["primary_reference"]["reference_id"].endswith("-online")
    assert all(row["strategy"] == "online_search" for row in blueprint["skill_catalog"]["skills"])


def test_instantiate_company_persists_online_tool_discovery_probe(tmp_path, monkeypatch) -> None:
    root = repo_root()
    monkeypatch.setenv("OPENTOWER_MARKET_DATA_API_KEY", "synthetic-key")
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Online Tool Probe Forge",
            "business_type": "finance",
            "delivery_model": "analysis",
            "regulation_level": "high",
            "primary_artifacts": ["memo", "risk_report"],
            "constraints": {
                "require_online_tool_search": True,
            },
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=tmp_path / "companies",
    )

    persisted_tool_catalog = json.loads((instance_root / "org-versions" / "v1" / "tool-catalog.json").read_text(encoding="utf-8"))
    persisted_tool_bindings = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_tool_readiness = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))

    discovered_rows = [
        row
        for row in persisted_tool_catalog["tools"]
        if isinstance(row, dict) and str(row.get("discovery_provider_id", "")).strip()
    ]
    assert discovered_rows
    assert any(str(row.get("binding_target_hint", "")).startswith("https://") for row in discovered_rows)
    assert any(
        str(row.get("resolution_source", "")).strip() == "online_registry_probe"
        and str(row.get("remote_probe_status", "")).strip() == "reachable"
        for row in persisted_tool_bindings["tool_bindings"]
        if isinstance(row, dict) and str(row.get("provider_id", "")).strip()
    )
    assert any(
        str(row.get("remote_probe_status", "")).strip() == "reachable"
        for row in persisted_tool_readiness["tool_readiness"]
        if isinstance(row, dict) and str(row.get("provider_id", "")).strip()
    )


def test_load_materialized_runtime_rejects_invalid_generated_tool_definition(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Broken Tool Definition Forge",
    )
    tool_definition_path = next((instance_root / "generated" / "tools").glob("*.json"))
    payload = json.loads(tool_definition_path.read_text(encoding="utf-8"))
    payload["tool_id"] = "wrong-tool-id"
    tool_definition_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="tool_id mismatch"):
        load_materialized_company_runtime(instance_root, repo_root=root)


def test_build_migration_audit_reports_current_demo_shape() -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    payload = build_migration_audit(root=root, company_cfg=company, skills_cfg=skills)
    assert payload["global_config_files"] == ["org/company.yaml", "org/skills.yaml"]
    assert payload["current_department_ids"] == ["game", "finance", "drama"]
    assert payload["current_demos"][0]["reference_seed_level"] == "provisional_reference"
    assert payload["skill_counts_by_department"]["drama"] >= 8
    assert payload["runtime_findings"]["production_path_references"]
    assert any(item["path"] == "runtime/opentower_cli/config_loader.py" for item in payload["runtime_findings"]["global_config_references"])
    migration_map = payload["migration_map"]
    assert any(
        item["path"] == "runtime/opentower_cli/config_loader.py" and item["target"] == "org/company.yaml"
        for item in migration_map["repo_global_config_loads"]
    )
    assert any(
        item["path"] == "runtime/opentower_cli/runtime_layout.py" and item["target"] == "production/session-logs"
        for item in migration_map["shared_runtime_storage_sites"]
    )
    assert any(
        item["path"] == "runtime/opentower_cli/platform_bootstrap.py" and item["target"] == "game"
        for item in migration_map["hardcoded_department_routing_sites"]
    )


def test_build_reference_seed_packages_marks_provisional_level() -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    packages = build_reference_seed_packages(root=root, company_cfg=company, skills_cfg=skills)
    assert len(packages) == 5
    by_id = {package["source_department_id"]: package for package in packages}
    assert by_id["game"]["reference_level"] == "provisional_reference"
    assert by_id["finance"]["proposed_family"] == "regulated_analysis_risk"
    assert by_id["drama"]["proposed_family"] == "narrative_content_studio"
    assert by_id["delivery-bootstrap-core"]["proposed_family"] == "project_delivery_firm"
    assert by_id["operations-bootstrap-core"]["proposed_family"] == "operations_heavy_operator"
    assert isinstance(by_id["game"]["skills"][0], dict)
    assert by_id["game"]["skill_catalog"]["skills"][0]["id"].startswith("game-")


def test_provisional_seed_packages_are_reusable_as_external_skill_catalogs(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    exported_seed = json.loads(
        json.dumps(
            next(
                package
                for package in build_reference_seed_packages(root=root, company_cfg=company, skills_cfg=skills)
                if package["source_department_id"] == "game"
            )
        )
    )
    exported_seed["reference_id"] = "external-game-seed"
    exported_seed["source_department_id"] = "external-game-seed"
    exported_seed["source_department_name"] = "External Game Seed"
    exported_seed["match_score"] = 10.0
    for row in exported_seed["skills"]:
        row["department"] = "external-game-seed"
    for row in exported_seed["skill_catalog"]["skills"]:
        row["department"] = "external-game-seed"
    reference_file = write_json(tmp_path / "external-seed.json", {"references": [exported_seed]})
    rollout_manifest = tmp_path / "external-seed-rollout.json"
    seed_rollout_manifest(root, manifest_path=rollout_manifest, default_active=True)

    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Seed Export Studio",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
            "constraints": {
                "reference_library_file": str(reference_file),
                "rollout_manifest_file": str(rollout_manifest),
            },
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    assert blueprint["primary_reference"]["reference_id"] == "external-game-seed"
    assert blueprint["reference_source_department_id"] == "external-game-seed"


def test_build_company_blueprint_prefers_self_contained_reference_package_on_department_id_collision(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="collision-game-authoritative",
        source_department_id="game",
        proposed_family="interactive_product_studio",
        applicability_boundaries=["Use for interactive product companies with rapid shipping loops."],
        match_score=10.0,
    )
    reference["department_snapshot"]["name"] = "Collision Snapshot Game Studio"
    reference["skill_catalog"]["skills"][0]["summary"] = "Collision summary from the authoritative reference package."
    reference_file = write_json(tmp_path / "collision-reference.json", {"references": [reference]})
    rollout_manifest = tmp_path / "collision-rollout.json"
    seed_rollout_manifest(root, manifest_path=rollout_manifest, default_active=True)

    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Collision Studio",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
            "constraints": {
                "reference_library_file": str(reference_file),
                "rollout_manifest_file": str(rollout_manifest),
            },
        },
        company_cfg=company,
        skills_cfg=skills,
    )

    assert blueprint["primary_reference"]["reference_id"] == "collision-game-authoritative"
    assert blueprint["reference_source_department_id"] == "game"
    assert any(
        row["summary"] == "Collision summary from the authoritative reference package."
        for row in blueprint["skill_catalog"]["skills"]
    )


def test_platform_audit_cli_writes_report(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    output = tmp_path / "audit.json"
    rc = cli_mod.main(["platform-audit", "--output", str(output)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "migration_audit:" in captured.out
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["current_department_ids"] == ["game", "finance", "drama"]


def test_extract_reference_seeds_cli_writes_packages(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    output_dir = tmp_path / "reference-seeds"
    rc = cli_mod.main(["extract-reference-seeds", "--output-dir", str(output_dir)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "reference_seed_count: 5" in captured.out
    game_payload = json.loads((output_dir / "game" / "reference-package.json").read_text(encoding="utf-8"))
    assert game_payload["reference_level"] == "provisional_reference"
    assert (output_dir / "index.json").exists()


def test_write_reference_fixtures_exports_deterministic_manifests(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    written = write_reference_fixtures(
        root=root,
        company_cfg=company,
        skills_cfg=skills,
        output_dir=tmp_path / "fixtures",
    )
    assert any(path.name == "fixture-manifest.json" for path in written)
    fixture_manifest = json.loads((tmp_path / "fixtures" / "game" / "fixture-manifest.json").read_text(encoding="utf-8"))
    assert fixture_manifest["fixture_id"] == "game-fixture"
    assert fixture_manifest["generated_at_utc"] == DETERMINISTIC_EXPORT_TIMESTAMP
    expected_manifest = json.loads((tmp_path / "fixtures" / "game" / "expected-output-manifest.json").read_text(encoding="utf-8"))
    assert "instance-root-skeleton/memories/working" in expected_manifest["required_dirs"]
    assert expected_manifest["fixture_root"] == "game"
    assert (tmp_path / "fixtures" / "game" / "sample-inputs" / "company-brief.json").exists()


def test_materialize_legacy_department_instance_creates_isolated_roots(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    game_department = next(row for row in company["departments"] if row["id"] == "game")
    game_skill = next(row for row in skills["skills"] if row["department"] == "game")
    game_root = materialize_legacy_department_instance(
        root=root,
        company_cfg=company,
        skills_cfg=skills,
        department_id="game",
        company_id="company-game",
        output_root=tmp_path,
    )
    finance_root = materialize_legacy_department_instance(
        root=root,
        company_cfg=company,
        skills_cfg=skills,
        department_id="finance",
        company_id="company-finance",
        output_root=tmp_path,
    )
    payload = verify_materialized_instances([game_root, finance_root])
    assert payload["unique_roots"] is True
    assert payload["required_dirs_present"] is True
    assert (game_root / "instance.json").exists()
    assert (game_root / "active-org-version.json").exists()
    assert (game_root / "lifecycle.json").exists()
    assert (game_root / "generated" / "agents" / f"{game_department['owner']}.md").exists()
    assert (game_root / "generated" / "skills" / game_skill["id"] / "SKILL.md").exists()
    assert (game_root / "generated" / "tools").exists()
    assert (game_root / "runtime" / "tool-bindings.json").exists()
    assert (game_root / "runtime" / "tool-readiness.json").exists()
    assert (finance_root / "compatibility" / "legacy-department.json").exists()


def test_materialized_seed_instance_supports_reorg_lifecycle(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    company_root = materialize_legacy_department_instance(
        root=root,
        company_cfg=company,
        skills_cfg=skills,
        department_id="game",
        company_id="seed-reorg-game",
        output_root=tmp_path / "companies",
    )
    validate_payload(root, "instance", json.loads((company_root / "instance.json").read_text(encoding="utf-8")))
    validate_payload(root, "blueprint", json.loads((company_root / "blueprint.json").read_text(encoding="utf-8")))

    instance_company, instance_skills = load_materialized_company_runtime(company_root)
    _skill_cfg, run_id, _evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=company_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Create governed reorg evidence for a materialized seed instance",
    )
    ctx = load_or_init_kernel(instance_runtime_layout(company_root), instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    current_owner = current_org["data"]["decision_rights"]["org_owner"]

    proposal = propose_reorg(
        ctx,
        actor="seed-reorg-analyst",
        change_type="boundary_change",
        rationale="Add a live-ops coordination pod to the materialized seed company.",
        expected_kpi_impact={"throughput_delta": 0.1},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": {
                **current_org["data"]["org_graph"],
                "departments": [
                    *current_org["data"]["org_graph"]["departments"],
                    {
                        "department_id": "seed-live-ops",
                        "name": "Seed Live Ops",
                        "owner": current_owner,
                        "agents": [current_owner],
                    },
                ],
            },
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
        },
        evidence_scope_type="company",
    )
    assert proposal["ledger_evidence"]["source_run_ids"] == [run_id]
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="seed-reorg-reviewer",
        rationale="Approved for compatibility seed lifecycle coverage.",
        approve=True,
    )
    applied = apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="seed-reorg-operator")
    assert applied["status"] == "applied"
    assert json.loads((company_root / "active-org-version.json").read_text(encoding="utf-8"))["org_version_id"] == "v2"

    reloaded_company, reloaded_skills = load_materialized_company_runtime(company_root, repo_root=root)
    assert reloaded_company["company"]["company_id"] == "seed-reorg-game"
    assert any(row["id"] == "seed-live-ops" for row in reloaded_company["departments"])
    assert any(row["department"] == "game" for row in reloaded_skills["skills"])


def test_materialize_legacy_department_instance_rejects_existing_non_empty_root(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    company_root = materialize_legacy_department_instance(
        root=root,
        company_cfg=company,
        skills_cfg=skills,
        department_id="game",
        company_id="seed-repeat-game",
        output_root=tmp_path / "companies",
    )
    stale_marker = company_root / "stale.txt"
    stale_marker.write_text("retain seed runtime marker", encoding="utf-8")

    with pytest.raises(ValueError, match="Instance root already exists and is not empty"):
        materialize_legacy_department_instance(
            root=root,
            company_cfg=company,
            skills_cfg=skills,
            department_id="game",
            company_id="seed-repeat-game",
            output_root=tmp_path / "companies",
        )


def test_materialized_company_paths_reject_unsafe_company_ids(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)

    with pytest.raises(ValueError, match="company_id must be a single relative path component"):
        resolve_materialized_company_root(root=root, company_id="../escape-company")

    with pytest.raises(ValueError, match="company_id must be a single relative path component"):
        materialize_legacy_department_instance(
            root=root,
            company_cfg=company,
            skills_cfg=skills,
            department_id="game",
            company_id="../escape-company",
            output_root=tmp_path / "companies",
        )

    assert not (tmp_path / "escape-company").exists()


def test_reference_seed_exports_are_byte_identical_across_repeated_runs(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    first_dir = tmp_path / "seed-export-a"
    second_dir = tmp_path / "seed-export-b"
    write_reference_seed_packages(root=root, company_cfg=company, skills_cfg=skills, output_dir=first_dir)
    write_reference_seed_packages(root=root, company_cfg=company, skills_cfg=skills, output_dir=second_dir)

    first_files = sorted(path.relative_to(first_dir).as_posix() for path in first_dir.rglob("*") if path.is_file())
    second_files = sorted(path.relative_to(second_dir).as_posix() for path in second_dir.rglob("*") if path.is_file())
    assert first_files == second_files
    for rel_path in first_files:
        assert (first_dir / rel_path).read_bytes() == (second_dir / rel_path).read_bytes()


def test_reference_fixture_exports_are_byte_identical_across_repeated_runs(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    first_dir = tmp_path / "fixture-export-a"
    second_dir = tmp_path / "fixture-export-b"
    write_reference_fixtures(root=root, company_cfg=company, skills_cfg=skills, output_dir=first_dir)
    write_reference_fixtures(root=root, company_cfg=company, skills_cfg=skills, output_dir=second_dir)

    first_files = sorted(path.relative_to(first_dir).as_posix() for path in first_dir.rglob("*") if path.is_file())
    second_files = sorted(path.relative_to(second_dir).as_posix() for path in second_dir.rglob("*") if path.is_file())
    assert first_files == second_files
    for rel_path in first_files:
        assert (first_dir / rel_path).read_bytes() == (second_dir / rel_path).read_bytes()


def test_export_reference_fixtures_and_verify_migration_adapter_cli(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    fixtures_dir = tmp_path / "fixtures"
    rc = cli_mod.main(["export-reference-fixtures", "--output-dir", str(fixtures_dir)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "reference_fixture_count: 3" in captured.out

    adapter_root = tmp_path / "companies"
    rc = cli_mod.main(
        [
            "verify-migration-adapter",
            "--department",
            "game",
            "--department",
            "finance",
            "--output-dir",
            str(adapter_root),
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert "instance_count: 2" in captured.out
    assert "unique_roots: true" in captured.out


def test_dispatch_cli_with_company_root_writes_instance_scoped_state(tmp_path, monkeypatch, capsys) -> None:
    root = repo_root()
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: root)
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    company_root = materialize_legacy_department_instance(
        root=root,
        company_cfg=company,
        skills_cfg=skills,
        department_id="game",
        company_id="dispatch-game",
        output_root=tmp_path / "companies",
    )

    rc = cli_mod.main(
        [
            "dispatch",
            "--company-root",
            str(company_root),
            "--department",
            "game",
            "--skill",
            "game-concept-lab",
            "--objective",
            "adapter-check",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert str(company_root / "logs" / "session-logs").replace("\\", "/") in captured.out.replace("\\", "/")
    log_files = list((company_root / "logs" / "session-logs").glob("*.json"))
    assert len(log_files) == 1
    run_id = log_files[0].stem
    assert not (root / "production" / "session-logs" / f"{run_id}.json").exists()
    assert (company_root / "runs" / "session-state" / "active.md").exists()


def test_dispatch_cli_execute_uses_dispatched_org_version_after_reorg(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Dispatch Execute Reorg Forge",
    )
    skill_cfg, _reviewed_run_id, _evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before dispatch execute reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    renamed_skill = {
        **skill_cfg,
        "id": f"{skill_cfg['id']}-v2",
        "command": f"/{skill_cfg['id']}-v2",
        "source_skill_id": str(skill_cfg.get("source_skill_id", "")).strip() or skill_cfg["id"],
    }
    updated_skills = [
        renamed_skill if row["id"] == skill_cfg["id"] else row
        for row in instance_skills["skills"]
    ]
    proposal = propose_reorg(
        ctx,
        actor="dispatch-execute-reorg-analyst",
        change_type="workflow_rewire",
        rationale="Rename the live skill after dispatch and verify execute stays pinned to the dispatched snapshot.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
            "blueprint_overrides": {"skills": [row["id"] for row in updated_skills]},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="dispatch-execute-reorg-reviewer",
        rationale="Approved for dispatch execute org-version coverage.",
        approve=True,
    )

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\ndispatch execute turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 40, "output_tokens": 20},
                raw={},
            )

    observed: dict[str, Any] = {}
    real_execute_workflow = cli_mod.execute_workflow

    def fake_dispatch(**kwargs: Any):
        result = dispatch(**kwargs)
        apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="dispatch-execute-reorg-operator")
        return result

    def fake_execute_workflow(
        *,
        repo_root: Path,
        company_cfg: dict[str, Any],
        skill_cfg: dict[str, Any],
        department: str,
        objective: str,
        run_id: str,
        max_tokens: int = 1400,
        temperature: float = 0.2,
        runtime_layout=None,
        kernel_ctx=None,
        **_: Any,
    ):
        observed["org_version_id"] = getattr(kernel_ctx, "org_version_id", None)
        return real_execute_workflow(
            repo_root=repo_root,
            company_cfg=company_cfg,
            skill_cfg=skill_cfg,
            department=department,
            objective=objective,
            run_id=run_id,
            max_tokens=max_tokens,
            temperature=temperature,
            runtime_layout=runtime_layout,
            kernel_ctx=kernel_ctx,
            client=FakeClient(),
        )

    monkeypatch.setattr(cli_mod, "dispatch", fake_dispatch)
    monkeypatch.setattr(cli_mod, "execute_workflow", fake_execute_workflow)

    rc = cli_mod.main(
        [
            "dispatch",
            "--company-root",
            str(instance_root),
            "--department",
            skill_cfg["department"],
            "--skill",
            skill_cfg["id"],
            "--objective",
            "Pin dispatch execute to dispatched org version",
            "--execute",
        ]
    )
    captured = capsys.readouterr().out
    assert rc == 0
    run_id = next(line.split(": ", 1)[1].strip() for line in captured.splitlines() if line.startswith("run_id: "))
    assert observed["org_version_id"] == "v1"

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_ctx = load_or_init_kernel(layout, reloaded_company)
    run_record = json.loads(reloaded_ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{run_id}"]
    assert run_record["org_version_id"] == "v1"
    assert run_record["data"]["skill_id"] == skill_cfg["id"]


def test_dispatch_rejects_generated_skill_with_invalid_stage_metadata(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Invalid Stage Forge",
    )
    layout = instance_runtime_layout(instance_root)
    broken_skill = dict(instance_skills["skills"][0])
    broken_skill["stage_id"] = "not-a-loop"
    broken_skills = {"skills": [broken_skill, *instance_skills["skills"][1:]]}

    with pytest.raises(ValueError, match="does not belong to selected family loop"):
        dispatch(
            company_cfg=instance_company,
            skills_cfg=broken_skills,
            department=broken_skill["department"],
            skill_id=broken_skill["id"],
            objective="reject invalid stage binding",
            root=root,
            runtime_layout=layout,
        )


def test_cli_dispatch_execute_prints_progress(capsys, monkeypatch, tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-progress-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nprogress turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 30, "output_tokens": 15},
                raw={},
            )

    real_execute_workflow = cli_mod.execute_workflow

    def fake_execute_workflow(
        *,
        repo_root: Path,
        company_cfg: dict[str, Any],
        skill_cfg: dict[str, Any],
        department: str,
        objective: str,
        run_id: str,
        max_tokens: int = 1400,
        temperature: float = 0.2,
        state_root: Path | None = None,
        runtime_layout=None,
        kernel_ctx=None,
        progress_callback=None,
        **_: Any,
    ):
        return real_execute_workflow(
            repo_root=repo_root,
            company_cfg=company_cfg,
            skill_cfg=skill_cfg,
            department=department,
            objective=objective,
            run_id=run_id,
            max_tokens=max_tokens,
            temperature=temperature,
            state_root=tmp_path,
            runtime_layout=runtime_layout,
            kernel_ctx=kernel_ctx,
            client=FakeClient(),
            progress_callback=progress_callback,
        )

    monkeypatch.setattr(cli_mod, "execute_workflow", fake_execute_workflow)

    rc = cli_mod.main(
        [
            "dispatch",
            "--department",
            "game",
            "--skill",
            "game-core-loop-spec",
            "--objective",
            "Show terminal progress",
            "--execute",
        ]
    )
    captured = capsys.readouterr().out
    assert rc == 0
    assert "execution: stage=design provider=anthropic turns=3" in captured
    assert "progress: [1/3] game-systems-architect 正在处理 design" in captured
    assert "progress: [1/3] game-systems-architect 已完成 design" in captured
    assert "progress: [3/3] game-qa-lead 已完成 design" in captured
    assert "transcript_file:" in captured
    assert "final_output_file:" in captured
    assert "group_chat_file:" in captured


def test_department_agents_listing_excludes_skill_markers() -> None:
    company = load_company_config(repo_root())
    rows = list_agents(company, "game")
    assert rows
    assert all(not row.startswith("skills:") for row in rows)


def test_workflow_unknown_department_returns_controlled_error(capsys) -> None:
    rc = cli_mod.main(["workflow", "--department", "unknown"])
    captured = capsys.readouterr()
    assert rc == 2
    assert "Unknown department" in captured.out


def test_source_tree_module_entrypoint() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "opentower_cli", "hierarchy"],
        cwd=repo_root(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "OpenTower Reference Group" in proc.stdout


def test_skill_docs_and_required_docs_exist() -> None:
    root = repo_root()
    skills = load_skills_catalog(root)["skills"]
    for skill in skills:
        assert skill["command"] == f"/{skill['id']}"
        assert (root / ".claude" / "skills" / skill["id"] / "SKILL.md").exists()
    for rel_path in (
        ".claude/docs/agent-coordination-map.md",
        ".claude/docs/agent-upgrade-path.md",
        ".claude/docs/agentic-workflow-playbook.md",
        ".claude/docs/skills-reference.md",
    ):
        assert (root / rel_path).exists()


def test_platform_docs_and_schemas_exist_and_are_parseable() -> None:
    root = repo_root()
    docs = [
        "docs/platform/family-taxonomy.md",
        "docs/platform/reference-promotion.md",
        "docs/platform/architecture-discovery.md",
        "docs/platform/collaboration-kernel.md",
        "docs/platform/conflict-policy.md",
        "docs/platform/memory-model.md",
        "docs/platform/budget-policy.md",
        "docs/platform/evidence-gating.md",
        "docs/platform/artifact-registry.md",
        "docs/platform/lifecycle-control.md",
        "docs/platform/replay-recovery.md",
        "docs/platform/reference-operations.md",
        "docs/platform/rollout-gates.md",
        "docs/platform/platform-implementation-notes.md",
    ]
    schemas = [
        "docs/platform/schemas/architecture-discovery.json",
        "docs/platform/schemas/blueprint.json",
        "docs/platform/schemas/instance.json",
        "docs/platform/schemas/memory.json",
        "docs/platform/schemas/artifact.json",
        "docs/platform/schemas/budget.json",
        "docs/platform/schemas/conflict.json",
        "docs/platform/schemas/performance.json",
        "docs/platform/schemas/reorg.json",
    ]
    for rel_path in docs:
        assert (root / rel_path).exists()
    for rel_path in schemas:
        payload = json.loads((root / rel_path).read_text(encoding="utf-8"))
        assert payload["type"] == "object"
        assert payload.get("properties")


def test_discover_architecture_cli_is_deterministic(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    brief_path = write_json(
        tmp_path / "product-brief.json",
        {
            "company_name": "Signal Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
            "brief": "Build an interactive product platform with rapid telemetry loops.",
        },
    )

    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    first = json.loads(capsys.readouterr().out)
    assert rc == 0

    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    second = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert first == second
    assert first["selected_family"] == "interactive_product_studio"


def test_discover_architecture_distinguishes_supported_families(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    cases = [
        (
            "product.json",
            {
                "company_name": "Arc Loop",
                "business_type": "product",
                "delivery_model": "product",
                "regulation_level": "medium",
                "primary_artifacts": ["spec", "telemetry"],
            },
            "interactive_product_studio",
        ),
        (
            "regulated.json",
            {
                "company_name": "North Risk",
                "business_type": "regulated",
                "delivery_model": "regulated_analysis",
                "regulation_level": "high",
                "primary_artifacts": ["risk_report", "model"],
            },
            "regulated_analysis_risk",
        ),
        (
            "content.json",
            {
                "company_name": "Velvet Arc",
                "business_type": "content",
                "delivery_model": "studio",
                "regulation_level": "low",
                "primary_artifacts": ["script", "media"],
            },
            "narrative_content_studio",
        ),
    ]
    for filename, payload, expected_family in cases:
        brief_path = write_json(tmp_path / filename, payload)
        rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
        discovered = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert discovered["selected_family"] == expected_family


def test_discover_architecture_supports_default_bootstrap_reference_seeds_for_delivery_and_operations_families(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    cases = [
        (
            "delivery.json",
            {
                "company_name": "Northbound Delivery",
                "business_type": "delivery",
                "delivery_model": "project",
                "regulation_level": "medium",
                "primary_artifacts": ["proposal", "plan"],
            },
            "project_delivery_firm",
        ),
        (
            "operations.json",
            {
                "company_name": "Relay Ops",
                "business_type": "operations",
                "delivery_model": "operations",
                "regulation_level": "medium",
                "primary_artifacts": ["runbook", "dashboard"],
            },
            "operations_heavy_operator",
        ),
    ]
    expected_reference_ids = {
        "project_delivery_firm": "delivery-bootstrap-core-provisional-seed",
        "operations_heavy_operator": "operations-bootstrap-core-provisional-seed",
    }
    for filename, payload, expected_family in cases:
        brief_path = write_json(tmp_path / filename, payload)
        rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
        discovered = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert discovered["selected_family"] == expected_family
        assert discovered["matched_references"][0]["reference_id"] == expected_reference_ids[expected_family]
        assert discovered["matched_references"][0]["reference_level"] == "provisional_reference"


def test_create_company_supports_external_promoted_reference_packages_for_unseeded_families(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    write_json(
        tmp_path / "reference-library.json",
        {
            "references": [
                build_external_reference_package(
                    root=root,
                    base_department_id="game",
                    reference_id="external-delivery-reference",
                    source_department_id="external-delivery-core",
                    proposed_family="project_delivery_firm",
                    applicability_boundaries=["Only for project delivery firms."],
                ),
                build_external_reference_package(
                    root=root,
                    base_department_id="finance",
                    reference_id="external-operations-reference",
                    source_department_id="external-operations-core",
                    proposed_family="operations_heavy_operator",
                    applicability_boundaries=["Only for operations-heavy operators."],
                ),
            ]
        },
    )
    cases = [
        (
            "delivery-brief.json",
            {
                "company_name": "Northbound Delivery",
                "business_type": "delivery",
                "delivery_model": "project",
                "regulation_level": "medium",
                "primary_artifacts": ["proposal", "plan"],
                "constraints": {"reference_library_file": "reference-library.json"},
            },
            "project_delivery_firm",
            "external-delivery-reference",
            "northbound-delivery-delivery-core",
        ),
        (
            "operations-brief.json",
            {
                "company_name": "Relay Ops",
                "business_type": "operations",
                "delivery_model": "operations",
                "regulation_level": "medium",
                "primary_artifacts": ["runbook", "dashboard"],
                "constraints": {"reference_library_file": "reference-library.json"},
            },
            "operations_heavy_operator",
            "external-operations-reference",
            "relay-ops-operations-core",
        ),
    ]
    for filename, payload, expected_family, expected_reference_id, expected_department_id in cases:
        brief_path = write_json(tmp_path / filename, payload)
        output_path = tmp_path / f"{Path(filename).stem}-blueprint.json"
        rc = cli_mod.main(["create-company", "--brief-file", str(brief_path), "--dry-run", "--output", str(output_path)])
        blueprint = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert blueprint["selected_family"] == expected_family
        assert blueprint["primary_reference"]["reference_id"] == expected_reference_id
        assert blueprint["reference_source_department_id"].startswith("external-")
        assert blueprint["source_department_id"] == expected_department_id


def test_discover_architecture_falls_back_to_default_bootstrap_seed_when_external_reference_is_unmaterializable_for_delivery_family(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    broken_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="broken-delivery-reference",
        source_department_id="broken-delivery-core",
        proposed_family="project_delivery_firm",
        applicability_boundaries=["Only for project delivery firms."],
    )
    broken_reference["skill_catalog"] = {"skills": []}
    write_json(tmp_path / "reference-library.json", {"references": [broken_reference]})
    brief_path = write_json(
        tmp_path / "delivery-brief.json",
        {
            "company_name": "Northbound Delivery",
            "business_type": "delivery",
            "delivery_model": "project",
            "regulation_level": "medium",
            "primary_artifacts": ["proposal", "plan"],
            "constraints": {"reference_library_file": "reference-library.json"},
        },
    )

    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["selected_family"] == "project_delivery_firm"
    assert payload["matched_references"][0]["reference_id"] == "delivery-bootstrap-core-provisional-seed"
    assert all(row["reference_id"] != "broken-delivery-reference" for row in payload["matched_references"])


def test_discover_architecture_skips_unmaterializable_external_reference_when_lower_ranked_seed_is_usable(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    broken_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="broken-delivery-reference",
        source_department_id="broken-delivery-core",
        proposed_family="project_delivery_firm",
        applicability_boundaries=["Only for project delivery firms."],
        match_score=10.0,
    )
    broken_reference["skill_catalog"] = {"skills": []}
    usable_reference = build_external_reference_package(
        root=root,
        base_department_id="finance",
        reference_id="usable-delivery-reference",
        source_department_id="usable-delivery-core",
        proposed_family="project_delivery_firm",
        applicability_boundaries=["Only for project delivery firms."],
        match_score=9.0,
    )
    write_json(
        tmp_path / "reference-library.json",
        {"references": [broken_reference, usable_reference]},
    )
    brief_path = write_json(
        tmp_path / "delivery-brief.json",
        {
            "company_name": "Northbound Delivery",
            "business_type": "delivery",
            "delivery_model": "project",
            "regulation_level": "medium",
            "primary_artifacts": ["proposal", "plan"],
            "constraints": {"reference_library_file": "reference-library.json"},
        },
    )

    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["selected_family"] == "project_delivery_firm"
    assert payload["matched_references"][0]["reference_id"] == "usable-delivery-reference"
    assert all(row["reference_id"] != "broken-delivery-reference" for row in payload["matched_references"])


def test_dispatch_cli_allows_valid_small_generated_instance_from_self_contained_reference(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="tiny-delivery-reference",
        source_department_id="tiny-delivery-core",
        proposed_family="project_delivery_firm",
        applicability_boundaries=["Only for compact delivery firms."],
    )
    selected_phases = ["discover", "design", "build", "validate", "improve"]
    reference["skill_catalog"]["skills"] = [
        next(row for row in reference["skill_catalog"]["skills"] if row["phase"] == phase)
        for phase in selected_phases
    ]
    reference["skill_catalog"]["skills"][0]["summary"] = "Discovery: validate market fit\nKeep YAML-safe metadata."
    write_json(tmp_path / "tiny-reference-library.json", {"references": [reference]})

    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "TinyCo",
            "business_type": "delivery",
            "delivery_model": "project",
            "regulation_level": "medium",
            "primary_artifacts": ["proposal", "plan"],
            "constraints": {"reference_library_file": str(tmp_path / "tiny-reference-library.json")},
        },
        company_cfg=load_company_config(root),
        skills_cfg=load_skills_catalog(root),
    )
    assert len(blueprint["skill_catalog"]["skills"]) == 5

    from opentower_cli.company_builder import instantiate_company_from_blueprint

    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=tmp_path / "companies",
    )
    runtime_company, runtime_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    runtime_skill = runtime_skills["skills"][0]

    rc = cli_mod.main(
        [
            "dispatch",
            "--company-root",
            str(instance_root),
            "--department",
            runtime_skill["department"],
            "--skill",
            runtime_skill["id"],
            "--objective",
            "Dispatch tiny delivery workflow",
        ]
    )
    dispatch_output = capsys.readouterr().out
    assert rc == 0
    assert cli_output_value(dispatch_output, "department") == runtime_skill["department"]
    assert cli_output_value(dispatch_output, "skill") == runtime_skill["id"]


def test_discover_architecture_prefers_promoted_reference_over_provisional(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    write_json(
        tmp_path / "reference-library.json",
        {
            "references": [
                {
                    "reference_id": "signal-forge-promoted-reference",
                    "reference_level": "promoted_reference",
                    "source_department_id": "game",
                    "proposed_family": "interactive_product_studio",
                    "match_score": 9.5,
                    "adaptation_rationale": ["Promoted exemplar for telemetry-heavy product studios."],
                    "applicability_boundaries": ["Use for interactive product companies with rapid shipping loops."],
                }
            ]
        },
    )
    brief_path = write_json(
        tmp_path / "promoted-brief.json",
        {
            "company_name": "Signal Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
            "constraints": {
                "reference_library_file": "reference-library.json",
            },
        },
    )

    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["matched_references"][0]["reference_id"] == "signal-forge-promoted-reference"
    assert payload["matched_references"][0]["reference_level"] == "promoted_reference"
    assert payload["matched_references"][1]["reference_level"] == "provisional_reference"


def test_discover_architecture_filters_incompatible_promoted_reference(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    write_json(
        tmp_path / "reference-library.json",
        {
            "references": [
                build_external_reference_package(
                    root=root,
                    base_department_id="finance",
                    reference_id="blocked-regulated-reference",
                    source_department_id="external-risk-core",
                    proposed_family="regulated_analysis_risk",
                    applicability_boundaries=["Not for regulated or finance companies."],
                )
            ]
        },
    )
    brief_path = write_json(
        tmp_path / "regulated-brief.json",
        {
            "company_name": "North Risk",
            "business_type": "regulated",
            "delivery_model": "regulated_analysis",
            "regulation_level": "high",
            "primary_artifacts": ["risk_report", "model"],
            "constraints": {"reference_library_file": "reference-library.json"},
        },
    )

    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["selected_family"] == "regulated_analysis_risk"
    assert payload["matched_references"][0]["reference_id"] == "finance-provisional-seed"
    assert all(row["reference_id"] != "blocked-regulated-reference" for row in payload["matched_references"])


def test_promote_reference_cli_writes_versioned_snapshots_and_indexes(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Signal Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Promotion cycle one",
        skill_id=skill_id_a,
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Promotion cycle two",
        skill_id=skill_id_b,
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Promotion cycle three",
        skill_id=skill_id_a,
    )
    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "signal-forge-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-operator",
            "--signoff-rationale",
            "Three completed cycles across multiple workflow classes.",
            "--reusable-trait",
            "Telemetry-heavy product studio template",
            "--boundary",
            "Use for interactive product studios with rapid shipping loops.",
        ]
    )
    first_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    stored_reference = first_payload["reference"]
    assert stored_reference["reference_level"] == "promoted_reference"
    assert stored_reference["version"] == 1
    assert stored_reference["promotion_decision"]["thresholds"]["completed_cycles"]["actual"] == 3
    assert stored_reference["promotion_decision"]["thresholds"]["distinct_objective_or_scenario_classes"]["actual"] >= 2
    assert Path(stored_reference["snapshot_path"]).exists()

    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Promotion cycle four",
        skill_id=skill_id_b,
    )
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "signal-forge-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-operator",
            "--signoff-rationale",
            "Supersede the earlier exemplar with a newer promotion snapshot.",
        ]
    )
    second_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    second_reference = second_payload["reference"]
    assert second_reference["version"] == 2
    all_index = json.loads((library_root / "indexes" / "all.json").read_text(encoding="utf-8"))
    indexed_versions = [
        row for row in all_index["references"]
        if row["reference_id"] == "signal-forge-reference"
    ]
    assert {row["version"] for row in indexed_versions} == {1, 2}
    version_one = next(row for row in indexed_versions if row["version"] == 1)
    version_two = next(row for row in indexed_versions if row["version"] == 2)
    assert version_one["reference_status"] == "superseded"
    assert version_two["reference_status"] == "active"
    assert Path(version_one["snapshot_path"]).exists()
    assert Path(version_two["snapshot_path"]).exists()

    rc = cli_mod.main(
        [
            "show-reference",
            "--reference-id",
            "signal-forge-reference",
            "--library-root",
            str(library_root),
            "--include-superseded",
            "--version",
            "1",
        ]
    )
    superseded_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert superseded_payload["version"] == 1
    assert superseded_payload["reference_status"] == "superseded"


def test_store_reference_snapshot_rejects_promoted_reference_with_unmet_thresholds(tmp_path) -> None:
    root = repo_root()
    bad_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="invalid-promoted-reference",
        source_department_id="external-invalid-promoted",
        proposed_family="interactive_product_studio",
        applicability_boundaries=["Threshold enforcement test"],
    )
    bad_reference["promotion_decision"] = {
        "target_level": "promoted_reference",
        "status": "approved",
        "evaluated_at_utc": "2026-01-01T00:00:00+00:00",
        "thresholds": {
            "completed_cycles": {"required": 3, "actual": 1, "met": False},
            "distinct_objective_or_scenario_classes": {"required": 2, "actual": 1, "met": False},
        },
        "signoff": {"reviewer": "human-reviewer", "rationale": "This should still be rejected."},
    }

    with pytest.raises(ValueError, match="does not satisfy thresholds"):
        store_reference_snapshot(
            root=root,
            reference_payload=bad_reference,
            library_root=tmp_path / "reference-library",
        )


def test_store_reference_snapshot_rejects_promoted_alias_with_unmet_thresholds(tmp_path) -> None:
    root = repo_root()
    bad_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="invalid-promoted-alias-reference",
        source_department_id="external-invalid-promoted-alias",
        proposed_family="interactive_product_studio",
        applicability_boundaries=["Threshold enforcement alias test"],
    )
    bad_reference["reference_level"] = "promoted"
    bad_reference["promotion_decision"] = {
        "target_level": "promoted_reference",
        "status": "approved",
        "evaluated_at_utc": "2026-01-01T00:00:00+00:00",
        "thresholds": {
            "completed_cycles": {"required": 3, "actual": 1, "met": False},
            "distinct_objective_or_scenario_classes": {"required": 2, "actual": 1, "met": False},
        },
        "signoff": {"reviewer": "human-reviewer", "rationale": "Alias should still be rejected."},
    }

    with pytest.raises(ValueError, match="does not satisfy thresholds"):
        store_reference_snapshot(
            root=root,
            reference_payload=bad_reference,
            library_root=tmp_path / "reference-library",
        )


def test_store_reference_snapshot_keeps_active_promoted_reference_when_recording_provisional_version(tmp_path) -> None:
    root = repo_root()
    promoted_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="signal-forge-reference",
        source_department_id="external-signal-forge",
        proposed_family="interactive_product_studio",
        applicability_boundaries=["Promoted exemplar should remain active until a replacement promotion lands."],
    )
    promoted_reference["promotion_decision"] = {
        "target_level": "promoted_reference",
        "status": "approved",
        "evaluated_at_utc": "2026-01-01T00:00:00+00:00",
        "thresholds": {
            "completed_cycles": {"required": 3, "actual": 3, "met": True},
            "distinct_classes": {"required": 2, "actual": 2, "met": True},
            "evidence_completion_rate": {"required": 0.9, "actual": 0.95, "met": True},
        },
        "signoff": {"reviewer": "human-reviewer", "rationale": "Promote the active exemplar."},
    }
    store_reference_snapshot(
        root=root,
        reference_payload=promoted_reference,
        library_root=tmp_path / "reference-library",
    )

    provisional_reference = {
        **promoted_reference,
        "reference_level": "provisional_reference",
        "match_score": 6.5,
        "promotion_decision": {
            "target_level": "provisional_reference",
            "status": "recorded",
            "evaluated_at_utc": "2026-01-02T00:00:00+00:00",
        },
    }
    stored_provisional = store_reference_snapshot(
        root=root,
        reference_payload=provisional_reference,
        library_root=tmp_path / "reference-library",
    )

    all_index = json.loads((tmp_path / "reference-library" / "indexes" / "all.json").read_text(encoding="utf-8"))
    indexed_versions = [
        row for row in all_index["references"]
        if row["reference_id"] == "signal-forge-reference"
    ]
    promoted_version = next(row for row in indexed_versions if row["reference_level"] == "promoted_reference")
    provisional_version = next(row for row in indexed_versions if row["reference_level"] == "provisional_reference")

    assert promoted_version["version"] == 1
    assert promoted_version["reference_status"] == "active"
    assert provisional_version["version"] == stored_provisional["version"] == 2
    assert provisional_version["reference_status"] == "active"


def test_store_reference_snapshot_rejects_unsafe_reference_id(tmp_path) -> None:
    root = repo_root()
    bad_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="../escape-reference",
        source_department_id="external-escape-reference",
        proposed_family="interactive_product_studio",
        applicability_boundaries=["Unsafe reference id should be rejected before snapshot writes."],
    )

    with pytest.raises(ValueError, match="reference_id must be a single relative path component"):
        store_reference_snapshot(
            root=root,
            reference_payload=bad_reference,
            library_root=tmp_path / "reference-library",
        )

    assert not (tmp_path / "escape-reference").exists()


def test_references_and_show_reference_cli_surface_authoritative_entries(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Northbound Pixels",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    for objective, skill_id in [
        ("Northbound promotion one", skill_id_a),
        ("Northbound promotion two", skill_id_b),
        ("Northbound promotion three", skill_id_a),
    ]:
        complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "northbound-pixels-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Meets the promotion bar for a reusable product-studio exemplar.",
        ]
    )
    assert rc == 0
    capsys.readouterr()

    rc = cli_mod.main(["references", "--library-root", str(library_root)])
    references_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert any(row["reference_id"] == "northbound-pixels-reference" for row in references_payload["references"])
    assert any(row["reference_id"] == "game-provisional-seed" for row in references_payload["references"])

    rc = cli_mod.main(
        [
            "show-reference",
            "--reference-id",
            "northbound-pixels-reference",
            "--library-root",
            str(library_root),
            "--authoritative-only",
        ]
    )
    shown_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert shown_payload["reference_id"] == "northbound-pixels-reference"
    assert shown_payload["reference_level"] == "promoted_reference"
    assert shown_payload["promotion_decision"]["signoff"]["reviewer"] == "human-reviewer"


def test_reference_cli_resolves_reference_file_relative_to_repo_root(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    reference_dir = root / "_tmp_reference_relative"
    reference_file = reference_dir / "external-reference.json"
    reference_dir.mkdir(parents=True, exist_ok=True)
    write_json(
        reference_file,
        {
            "references": [
                build_external_reference_package(
                    root=root,
                    base_department_id="game",
                    reference_id="external-relative-reference",
                    source_department_id="external-game-studio",
                    proposed_family="interactive_product_studio",
                    applicability_boundaries=["Relative path resolution test"],
                )
            ]
        },
    )

    try:
        monkeypatch.chdir(tmp_path)
        rc = cli_mod.main(["references", "--reference-file", reference_file.relative_to(root).as_posix()])
        payload = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert any(row["reference_id"] == "external-relative-reference" for row in payload["references"])
    finally:
        if reference_file.exists():
            reference_file.unlink()
        if reference_dir.exists():
            reference_dir.rmdir()


def test_show_reference_authoritative_only_ignores_reference_file(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    reference_file = write_json(
        tmp_path / "external-reference.json",
        {
            "references": [
                build_external_reference_package(
                    root=repo_root(),
                    base_department_id="game",
                    reference_id="external-only-reference",
                    source_department_id="external-game-studio",
                    proposed_family="interactive_product_studio",
                    applicability_boundaries=["authoritative-only should ignore reference files"],
                )
            ]
        },
    )

    rc = cli_mod.main(
        [
            "show-reference",
            "--reference-id",
            "external-only-reference",
            "--reference-file",
            str(reference_file),
            "--authoritative-only",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 2
    assert "Reference not found: external-only-reference" in captured.out


def test_discover_architecture_prefers_authoritative_reference_library_root(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Kernel Atlas",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    for objective, skill_id in [
        ("Atlas cycle one", skill_id_a),
        ("Atlas cycle two", skill_id_b),
        ("Atlas cycle three", skill_id_a),
    ]:
        complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "kernel-atlas-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Authoritative promoted exemplar for product companies.",
        ]
    )
    assert rc == 0
    capsys.readouterr()

    brief_path = write_json(
        tmp_path / "authoritative-brief.json",
        {
            "company_name": "Kernel Atlas Labs",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
            "constraints": {"reference_library_root": str(library_root)},
        },
    )
    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["matched_references"][0]["reference_id"] == "kernel-atlas-reference"
    assert payload["matched_references"][0]["source_kind"] == "authoritative_library"
    assert payload["matched_references"][0]["reference_level"] == "promoted_reference"
    assert any("Kernel Atlas Labs" in line for line in payload["matched_references"][0]["adaptation_rationale"])
    assert payload["matched_references"][1]["reference_level"] == "provisional_reference"


def test_reference_reuse_persists_target_specific_adaptation_rationale(tmp_path, capsys) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Adapt Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    for objective, skill_id in [
        ("Adapt cycle one", skill_id_a),
        ("Adapt cycle two", skill_id_b),
        ("Adapt cycle three", skill_id_a),
    ]:
        complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "adapt-forge-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Reusable exemplar for adaptation-rationale coverage.",
        ]
    )
    assert rc == 0
    capsys.readouterr()

    company = load_company_config(root)
    skills = load_skills_catalog(root)
    brief = {
        "company_name": "Adapt Forge Labs",
        "business_type": "product",
        "delivery_model": "platform",
        "regulation_level": "medium",
        "primary_artifacts": ["spec", "telemetry", "prototype"],
        "constraints": {"reference_library_root": str(library_root)},
    }
    discovery = discover_company_architecture(
        root=root,
        brief=brief,
        company_cfg=company,
        skills_cfg=skills,
    )
    matched = discovery["matched_references"][0]
    assert matched["reference_id"] == "adapt-forge-reference"
    assert matched["adaptation_rationale"] != matched["reusable_traits"]
    assert any("Adapt Forge Labs" in line for line in matched["adaptation_rationale"])
    assert any("spec, telemetry, prototype" in line for line in matched["adaptation_rationale"])

    blueprint = build_company_blueprint(
        root=root,
        brief=brief,
        company_cfg=company,
        skills_cfg=skills,
    )
    assert blueprint["primary_reference"]["reference_id"] == "adapt-forge-reference"
    assert blueprint["primary_reference"]["adaptation_rationale"] == matched["adaptation_rationale"]

    from opentower_cli.company_builder import instantiate_company_from_blueprint

    materialized_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=tmp_path / "materialized",
        company_id="adapt-forge-labs",
    )
    reference_match = json.loads((materialized_root / "compatibility" / "reference-match.json").read_text(encoding="utf-8"))
    assert reference_match["primary_reference"]["adaptation_rationale"] == blueprint["primary_reference"]["adaptation_rationale"]
    assert reference_match["matched_references"][0]["adaptation_rationale"] == matched["adaptation_rationale"]


def test_instantiate_company_rewrites_internal_ids_when_company_id_is_overridden(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "OrigCo",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )

    from opentower_cli.company_builder import instantiate_company_from_blueprint

    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=tmp_path / "materialized",
        company_id="custom-id",
    )
    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    department = instance_company["departments"][0]
    skill_cfg = instance_skills["skills"][0]

    assert json.loads((instance_root / "instance.json").read_text(encoding="utf-8"))["company_id"] == "custom-id"
    assert json.loads((instance_root / "blueprint.json").read_text(encoding="utf-8"))["blueprint_id"] == "blueprint-custom-id-v1"
    assert department["id"].startswith("custom-id-")
    assert skill_cfg["id"].startswith("custom-id-")
    assert skill_cfg["department"] == department["id"]
    assert skill_cfg["loop_id"].startswith("custom-id-")

    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=department["id"],
        skill_id=skill_cfg["id"],
        objective="Dispatch overridden instance ids",
        root=root,
        runtime_layout=instance_runtime_layout(instance_root),
    )
    assert dispatch_result.department == department["id"]
    assert dispatch_result.skill_id == skill_cfg["id"]


def test_instantiate_company_rejects_generated_blueprint_missing_runtime_definitions(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Broken Runtime Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    blueprint.pop("generated_definitions", None)

    from opentower_cli.company_builder import instantiate_company_from_blueprint

    with pytest.raises(ValueError, match="Invalid blueprint runtime"):
        instantiate_company_from_blueprint(
            root=root,
            blueprint=blueprint,
            output_root=tmp_path / "materialized",
            company_id="broken-runtime",
        )


def test_instantiate_company_validates_runtime_within_output_root(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_builder as company_builder_mod
    from opentower_cli.company_builder import instantiate_company_from_blueprint

    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Output Root Validation Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    output_root = tmp_path / "materialized"
    staged_dirs: list[Path] = []

    def fake_create_validation_staging_root(parent: Path, *, prefix: str) -> Path:
        assert parent.resolve() == output_root.resolve()
        candidate = parent / f"{prefix}fixture-{len(staged_dirs)}"
        candidate.mkdir(parents=True, exist_ok=False)
        staged_dirs.append(candidate)
        return candidate

    monkeypatch.setattr(
        company_builder_mod,
        "_create_validation_staging_root",
        fake_create_validation_staging_root,
    )
    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=output_root,
        company_id="output-root-validation",
    )

    assert instance_root.exists()
    assert instance_root.parent == output_root
    assert staged_dirs
    assert all(not path.exists() for path in staged_dirs)
    assert not list(output_root.glob(".opentower-blueprint-validate-*"))


def test_promote_reference_ignores_incomplete_runs_outside_selected_evidence_window(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Windowed Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    selected_run_ids: list[str] = []
    for objective, skill_id in [
        ("Windowed cycle one", skill_id_a),
        ("Windowed cycle two", skill_id_b),
        ("Windowed cycle three", skill_id_a),
    ]:
        _skill_cfg, run_id, _evidence_ids = complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
        selected_run_ids.append(run_id)

    incomplete_skill = next(row for row in instance_skills["skills"] if row["id"] == skill_id_b)
    dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=incomplete_skill["department"],
        skill_id=incomplete_skill["id"],
        objective="Unselected incomplete run should not distort promotion evidence.",
        root=root,
        runtime_layout=instance_runtime_layout(instance_root),
    )

    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "windowed-forge-reference",
            "--library-root",
            str(library_root),
            "--run-id",
            selected_run_ids[0],
            "--run-id",
            selected_run_ids[1],
            "--run-id",
            selected_run_ids[2],
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Only the selected completed runs should define the promotion evidence window.",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["reference"]["promotion_decision"]["thresholds"]["evidence_completion_rate"]["actual"] == 1.0
    assert payload["reference"]["evidence_summary"]["observed_cycle_count"] == 3


def test_promote_reference_rejects_incomplete_selected_evidence_window(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Incomplete Window Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    selected_run_ids: list[str] = []
    for objective, skill_id in [
        ("Incomplete window cycle one", skill_id_a),
        ("Incomplete window cycle two", skill_id_b),
        ("Incomplete window cycle three", skill_id_a),
    ]:
        _skill_cfg, run_id, _evidence_ids = complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
        selected_run_ids.append(run_id)

    incomplete_skill = next(row for row in instance_skills["skills"] if row["id"] == skill_id_b)
    incomplete_dispatch = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=incomplete_skill["department"],
        skill_id=incomplete_skill["id"],
        objective="Selected incomplete run must fail promotion evidence threshold.",
        root=root,
        runtime_layout=instance_runtime_layout(instance_root),
    )
    selected_run_ids.append(incomplete_dispatch.run_id)

    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "incomplete-window-reference",
            "--library-root",
            str(library_root),
            "--run-id",
            selected_run_ids[0],
            "--run-id",
            selected_run_ids[1],
            "--run-id",
            selected_run_ids[2],
            "--run-id",
            selected_run_ids[3],
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "The selected evidence window includes an incomplete run and should fail.",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 2
    assert "evidence_completion_rate" in captured.out


def test_promote_reference_ignores_unselected_p1_incident_when_run_scope_is_explicit(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Risky Pixels",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    safe_run_ids: list[str] = []
    for objective, skill_id in [
        ("Risky cycle one", skill_id_a),
        ("Risky cycle two", skill_id_b),
        ("Risky cycle three", skill_id_a),
    ]:
        _skill_cfg, run_id, _evidence_ids = complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
        safe_run_ids.append(run_id)

    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    incident_artifact_path = tmp_path / "unsupported-claim.md"
    incident_artifact_path.write_text("unsupported claim\n", encoding="utf-8")
    artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=incident_artifact_path,
        lineage={"run_id": "manual-claim-run", "kind": "claim-evidence"},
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
                    "claim_id": "unsupported-promotion-claim",
                    "claim": "A blocked safety claim should stop promotion.",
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
    assert blocked["state"] == "blocked"

    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "risky-pixels-reference",
            "--library-root",
            str(library_root),
            "--run-id",
            safe_run_ids[0],
            "--run-id",
            safe_run_ids[1],
            "--run-id",
            safe_run_ids[2],
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Should still be rejected because an unselected run has a P1 safety incident.",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert payload["reference"]["promotion_decision"]["thresholds"]["unresolved_p1_governance_or_safety_incident"]["actual"] == 0
    assert payload["reference"]["provenance"]["blocking_incident_ids"] == []


def test_promote_reference_defaults_to_active_org_version_after_reorg(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Scoped Promotion Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Scoped cycle one",
        skill_id=skill_id_a,
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Scoped cycle two",
        skill_id=skill_id_b,
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Scoped cycle three",
        skill_id=skill_id_a,
    )

    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        ctx,
        actor="scoped-promotion-analyst",
        change_type="boundary_change",
        rationale="Create a post-launch operations pod before another promotion snapshot.",
        expected_kpi_impact={"throughput_delta": 0.1},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": {
                **current_org["data"]["org_graph"],
                "departments": [
                    *current_org["data"]["org_graph"]["departments"],
                    {
                        "department_id": "post-launch-ops",
                        "name": "Post Launch Ops",
                        "owner": ctx.owner_role,
                        "agents": [ctx.owner_role],
                    },
                ],
            },
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="scoped-promotion-reviewer",
        rationale="Approved for org-version scoped promotion coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="scoped-promotion-operator")

    library_root = tmp_path / "scoped-promotion-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "scoped-promotion-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Only active-org runs should count by default.",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 2
    assert "Reference promotion requires at least one recorded run in the materialized company" in captured.out


def test_promote_reference_with_run_ids_uses_snapshot_org_version(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Historical Reference Forge",
    )
    original_skill = instance_skills["skills"][0]
    original_summary = original_skill["summary"]
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    selected_run_ids: list[str] = []
    for objective, skill_id in (
        ("Historical cycle one", skill_id_a),
        ("Historical cycle two", skill_id_b),
        ("Historical cycle three", skill_id_a),
    ):
        _skill_cfg, run_id, _evidence_ids = complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
        selected_run_ids.append(run_id)

    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    updated_skills = [
        {
            **row,
            "summary": "V2-only summary that should not leak into historical promotions",
        }
        if row["id"] == original_skill["id"]
        else row
        for row in instance_skills["skills"]
    ]
    proposal = propose_reorg(
        ctx,
        actor="historical-reference-analyst",
        change_type="workflow_rewire",
        rationale="Update the live skill catalog while preserving historical reference promotion fidelity.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="historical-reference-reviewer",
        rationale="Approved for historical reference snapshot coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="historical-reference-operator")

    library_root = tmp_path / "historical-reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "historical-reference",
            "--library-root",
            str(library_root),
            "--run-id",
            selected_run_ids[0],
            "--run-id",
            selected_run_ids[1],
            "--run-id",
            selected_run_ids[2],
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Historical runs should snapshot their original org version.",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["reference"]["provenance"]["org_version_id"] == "v1"
    promoted_skill = next(
        row for row in payload["reference"]["skill_catalog"]["skills"]
        if row["id"] == original_skill["id"]
    )
    assert promoted_skill["summary"] == original_summary


def test_inspect_run_and_review_evidence_cli(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Evidence CLI Forge",
    )

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\ncli evidence turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 30},
                raw={},
            )

    skill_cfg, dispatch_result, evidence_ids = prepare_reviewable_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Review evidence through the CLI surface",
        client=FakeClient(),
    )

    rc = cli_mod.main(["inspect-run", "--company-root", str(instance_root), "--run-id", dispatch_result.run_id])
    inspect_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert inspect_payload["run_id"] == dispatch_result.run_id
    assert inspect_payload["run_record"]["data"]["review_status"] in {"awaiting_evidence", "pending_review"}
    assert inspect_payload["checkpoints"]

    for review_kind in skill_cfg.get("stage_required_reviews", []):
        argv = [
            "review-evidence",
            "--company-root",
            str(instance_root),
            "--run-id",
            dispatch_result.run_id,
            "--review-kind",
            review_kind,
            "--reviewer",
            f"{review_kind}-reviewer",
            "--rationale",
            f"{review_kind} approved through CLI.",
            "--approve",
        ]
        for artifact_id in evidence_ids:
            argv.extend(["--artifact-id", artifact_id])
        rc = cli_mod.main(argv)
        review_payload = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert review_payload["approval"]["data"]["status"] == "approved"

    rc = cli_mod.main(["inspect-run", "--company-root", str(instance_root), "--run-id", dispatch_result.run_id])
    final_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert final_payload["run_record"]["data"]["completion_state"] == "completed"
    assert final_payload["run_record"]["data"]["review_status"] == "approved"
    assert len(final_payload["approval_records"]) == len(skill_cfg.get("stage_required_reviews", []))


def test_api_server_exposes_json_control_plane(tmp_path) -> None:
    root = repo_root()
    status, health = api_json(root, "GET", "/health")
    assert status == 200
    assert health["status"] == "ok"

    brief = {
        "company_name": "API Forge",
        "business_type": "product",
        "delivery_model": "platform",
        "regulation_level": "medium",
        "primary_artifacts": ["spec", "telemetry", "prototype"],
    }
    status, discovery = api_json(root, "POST", "/discover-architecture", {"brief": brief})
    assert status == 200
    assert discovery["selected_family"] == "interactive_product_studio"

    status, blueprint = api_json(root, "POST", "/create-company", {"brief": brief})
    assert status == 200
    assert blueprint["selected_family"] == "interactive_product_studio"

    status, instance_payload = api_json(
        root,
        "POST",
        "/instantiate-company",
        {"blueprint": blueprint, "company_id": "api-forge", "output_dir": str(tmp_path / "api-company")},
    )
    assert status == 200
    instance_root = Path(instance_payload["instance_root"])
    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\napi evidence turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 30},
                raw={},
            )

    skill_cfg, dispatch_result, evidence_ids = prepare_reviewable_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Exercise API control plane",
        client=FakeClient(),
    )

    status, run_payload = api_json(root, "GET", f"/runs/{dispatch_result.run_id}?company_root={instance_root.as_posix()}")
    assert status == 200
    assert run_payload["run_record"]["data"]["review_status"] in {"awaiting_evidence", "pending_review"}

    for review_kind in skill_cfg.get("stage_required_reviews", []):
        status, review_payload = api_json(
            root,
            "POST",
            "/review-evidence",
            {
                "company_root": instance_root.as_posix(),
                "run_id": dispatch_result.run_id,
                "review_kind": review_kind,
                "reviewer": f"api-{review_kind}-reviewer",
                "rationale": f"{review_kind} approved through API.",
                "artifact_ids": evidence_ids,
                "approve": True,
            },
        )
        assert status == 200
        assert review_payload["approval"]["data"]["status"] == "approved"

    status, memory_payload = api_json(root, "GET", f"/memory?company_root={instance_root.as_posix()}&layer=working")
    assert status == 200
    assert memory_payload["entries"]

    status, budget_payload = api_json(root, "GET", f"/budget?company_root={instance_root.as_posix()}")
    assert status == 200
    assert budget_payload["entries"]

    status, artifact_payload = api_json(root, "GET", f"/artifacts?company_root={instance_root.as_posix()}")
    assert status == 200
    assert artifact_payload["entries"]

    status, performance_payload = api_json(root, "GET", f"/performance?company_root={instance_root.as_posix()}")
    assert status == 200
    assert performance_payload["entries"]

    status, governance_proposal = api_json(
        root,
        "POST",
        "/governance/propose-write",
        {
            "company_root": instance_root.as_posix(),
            "subject_type": "policy_record",
            "subject_id": "policy-company-default",
            "actor": "api-governance-operator",
            "rationale": "Route policy changes through the API governance control plane.",
            "state": "active",
            "data": {
                "policy_constraints": {"memory_policy": "API-governed semantic rules."},
                "evidence_contract": {"required_artifacts": ["audit-log"]},
                "operating_loops": ["backlog", "review"],
            },
        },
    )
    assert status == 200
    assert governance_proposal["status"] == "pending_approval"

    status, governance_review = api_json(
        root,
        "POST",
        "/governance/review-write",
        {
            "company_root": instance_root.as_posix(),
            "proposal_id": governance_proposal["proposal_id"],
            "reviewer": "api-governance-reviewer",
            "rationale": "Approve the API-governed policy update.",
            "artifact_ids": [],
            "approve": True,
        },
    )
    assert status == 200
    assert governance_review["status"] == "approved"
    assert governance_review["approval_record_id"]

    status, provisional_payload = api_json(
        root,
        "POST",
        "/promote-reference",
        {
            "company_root": instance_root.as_posix(),
            "level": "provisional",
            "reference_id": "api-forge-reference",
            "library_root": str(tmp_path / "api-library"),
        },
    )
    assert status == 200
    assert provisional_payload["reference"]["reference_level"] == "provisional_reference"

    api_library_root = (tmp_path / "api-library").as_posix()
    status, references_payload = api_json(root, "GET", f"/references?library_root={api_library_root}")
    assert status == 200
    assert any(row["reference_id"] == "api-forge-reference" for row in references_payload["references"])

    status, reference_payload = api_json(
        root,
        "GET",
        f"/references/api-forge-reference?library_root={api_library_root}&authoritative_only=true",
    )
    assert status == 200
    assert reference_payload["reference_id"] == "api-forge-reference"

    api_reference_file = write_json(
        tmp_path / "api-reference-file.json",
        {
            "references": [
                build_external_reference_package(
                    root=root,
                    base_department_id="game",
                    reference_id="api-file-only-reference",
                    source_department_id="api-external-game-studio",
                    proposed_family="interactive_product_studio",
                    applicability_boundaries=["authoritative-only should ignore external reference files"],
                )
            ]
        },
    )
    status, missing_reference_payload = api_json(
        root,
        "GET",
        f"/references/api-file-only-reference?library_root={api_library_root}&reference_file={api_reference_file.as_posix()}&authoritative_only=true",
    )
    assert status == 400
    assert missing_reference_payload["error"] == "Reference not found: api-file-only-reference"

    status, checkpoint_payload = api_json(
        root,
        "GET",
        f"/checkpoints?company_root={instance_root.as_posix()}&run_id={dispatch_result.run_id}",
    )
    assert status == 200
    assert checkpoint_payload["entries"]

    status, incident_payload = api_json(
        root,
        "GET",
        f"/incidents?company_root={instance_root.as_posix()}&run_id={dispatch_result.run_id}",
    )
    assert status == 200
    assert incident_payload["entries"] == []


def test_api_server_exposes_overview_company_workflows_and_agents_for_instance(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Overview API Forge",
    )
    skill_cfg, run_id, evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Populate overview snapshot with reviewed evidence",
    )

    status, company_payload = api_json(root, "GET", f"/company?company_root={instance_root.as_posix()}")
    assert status == 200
    assert company_payload["mode"] == "instance"
    assert company_payload["company_root"] == instance_root.as_posix()
    assert company_payload["company"]["name"] == instance_company["company"]["name"]
    assert any(row["department_id"] == skill_cfg["department"] for row in company_payload["departments"])

    status, workflows_payload = api_json(
        root,
        "GET",
        f"/workflows?company_root={instance_root.as_posix()}&department={skill_cfg['department']}",
    )
    assert status == 200
    assert workflows_payload["entries"]
    assert any(row["skill_id"] == skill_cfg["id"] for row in workflows_payload["entries"])
    assert all(row["department"] == skill_cfg["department"] for row in workflows_payload["entries"])

    status, agents_payload = api_json(
        root,
        "GET",
        f"/agents?company_root={instance_root.as_posix()}&department={skill_cfg['department']}",
    )
    assert status == 200
    assert agents_payload["entries"]
    assert agents_payload["generated_at_utc"] is not None
    assert any(row["agent_id"] in skill_cfg["default_agents"] for row in agents_payload["entries"])
    agent_rows = {row["agent_id"]: row for row in agents_payload["entries"]}
    observed_default_agents = [agent_rows[agent_id] for agent_id in skill_cfg["default_agents"] if agent_id in agent_rows]
    assert observed_default_agents
    for row in observed_default_agents:
        assert row["current_state"] in {"recent", "active"}
        assert row["last_seen_run_id"] == run_id
        assert row["last_seen_department_id"] == skill_cfg["department"]
        assert row["last_seen_skill_id"] == skill_cfg["id"]
        assert row["last_seen_phase"] == skill_cfg["phase"]
        assert row["last_seen_at_utc"] is not None
        assert row["recent_review_status"] == "approved"
        assert row["recent_completion_state"] == "completed"
    department_owner = next(
        row["owner"] for row in company_payload["departments"]
        if row["department_id"] == skill_cfg["department"]
    )
    assert agent_rows[department_owner]["is_department_owner"] is True

    status, overview_payload = api_json(root, "GET", f"/overview?company_root={instance_root.as_posix()}&limit=3")
    assert status == 200
    assert overview_payload["status"] == "ok"
    assert overview_payload["mode"] == "instance"
    assert overview_payload["company_root"] == instance_root.as_posix()
    assert overview_payload["counts"]["runs"] >= 1
    assert overview_payload["counts"]["artifacts"] >= len(evidence_ids)
    assert overview_payload["latest_runs"]
    assert overview_payload["latest_runs"][0]["run_id"] == run_id
    assert overview_payload["latest_runs"][0]["department"] == skill_cfg["department"]
    assert overview_payload["latest_runs"][0]["artifact_count"] >= len(evidence_ids)
    assert any(row["department_id"] == skill_cfg["department"] and row["latest_run_id"] == run_id for row in overview_payload["departments"])
    assert overview_payload["artifacts"]["count"] >= len(evidence_ids)
    assert overview_payload["performance"]["company"] is not None
    assert overview_payload["performance"]["top_agents"]
    assert any(
        row["scope_id"] in skill_cfg["default_agents"]
        and row["current_state"] in {"recent", "active"}
        and row["last_seen_run_id"] == run_id
        and row["recent_review_status"] == "approved"
        for row in overview_payload["performance"]["top_agents"]
    )


def test_cli_serve_api_command_forwards_to_api_server_main(monkeypatch) -> None:
    from opentower_cli import api_server as api_server_mod

    observed: dict[str, Any] = {}

    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())

    def fake_api_main(argv=None):
        observed["argv"] = list(argv or [])
        return 0

    monkeypatch.setattr(api_server_mod, "main", fake_api_main)

    rc = cli_mod.main(["serve-api", "--host", "0.0.0.0", "--port", "9001"])

    assert rc == 0
    assert observed["argv"] == [
        "--host",
        "0.0.0.0",
        "--port",
        "9001",
        "--repo-root",
        str(repo_root()),
    ]


def test_api_dispatch_execute_uses_dispatched_org_version_after_reorg(tmp_path, monkeypatch) -> None:
    from opentower_cli import api_server as api_server_mod
    from opentower_cli import runtime_service as runtime_service_mod

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="API Dispatch Reorg Forge",
    )
    skill_cfg, _reviewed_run_id, _evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before API dispatch reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    renamed_skill = {
        **skill_cfg,
        "id": f"{skill_cfg['id']}-v2",
        "command": f"/{skill_cfg['id']}-v2",
        "source_skill_id": str(skill_cfg.get("source_skill_id", "")).strip() or skill_cfg["id"],
    }
    updated_skills = [
        renamed_skill if row["id"] == skill_cfg["id"] else row
        for row in instance_skills["skills"]
    ]
    proposal = propose_reorg(
        ctx,
        actor="api-dispatch-reorg-analyst",
        change_type="workflow_rewire",
        rationale="Rename the live skill after API dispatch and verify execute stays pinned to the dispatched snapshot.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
            "blueprint_overrides": {"skills": [row["id"] for row in updated_skills]},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="api-dispatch-reorg-reviewer",
        rationale="Approved for API dispatch org-version coverage.",
        approve=True,
    )

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\napi dispatch turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 40, "output_tokens": 20},
                raw={},
            )

    observed: dict[str, Any] = {}
    real_execute_workflow = runtime_service_mod.execute_workflow

    def fake_dispatch(**kwargs: Any):
        result = dispatch(**kwargs)
        apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="api-dispatch-reorg-operator")
        return result

    def fake_execute_workflow(
        *,
        repo_root: Path,
        company_cfg: dict[str, Any],
        skill_cfg: dict[str, Any],
        department: str,
        objective: str,
        run_id: str,
        max_tokens: int = 1400,
        temperature: float = 0.2,
        runtime_layout=None,
        kernel_ctx=None,
        **_: Any,
    ):
        observed["org_version_id"] = getattr(kernel_ctx, "org_version_id", None)
        observed["provider"] = __import__("os").environ.get("OPENTOWER_MODEL_PROVIDER", "")
        observed["model"] = __import__("os").environ.get("OPENTOWER_OPENAI_MODEL", "")
        observed["api_base_url"] = __import__("os").environ.get("OPENTOWER_OPENAI_BASE_URL", "")
        observed["preferred_api_key"] = __import__("os").environ.get("OPENTOWER_OPENAI_API_KEY", "")
        observed["api_key"] = __import__("os").environ.get("OPENAI_API_KEY", "")
        return real_execute_workflow(
            repo_root=repo_root,
            company_cfg=company_cfg,
            skill_cfg=skill_cfg,
            department=department,
            objective=objective,
            run_id=run_id,
            max_tokens=max_tokens,
            temperature=temperature,
            runtime_layout=runtime_layout,
            kernel_ctx=kernel_ctx,
            client=FakeClient(),
        )

    monkeypatch.setattr(runtime_service_mod, "dispatch", fake_dispatch)
    monkeypatch.setattr(runtime_service_mod, "execute_workflow", fake_execute_workflow)
    monkeypatch.setenv("OPENTOWER_OPENAI_API_KEY", "stale-key")

    payload = api_server_mod._prepare_dispatch_result(
        root=root,
        payload={
            "company_root": instance_root.as_posix(),
            "department": skill_cfg["department"],
            "skill_id": skill_cfg["id"],
            "objective": "Pin API dispatch execute to dispatched org version",
            "execute": True,
            "provider": "openai-compatible",
            "model": "qwen3.5:397b-cloud",
            "api_base_url": "https://example.com/v1",
            "api_key": "sk-test",
        },
    )
    assert observed["org_version_id"] == "v1"
    assert observed["provider"] == "openai-compatible"
    assert observed["model"] == "qwen3.5:397b-cloud"
    assert observed["api_base_url"] == "https://example.com/v1"
    assert observed["preferred_api_key"] == "sk-test"
    assert observed["api_key"] == "sk-test"

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_ctx = load_or_init_kernel(layout, reloaded_company)
    run_record = json.loads(reloaded_ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{payload['run_id']}"]
    assert run_record["org_version_id"] == "v1"
    assert run_record["data"]["skill_id"] == skill_cfg["id"]


def test_api_repo_global_follow_up_routes_use_repo_kernel(tmp_path) -> None:
    import shutil

    from opentower_cli.collaboration_kernel import create_approval_request
    from opentower_cli.runtime_layout import repo_runtime_layout

    source_root = repo_root()
    root = tmp_path / "repo-global"
    shutil.copytree(source_root / ".claude", root / ".claude")
    shutil.copytree(source_root / "org", root / "org")

    company = load_company_config(root)
    skills = load_skills_catalog(root)
    skill_cfg = next(
        row for row in skills["skills"]
        if row["department"] == "game" and row["id"] == "game-concept-lab"
    )

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nrepo global turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 40, "output_tokens": 20},
                raw={},
            )

    dispatch_result = dispatch(
        company_cfg=company,
        skills_cfg=skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Seed repo-global API run",
        root=root,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Seed repo-global API run",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
    )

    layout = repo_runtime_layout(root)
    ctx = load_or_init_kernel(layout, company)
    review_run_id = "repo-review-run"
    artifact_path = tmp_path / "repo-review-loop-spec.md"
    artifact_path.write_text("repo loop spec\n", encoding="utf-8")
    artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=artifact_path,
        lineage={"run_id": review_run_id, "kind": "review-evidence", "evidence_key": "loop_spec"},
        actor=ctx.owner_role,
    )
    upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id=f"run-{review_run_id}",
        owner_role=ctx.owner_role,
        actor=ctx.owner_role,
        state="review_required",
        provenance={
            "run_id": review_run_id,
            "skill_id": "game-concept-lab",
            "workflow_type": "discover",
            "semantic_retrieval_id": "retrieval-repo-review-run",
            "artifact_ids": [artifact["artifact_id"]],
        },
        data={
            "run_id": review_run_id,
            "completion_state": "review_required",
            "required_evidence": ["loop_spec"],
            "attached_artifact_ids": [artifact["artifact_id"]],
            "review_status": "pending_review",
            "stage_required_artifacts": ["loop_spec"],
            "stage_required_reviews": ["design_review"],
            "policy_check_results": {
                "schema_valid": True,
                "evidence_complete": True,
                "reviews_complete": False,
                "budget_ok": True,
                "budget_states": {},
            },
        },
    )
    create_approval_request(
        ctx,
        subject_type="run_outcome",
        subject_id=review_run_id,
        owner_role=ctx.owner_role,
        actor=ctx.owner_role,
        rationale="Repo-global review required.",
        required_artifact_ids=[artifact["artifact_id"]],
        review_kind="design_review",
    )
    upsert_authoritative_record(
        ctx,
        record_type="policy_record",
        record_id="policy-company-default",
        owner_role=ctx.owner_role,
        actor=ctx.owner_role,
        state="active",
        provenance={"source": "repo-global-api-test"},
        data={
            "policy_constraints": {"memory_policy": "repo-global baseline"},
            "evidence_contract": {"required_artifacts": []},
            "operating_loops": ["backlog", "review"],
        },
        bypass_conflict_check=True,
        governed_write=True,
    )

    status, run_payload = api_json(root, "GET", f"/runs/{dispatch_result.run_id}")
    assert status == 200
    assert run_payload["run_id"] == dispatch_result.run_id

    status, review_payload = api_json(
        root,
        "POST",
        "/review-evidence",
        {
            "run_id": review_run_id,
            "review_kind": "design_review",
            "reviewer": "repo-global-reviewer",
            "rationale": "Approve repo-global evidence through the API.",
            "artifact_ids": [artifact["artifact_id"]],
            "approve": True,
        },
    )
    assert status == 200
    assert review_payload["approval"]["data"]["status"] == "approved"

    status, checkpoint_payload = api_json(root, "GET", f"/checkpoints?run_id={dispatch_result.run_id}")
    assert status == 200
    assert checkpoint_payload["entries"]

    status, incident_payload = api_json(root, "GET", f"/incidents?run_id={dispatch_result.run_id}")
    assert status == 200
    assert incident_payload["entries"] == []

    status, memory_payload = api_json(root, "GET", "/memory?layer=working")
    assert status == 200
    assert memory_payload["entries"]

    status, budget_payload = api_json(root, "GET", "/budget")
    assert status == 200
    assert budget_payload["entries"]

    status, artifact_payload = api_json(root, "GET", "/artifacts")
    assert status == 200
    assert artifact_payload["entries"]

    status, performance_payload = api_json(root, "GET", "/performance")
    assert status == 200
    assert performance_payload["entries"]

    status, governance_proposal = api_json(
        root,
        "POST",
        "/governance/propose-write",
        {
            "subject_type": "policy_record",
            "subject_id": "policy-company-default",
            "actor": "repo-global-governance-operator",
            "rationale": "Exercise repo-global governance routes without an instance locator.",
            "state": "active",
            "data": {
                "policy_constraints": {"memory_policy": "repo-global governance"},
                "evidence_contract": {"required_artifacts": []},
                "operating_loops": ["backlog", "review"],
            },
        },
    )
    assert status == 200
    assert governance_proposal["status"] == "pending_approval"

    status, governance_review = api_json(
        root,
        "POST",
        "/governance/review-write",
        {
            "proposal_id": governance_proposal["proposal_id"],
            "reviewer": "repo-global-governance-reviewer",
            "rationale": "Approve repo-global governance route coverage.",
            "artifact_ids": [],
            "approve": True,
        },
    )
    assert status == 200
    assert governance_review["status"] == "approved"

    status, governance_apply = api_json(
        root,
        "POST",
        "/governance/apply-write",
        {
            "proposal_id": governance_proposal["proposal_id"],
            "actor": "repo-global-governance-operator",
        },
    )
    assert status == 200
    assert governance_apply["status"] == "applied"

    status, governance_payload = api_json(root, "GET", "/governance")
    assert status == 200
    assert any(row["proposal_id"] == governance_proposal["proposal_id"] for row in governance_payload["entries"])


def test_run_simulations_records_required_negative_paths(tmp_path) -> None:
    root = repo_root()
    manifest_path = tmp_path / "simulation-rollout.json"
    seed_rollout_manifest(root, manifest_path=manifest_path, default_active=False)

    payload = run_simulations(
        root,
        family_id="regulated_analysis_risk",
        manifest_path=manifest_path,
    )

    assert payload["status"] == "passed"
    assert [row["case_id"] for row in payload["cases"]] == SIMULATION_CASES
    assert all(row["status"] == "passed" for row in payload["cases"])
    by_case = {row["case_id"]: row for row in payload["cases"]}
    assert by_case["conflict_escalation"]["details"]["conflict_status"] == "escalated"
    assert "Budget gate blocked action" in by_case["budget_exhaustion"]["details"]["error"]
    assert by_case["local_tool_search_hit"]["details"]["tool_ids"]
    assert by_case["online_tool_discovery_hit"]["details"]["binding_targets"]
    assert any(
        str(item).startswith("missing_credential:")
        for item in by_case["tool_readiness_missing_credentials"]["details"]["missing_requirements"]
    )
    assert by_case["budget_exhaustion_under_tool_execution"]["details"]["incident_ids"]
    assert by_case["evidence_missing_after_tool_run"]["details"]["tooling_artifact_ids"]
    assert ["policy-v1"] not in by_case["stale_memory_retrieval"]["details"]["retrieved_sources"]
    assert by_case["unsupported_claims"]["details"]["incident_root_cause"] == "unsupported_claims"
    assert by_case["missing_multimodal_artifacts"]["details"]["provided_artifact_type"] == "image"
    assert Path(payload["report_path"]).exists()
    assert str(Path(payload["report_path"]).resolve()).startswith(str(manifest_path.parent.resolve()))

    manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    family_entry = manifest_payload["families"]["regulated_analysis_risk"]
    assert family_entry["last_suite_id"] == DEFAULT_REQUIRED_SIMULATION_SUITE_ID
    assert family_entry["last_suite_status"] == "passed"
    assert family_entry["activation_state"] == "inactive"


def test_run_simulations_survives_workspace_cleanup_failure(tmp_path, monkeypatch) -> None:
    root = repo_root()
    manifest_path = tmp_path / "cleanup-rollout.json"
    seed_rollout_manifest(root, manifest_path=manifest_path, default_active=False)
    real_rmtree = simulation_suite_mod.shutil.rmtree

    def flaky_rmtree(path, *args, **kwargs):
        candidate = Path(path)
        if kwargs.get("ignore_errors"):
            return None
        if "simulation-workspaces" in candidate.as_posix() and candidate.exists():
            raise OSError("permission denied")
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(simulation_suite_mod.shutil, "rmtree", flaky_rmtree)
    payload = run_simulations(
        root,
        family_id="interactive_product_studio",
        manifest_path=manifest_path,
    )

    assert payload["status"] == "passed"
    assert "workspace_cleanup_warning" in payload
    assert "permission denied" in payload["workspace_cleanup_warning"]
    assert Path(payload["report_path"]).exists()
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["families"]["interactive_product_studio"]["last_suite_status"] == "passed"


def test_run_simulations_aborts_rerun_when_workspace_cleanup_is_incomplete(tmp_path, monkeypatch) -> None:
    root = repo_root()
    manifest_path = tmp_path / "rerun-rollout.json"
    seed_rollout_manifest(root, manifest_path=manifest_path, default_active=False)
    workspace = simulation_suite_mod._simulation_workspace(root, "interactive_product_studio", manifest_path)
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "stale.txt").write_text("stale\n", encoding="utf-8")
    real_rmtree = simulation_suite_mod.shutil.rmtree

    def flaky_rmtree(path, *args, **kwargs):
        candidate = Path(path)
        if kwargs.get("ignore_errors"):
            return None
        if candidate == workspace:
            raise OSError("permission denied")
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(simulation_suite_mod.shutil, "rmtree", flaky_rmtree)
    with pytest.raises(ValueError, match="Unable to prepare simulation workspace for rerun"):
        run_simulations(
            root,
            family_id="interactive_product_studio",
            manifest_path=manifest_path,
        )

    manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest_payload["families"]["interactive_product_studio"]["last_suite_status"] == "not_run"


def test_simulation_family_brief_uses_default_bootstrap_seed_for_delivery_and_operations_families(tmp_path) -> None:
    root = repo_root()
    rollout_manifest = tmp_path / "simulation-rollout.json"
    seed_rollout_manifest(root, manifest_path=rollout_manifest, default_active=True)
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    for family_id in ("project_delivery_firm", "operations_heavy_operator"):
        brief = simulation_suite_mod._family_brief(
            root=root,
            family_id=family_id,
            workspace=tmp_path / family_id,
            rollout_manifest=rollout_manifest,
        )
        assert "reference_library_file" not in brief["constraints"]
        blueprint = build_company_blueprint(
            root=root,
            brief=brief,
            company_cfg=company,
            skills_cfg=skills,
        )
        assert blueprint["selected_family"] == family_id
        assert blueprint["primary_reference"]["reference_level"] == "provisional_reference"


def test_missing_default_rollout_manifest_is_inactive(tmp_path) -> None:
    gates = show_rollout_gates(tmp_path)
    assert gates["families"]["interactive_product_studio"]["activation_state"] == "inactive"
    with pytest.raises(ValueError, match="not activated"):
        require_family_activation(tmp_path, family_id="interactive_product_studio")


def test_rollout_gating_requires_simulation_suite_before_activation(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    manifest_path = tmp_path / "gated-rollout.json"
    seed_rollout_manifest(root, manifest_path=manifest_path, default_active=False)
    brief_path = write_json(
        tmp_path / "gated-brief.json",
        {
            "company_name": "Rollout Gate Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
            "constraints": {"rollout_manifest_file": str(manifest_path)},
        },
    )

    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    captured = capsys.readouterr()
    assert rc == 2
    assert "required simulation coverage" in captured.out

    rc = cli_mod.main(["activate-family", "--family", "interactive_product_studio", "--manifest-path", str(manifest_path)])
    captured = capsys.readouterr()
    assert rc == 2
    assert "missing simulation coverage" in captured.out

    rc = cli_mod.main(["run-simulations", "--family", "interactive_product_studio", "--manifest-path", str(manifest_path)])
    simulation_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert simulation_payload["status"] == "passed"
    assert [row["case_id"] for row in simulation_payload["cases"]] == SIMULATION_CASES
    assert str(Path(simulation_payload["report_path"]).resolve()).startswith(str(manifest_path.parent.resolve()))

    rc = cli_mod.main(["show-rollout-gates", "--family", "interactive_product_studio", "--manifest-path", str(manifest_path)])
    gates_before_activation = json.loads(capsys.readouterr().out)
    assert rc == 0
    family_before = gates_before_activation["families"]["interactive_product_studio"]
    assert family_before["last_suite_status"] == "passed"
    assert family_before["activation_state"] == "inactive"

    rc = cli_mod.main(["activate-family", "--family", "interactive_product_studio", "--manifest-path", str(manifest_path)])
    activation_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert activation_payload["activation_state"] == "active"

    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    discovery_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert discovery_payload["selected_family"] == "interactive_product_studio"


def test_activate_family_requires_all_required_simulation_suites(tmp_path) -> None:
    from opentower_cli.rollout_control import activate_family, record_simulation_suite

    root = repo_root()
    manifest_path = tmp_path / "multi-suite-rollout.json"
    payload = seed_rollout_manifest(root, manifest_path=manifest_path, default_active=False)
    payload["families"]["interactive_product_studio"]["required_simulation_suite_ids"] = ["suite-a", "suite-b"]
    write_json(manifest_path, payload)
    fixture_version = payload["fixture_version"]

    record_simulation_suite(
        root,
        family_id="interactive_product_studio",
        suite_payload={
            "suite_id": "suite-a",
            "status": "passed",
            "suite_run_id": "suite-a-run",
            "report_path": (tmp_path / "suite-a.json").as_posix(),
            "executed_at_utc": fixture_version,
        },
        manifest_path=manifest_path,
    )

    with pytest.raises(ValueError, match="missing_required_suite:suite-b"):
        activate_family(root, family_id="interactive_product_studio", manifest_path=manifest_path)

    entry = record_simulation_suite(
        root,
        family_id="interactive_product_studio",
        suite_payload={
            "suite_id": "suite-b",
            "status": "passed",
            "suite_run_id": "suite-b-run",
            "report_path": (tmp_path / "suite-b.json").as_posix(),
            "executed_at_utc": fixture_version,
        },
        manifest_path=manifest_path,
    )
    assert entry["suite_results"]["suite-a"]["status"] == "passed"
    activated = activate_family(root, family_id="interactive_product_studio", manifest_path=manifest_path)
    assert activated["activation_state"] == "active"


def test_require_family_activation_rechecks_all_required_simulation_suites(tmp_path) -> None:
    from opentower_cli.rollout_control import record_simulation_suite

    root = repo_root()
    manifest_path = tmp_path / "multi-suite-requirement.json"
    payload = seed_rollout_manifest(root, manifest_path=manifest_path, default_active=False)
    payload["families"]["interactive_product_studio"]["required_simulation_suite_ids"] = ["suite-a", "suite-b"]
    write_json(manifest_path, payload)
    fixture_version = payload["fixture_version"]

    record_simulation_suite(
        root,
        family_id="interactive_product_studio",
        suite_payload={
            "suite_id": "suite-a",
            "status": "passed",
            "suite_run_id": "suite-a-run",
            "report_path": (tmp_path / "suite-a.json").as_posix(),
            "executed_at_utc": fixture_version,
        },
        manifest_path=manifest_path,
    )

    manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    family_entry = manifest_payload["families"]["interactive_product_studio"]
    family_entry["activation_state"] = "active"
    family_entry["activated_at_utc"] = fixture_version
    write_json(manifest_path, manifest_payload)

    with pytest.raises(ValueError, match="missing_required_suite:suite-b"):
        require_family_activation(root, family_id="interactive_product_studio", manifest_path=manifest_path)


def test_build_company_blueprint_rechecks_rollout_gate_for_injected_discovery(tmp_path) -> None:
    root = repo_root()
    active_manifest_path = tmp_path / "active-rollout.json"
    inactive_manifest_path = tmp_path / "inactive-rollout.json"
    seed_rollout_manifest(root, manifest_path=active_manifest_path, default_active=True)
    seed_rollout_manifest(root, manifest_path=inactive_manifest_path, default_active=False)
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    brief = {
        "company_name": "Injected Discovery Forge",
        "business_type": "product",
        "delivery_model": "platform",
        "regulation_level": "medium",
        "primary_artifacts": ["spec", "telemetry", "prototype"],
        "constraints": {"rollout_manifest_file": str(active_manifest_path)},
    }
    discovery = discover_company_architecture(
        root=root,
        brief=brief,
        company_cfg=company,
        skills_cfg=skills,
    )
    injected = json.loads(json.dumps(discovery))
    injected["normalized_brief"]["constraints"]["rollout_manifest_file"] = str(inactive_manifest_path)

    with pytest.raises(ValueError, match="not activated"):
        build_company_blueprint(
            root=root,
            brief=brief,
            company_cfg=company,
            skills_cfg=skills,
            discovery=injected,
        )


def test_api_server_exposes_rollout_controls(tmp_path) -> None:
    root = repo_root()
    manifest_path = tmp_path / "api-rollout.json"
    seed_rollout_manifest(root, manifest_path=manifest_path, default_active=False)
    manifest_arg = manifest_path.as_posix()
    status, gates_payload = api_json(
        root,
        "GET",
        f"/rollout-gates?family_id=interactive_product_studio&manifest_path={manifest_arg}",
    )
    assert status == 200
    assert gates_payload["families"]["interactive_product_studio"]["activation_state"] == "inactive"

    status, blocked_payload = api_json(
        root,
        "POST",
        "/activate-family",
        {"family_id": "interactive_product_studio", "manifest_path": manifest_arg},
    )
    assert status == 400
    assert "missing simulation coverage" in blocked_payload["error"]

    status, suite_payload = api_json(
        root,
        "POST",
        "/run-simulations",
        {"family_id": "interactive_product_studio", "manifest_path": manifest_arg},
    )
    assert status == 200
    assert suite_payload["status"] == "passed"

    status, activation_payload = api_json(
        root,
        "POST",
        "/activate-family",
        {"family_id": "interactive_product_studio", "manifest_path": manifest_arg},
    )
    assert status == 200
    assert activation_payload["activation_state"] == "active"


def test_api_server_returns_structured_400_for_missing_required_fields(tmp_path) -> None:
    root = repo_root()
    status, payload = api_json(root, "POST", "/activate-family", {"manifest_path": tmp_path.as_posix()})
    assert status == 400
    assert payload["error"] == "Missing required field: family_id"


def test_api_get_routes_do_not_seed_repo_kernel_on_fresh_repo(tmp_path) -> None:
    import shutil
    from opentower_cli.collaboration_kernel import DEFAULT_BUDGET_LIMITS

    source_root = repo_root()
    root = tmp_path / "repo-read-only"
    shutil.copytree(source_root / ".claude", root / ".claude")
    shutil.copytree(source_root / "org", root / "org")

    kernel_root = root / "production" / "collaboration-kernel"
    assert not kernel_root.exists()

    status, budget_payload = api_json(root, "GET", "/budget")
    assert status == 200
    assert {row["resource_type"] for row in budget_payload["entries"]} == set(DEFAULT_BUDGET_LIMITS)
    assert not kernel_root.exists()

    status, performance_payload = api_json(root, "GET", "/performance")
    assert status == 200
    assert performance_payload["entries"] == []
    assert not kernel_root.exists()

    status, company_payload = api_json(root, "GET", "/company")
    assert status == 200
    assert company_payload["mode"] == "repo-global"
    assert company_payload["departments"]
    assert not kernel_root.exists()

    status, workflows_payload = api_json(root, "GET", "/workflows?department=game")
    assert status == 200
    assert workflows_payload["entries"]
    assert all(row["department"] == "game" for row in workflows_payload["entries"])
    assert not kernel_root.exists()

    status, agents_payload = api_json(root, "GET", "/agents?department=game")
    assert status == 200
    assert agents_payload["entries"]
    assert all("game" in row["departments"] for row in agents_payload["entries"])
    assert all(row["current_state"] == "idle" for row in agents_payload["entries"])
    assert all(row["last_seen_run_id"] is None for row in agents_payload["entries"])
    assert all(row["last_seen_at_utc"] is None for row in agents_payload["entries"])
    assert all(row["recent_review_status"] is None for row in agents_payload["entries"])
    assert not kernel_root.exists()

    status, overview_payload = api_json(root, "GET", "/overview")
    assert status == 200
    assert overview_payload["status"] == "ok"
    assert overview_payload["latest_runs"] == []
    assert overview_payload["counts"]["workflows"] > 0
    assert not kernel_root.exists()

    status, run_payload = api_json(root, "GET", "/runs/missing-run")
    assert status == 400
    assert run_payload["error"] == "Run outcome not found: missing-run"
    assert not kernel_root.exists()


def test_api_get_routes_do_not_seed_instance_kernel_on_fresh_instance(tmp_path) -> None:
    from opentower_cli.collaboration_kernel import DEFAULT_BUDGET_LIMITS

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Fresh API Read Only Forge",
    )

    kernel_root = instance_root / "collaboration-kernel"
    assert not kernel_root.exists()

    status, memory_payload = api_json(root, "GET", f"/memory?company_root={instance_root.as_posix()}&layer=working")
    assert status == 200
    assert memory_payload["entries"] == []
    assert not kernel_root.exists()

    status, budget_payload = api_json(root, "GET", f"/budget?company_root={instance_root.as_posix()}")
    assert status == 200
    assert {row["resource_type"] for row in budget_payload["entries"]} == set(DEFAULT_BUDGET_LIMITS)
    assert not kernel_root.exists()

    status, company_payload = api_json(root, "GET", f"/company?company_root={instance_root.as_posix()}")
    assert status == 200
    assert company_payload["mode"] == "instance"
    assert company_payload["company_root"] == instance_root.as_posix()
    assert company_payload["departments"]
    assert not kernel_root.exists()

    status, workflows_payload = api_json(
        root,
        "GET",
        f"/workflows?company_root={instance_root.as_posix()}&department={company_payload['departments'][0]['department_id']}",
    )
    assert status == 200
    assert workflows_payload["entries"]
    assert not kernel_root.exists()

    status, agents_payload = api_json(
        root,
        "GET",
        f"/agents?company_root={instance_root.as_posix()}&department={company_payload['departments'][0]['department_id']}",
    )
    assert status == 200
    assert agents_payload["entries"]
    assert all(row["current_state"] == "idle" for row in agents_payload["entries"])
    assert all(row["last_seen_run_id"] is None for row in agents_payload["entries"])
    assert all(row["last_seen_at_utc"] is None for row in agents_payload["entries"])
    assert all(row["recent_review_status"] is None for row in agents_payload["entries"])
    assert not kernel_root.exists()

    status, overview_payload = api_json(root, "GET", f"/overview?company_root={instance_root.as_posix()}")
    assert status == 200
    assert overview_payload["status"] == "ok"
    assert overview_payload["latest_runs"] == []
    assert overview_payload["counts"]["departments"] == len(company_payload["departments"])
    assert not kernel_root.exists()

    status, history_payload = api_json(
        root,
        "GET",
        f"/org-history?company_root={instance_root.as_posix()}&include_proposals=true",
    )
    assert status == 200
    assert [row["org_version_id"] for row in history_payload["history"]] == ["v1"]
    assert history_payload["proposals"] == []
    assert not kernel_root.exists()


def test_api_server_requires_explicit_approve_flags_for_review_endpoints(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="API Approval Guard Forge",
    )
    layout = instance_runtime_layout(instance_root)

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
                id=f"msg-api-approval-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\napi approval guard turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 30},
                raw={},
            )

    skill_cfg, dispatch_result, evidence_ids = prepare_reviewable_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Exercise approval validation safeguards",
        client=FakeClient(),
    )

    status, review_payload = api_json(
        root,
        "POST",
        "/review-evidence",
        {
            "company_root": instance_root.as_posix(),
            "run_id": dispatch_result.run_id,
            "review_kind": skill_cfg["stage_required_reviews"][0],
            "reviewer": "api-evidence-reviewer",
            "rationale": "This request should fail because approve is missing.",
            "artifact_ids": evidence_ids,
        },
    )
    assert status == 400
    assert review_payload["error"] == "Missing required boolean field: approve"
    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["review_status"] in {"awaiting_evidence", "pending_review"}

    status, governance_proposal = api_json(
        root,
        "POST",
        "/governance/propose-write",
        {
            "company_root": instance_root.as_posix(),
            "subject_type": "policy_record",
            "subject_id": "policy-company-default",
            "actor": "api-governance-operator",
            "rationale": "Prepare a governed write for missing approve validation.",
            "state": "active",
            "data": {
                "policy_constraints": {"memory_policy": "guard explicit approvals"},
                "evidence_contract": {"required_artifacts": ["audit-log"]},
                "operating_loops": ["backlog", "review"],
            },
        },
    )
    assert status == 200
    status, governance_review_payload = api_json(
        root,
        "POST",
        "/governance/review-write",
        {
            "company_root": instance_root.as_posix(),
            "proposal_id": governance_proposal["proposal_id"],
            "reviewer": "api-governance-reviewer",
            "rationale": "This request should fail because approve is null.",
            "artifact_ids": [],
            "approve": None,
        },
    )
    assert status == 400
    assert governance_review_payload["error"] == "Missing required boolean field: approve"
    ctx = load_or_init_kernel(layout, instance_company)
    governance_rows = {row["proposal_id"]: row for row in list_governance_proposals(ctx)}
    assert governance_rows[governance_proposal["proposal_id"]]["status"] == "pending_approval"

    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    status, reorg_proposal = api_json(
        root,
        "POST",
        "/reorg/propose",
        {
            "company_root": instance_root.as_posix(),
            "actor": "api-reorg-analyst",
            "change_type": "workflow_rewire",
            "rationale": "Prepare a reorg review for explicit approve validation.",
            "expected_kpi_impact": {"throughput_delta": 0.01},
            "rollback_plan": {"steps": ["restore previous org snapshot"]},
            "changes": {
                "org_graph": current_org["data"]["org_graph"],
                "role_charters": current_org["data"]["role_charters"],
                "decision_rights": current_org["data"]["decision_rights"],
            },
            "evidence_scope_type": "company",
        },
    )
    assert status == 200
    status, reorg_review_payload = api_json(
        root,
        "POST",
        "/reorg/review",
        {
            "company_root": instance_root.as_posix(),
            "proposal_id": reorg_proposal["proposal_id"],
            "reviewer": "api-reorg-reviewer",
            "rationale": "This request should fail because approve is missing.",
        },
    )
    assert status == 400
    assert reorg_review_payload["error"] == "Missing required boolean field: approve"
    ctx = load_or_init_kernel(layout, instance_company)
    reorg_rows = {row["proposal_id"]: row for row in list_reorg_proposals(ctx)}
    assert reorg_rows[reorg_proposal["proposal_id"]]["approval_state"] == "pending_approval"


def test_end_to_end_lifecycle_regression_covers_reorg_reference_and_recovery(tmp_path, monkeypatch, capsys) -> None:
    class NeverRunsClient:
        def create_message(
            self,
            *,
            system: str,
            user_text: str,
            model: str | None = None,
            max_tokens: int = 1400,
            temperature: float = 0.2,
        ):
            return AnthropicMessageResponse(
                id="msg-never-runs",
                model=model or "claude-sonnet-4-20250514",
                text="Summary\n\nshould not run",
                stop_reason="end_turn",
                usage={"input_tokens": 10, "output_tokens": 10},
                raw={},
            )

    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    brief_path = write_json(
        tmp_path / "lifecycle-brief.json",
        {
            "company_name": "Lifecycle Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
        },
    )
    blueprint_path = tmp_path / "lifecycle-blueprint.json"

    rc = cli_mod.main(["create-company", "--brief-file", str(brief_path), "--dry-run", "--output", str(blueprint_path)])
    create_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert create_payload["selected_family"] == "interactive_product_studio"
    assert blueprint_path.exists()

    rc = cli_mod.main(
        [
            "instantiate-company",
            "--blueprint",
            str(blueprint_path),
            "--company-id",
            "lifecycle-forge",
            "--output-dir",
            str(tmp_path / "companies"),
        ]
    )
    instantiate_output = capsys.readouterr().out
    assert rc == 0
    instance_root = Path(cli_output_value(instantiate_output, "instance_root"))
    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)

    _skill_cfg_one, run_id_one, _evidence_ids_one = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Lifecycle cycle one",
        skill_id=skill_id_a,
    )
    _skill_cfg_two, run_id_two, _evidence_ids_two = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Lifecycle cycle two",
        skill_id=skill_id_b,
    )
    skill_cfg_three, run_id_three, evidence_ids_three = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Lifecycle cycle three",
        skill_id=skill_id_a,
    )
    assert evidence_ids_three

    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    performance_rows = performance_report(ctx)
    company_row = next(row for row in performance_rows if row["scope_type"] == "company")
    assert {run_id_one, run_id_two, run_id_three}.issubset(set(company_row["source_run_ids"]))

    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        ctx,
        actor="lifecycle-reorg-analyst",
        change_type="boundary_change",
        rationale="Create a live-ops pod after repeated delivery cycles.",
        expected_kpi_impact={"throughput_delta": 0.15, "quality_pass_rate_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": {
                **current_org["data"]["org_graph"],
                "departments": [
                    *current_org["data"]["org_graph"]["departments"],
                    {
                        "department_id": "live-ops-pod",
                        "name": "Live Ops Pod",
                        "owner": ctx.owner_role,
                        "agents": [ctx.owner_role],
                    },
                ],
            },
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
        },
        evidence_scope_type="company",
    )
    reviewed = review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="lifecycle-reorg-reviewer",
        rationale="Approve the lifecycle regression reorg.",
        approve=True,
    )
    applied = apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="lifecycle-reorg-operator")
    assert reviewed["approval_state"] == "approved"
    assert applied["status"] == "applied"

    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)

    library_root = tmp_path / "lifecycle-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "lifecycle-forge-reference",
            "--library-root",
            str(library_root),
            "--run-id",
            run_id_one,
            "--run-id",
            run_id_two,
            "--run-id",
            run_id_three,
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Three completed cycles across multiple workflow classes.",
        ]
    )
    promotion_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert promotion_payload["reference"]["promotion_decision"]["thresholds"]["completed_cycles"]["actual"] == 3

    execution_checkpoint = next(
        row for row in list_checkpoints(ctx, run_id=run_id_three)
        if row["data"]["checkpoint_kind"] == "execution"
    )
    rc = cli_mod.main(
        [
            "replay-checkpoint",
            "--company-root",
            str(instance_root),
            "--checkpoint-id",
            execution_checkpoint["data"]["checkpoint_id"],
            "--actor",
            "lifecycle-replay-operator",
        ]
    )
    replay_output = capsys.readouterr().out
    assert rc == 0
    replay_run_id = cli_output_value(replay_output, "new_run_id")
    replay_lineage_id = cli_output_value(replay_output, "replay_lineage_id")

    ctx = load_or_init_kernel(layout, instance_company)
    replay_lineage = json.loads(ctx.view_path("replay_lineage_record").read_text(encoding="utf-8"))["records"][replay_lineage_id]
    replay_run = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{replay_run_id}"]
    assert replay_lineage["data"]["source_checkpoint_id"] == execution_checkpoint["data"]["checkpoint_id"]
    assert replay_run["data"]["replay_source_checkpoint_id"] == execution_checkpoint["data"]["checkpoint_id"]

    update_budget_definition(
        ctx,
        budget_id=next(
            row["budget_id"]
            for row in budget_report(ctx)
            if row["scope"] == "company" and row["resource_type"] == "tokens"
        ),
        actor=ctx.owner_role,
        changes={"limit": 1.0, "state": "stopped", "policy_tier": "hard_stop"},
    )
    failing_dispatch = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg_three["department"],
        skill_id=skill_cfg_three["id"],
        objective="Lifecycle resumable failure",
        root=root,
        runtime_layout=layout,
    )
    with pytest.raises(ValueError, match="Budget gate blocked action"):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg_three,
            department=skill_cfg_three["department"],
            objective="Lifecycle resumable failure",
            run_id=failing_dispatch.run_id,
            client=NeverRunsClient(),
            runtime_layout=layout,
        )

    ctx = load_or_init_kernel(layout, instance_company)
    incident = list_incidents(ctx, run_id=failing_dispatch.run_id)[0]["data"]
    rc = cli_mod.main(
        [
            "resume-run",
            "--company-root",
            str(instance_root),
            "--run-id",
            failing_dispatch.run_id,
            "--actor",
            "lifecycle-resume-operator",
        ]
    )
    resume_output = capsys.readouterr().out
    assert rc == 0
    resumed_run_id = cli_output_value(resume_output, "new_run_id")
    resume_lineage_id = cli_output_value(resume_output, "resume_lineage_id")

    ctx = load_or_init_kernel(layout, instance_company)
    resume_lineage = json.loads(ctx.view_path("resume_lineage_record").read_text(encoding="utf-8"))["records"][resume_lineage_id]
    resumed_run = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{resumed_run_id}"]
    assert resume_lineage["data"]["source_run_id"] == failing_dispatch.run_id
    assert resumed_run["data"]["resume_source_checkpoint_id"] == incident["checkpoint_id"]
    assert resumed_run["data"]["recovery_artifact_id"] in resumed_run["data"]["attached_artifact_ids"]
    assert set(resumed_run["data"]["recovery_context"]["artifact_ids"]).isdisjoint(set(resumed_run["data"]["attached_artifact_ids"]))


def test_discover_architecture_rejects_contradictory_brief(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    brief_path = write_json(
        tmp_path / "contradictory.json",
        {
            "company_name": "Broken Brief",
            "business_type": "content",
            "delivery_model": "regulated_analysis",
            "regulation_level": "high",
        },
    )
    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    captured = capsys.readouterr()
    assert rc == 2
    assert "Contradictory brief" in captured.out


def test_create_company_dry_run_emits_company_native_blueprint(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    brief_path = write_json(
        tmp_path / "blueprint-brief.json",
        {
            "company_name": "Arc Loop",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry"],
        },
    )
    output_path = tmp_path / "blueprint.json"
    rc = cli_mod.main(["create-company", "--brief-file", str(brief_path), "--dry-run", "--output", str(output_path)])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert output_path.exists()
    assert payload["selected_family"] == "interactive_product_studio"
    assert payload["source_department_id"] == "arc-loop-product-core"
    assert payload["reference_source_department_id"] == "game"
    assert payload["primary_reference"]["reference_id"] == "game-provisional-seed"
    assert payload["owner"] == "arc-loop-lead"
    assert payload["org_graph"]["departments"][0]["department_id"] == "arc-loop-product-core"
    assert payload["decision_rights"]["org_owner"] == "arc-loop-lead"
    assert all(agent.startswith("arc-loop-") for agent in payload["agents"])
    assert all(skill.startswith("arc-loop-") for skill in payload["skills"])
    assert all(not agent.startswith(("game-", "finance-", "drama-")) for agent in payload["agents"])
    assert all(not skill.startswith(("game-", "finance-", "drama-")) for skill in payload["skills"])
    assert payload["review_gates"]


def test_generated_blueprint_binds_skills_to_family_operating_loops() -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Loop Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )

    catalog_rows = blueprint["skill_catalog"]["skills"]
    graph_rows = {row["skill_id"]: row for row in blueprint["skill_graph"]["skills"]}
    gate_rows = {row["skill_id"]: row for row in blueprint["review_gates"]}
    operating_loops = set(blueprint["operating_loops"])

    assert operating_loops == {"backlog", "build", "qa", "telemetry", "polish"}
    assert {row["selected_family"] for row in catalog_rows} == {blueprint["selected_family"]}
    assert {row["loop_id"] for row in catalog_rows} == {"loop-forge-product-core-loop"}
    assert {row["stage_id"] for row in catalog_rows} == operating_loops

    for row in catalog_rows:
        assert row["stage_id"] in operating_loops
        assert row["stage_required_artifacts"]
        assert row["stage_required_reviews"]
        assert graph_rows[row["id"]]["stage_id"] == row["stage_id"]
        assert gate_rows[row["id"]]["loop_id"] == row["loop_id"]
        assert gate_rows[row["id"]]["stage_required_artifacts"] == row["stage_required_artifacts"]
        assert gate_rows[row["id"]]["stage_required_reviews"] == row["stage_required_reviews"]


def test_family_loop_binding_covers_supported_generated_families(tmp_path) -> None:
    from opentower_cli.company_builder import instantiate_company_from_blueprint

    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    delivery_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="external-delivery-reference",
        source_department_id="external-delivery-core",
        proposed_family="project_delivery_firm",
        applicability_boundaries=["Only for project delivery firms."],
    )
    operations_reference = build_external_reference_package(
        root=root,
        base_department_id="finance",
        reference_id="external-operations-reference",
        source_department_id="external-operations-core",
        proposed_family="operations_heavy_operator",
        applicability_boundaries=["Only for operations-heavy operators."],
    )
    cases = [
        {
            "company_name": "Signal Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
            "expected_family": "interactive_product_studio",
        },
        {
            "company_name": "Velvet Arc",
            "business_type": "content",
            "delivery_model": "studio",
            "regulation_level": "low",
            "primary_artifacts": ["script", "media"],
            "expected_family": "narrative_content_studio",
        },
        {
            "company_name": "North Risk",
            "business_type": "regulated",
            "delivery_model": "regulated_analysis",
            "regulation_level": "high",
            "primary_artifacts": ["risk_report", "model"],
            "expected_family": "regulated_analysis_risk",
        },
        {
            "company_name": "Northbound Delivery",
            "business_type": "delivery",
            "delivery_model": "project",
            "regulation_level": "medium",
            "primary_artifacts": ["proposal", "plan"],
            "expected_family": "project_delivery_firm",
            "reference_payload": delivery_reference,
        },
        {
            "company_name": "Relay Ops",
            "business_type": "operations",
            "delivery_model": "operations",
            "regulation_level": "medium",
            "primary_artifacts": ["runbook", "dashboard"],
            "expected_family": "operations_heavy_operator",
            "reference_payload": operations_reference,
        },
    ]

    for index, case in enumerate(cases):
        brief = {
            "company_name": case["company_name"],
            "business_type": case["business_type"],
            "delivery_model": case["delivery_model"],
            "regulation_level": case["regulation_level"],
            "primary_artifacts": case["primary_artifacts"],
        }
        if case.get("reference_payload"):
            reference_file = write_json(
                tmp_path / f"{case['expected_family']}-references.json",
                {"references": [case["reference_payload"]]},
            )
            brief["constraints"] = {"reference_library_file": str(reference_file)}

        blueprint = build_company_blueprint(
            root=root,
            brief=brief,
            company_cfg=company,
            skills_cfg=skills,
        )
        validate_blueprint(root, blueprint)
        assert blueprint["selected_family"] == case["expected_family"]
        assert {template["stage_id"] for template in blueprint["operating_loop_templates"]} == set(blueprint["operating_loops"])
        assert {row["stage_id"] for row in blueprint["skill_catalog"]["skills"]} == set(blueprint["operating_loops"])

        instance_root = instantiate_company_from_blueprint(
            root=root,
            blueprint=blueprint,
            output_root=tmp_path / "companies",
            company_id=f"family-loop-{index}",
        )
        instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
        skill_cfg = instance_skills["skills"][0]
        dispatch_result = dispatch(
            company_cfg=instance_company,
            skills_cfg=instance_skills,
            department=skill_cfg["department"],
            skill_id=skill_cfg["id"],
            objective=f"Dispatch {case['expected_family']}",
            root=root,
            runtime_layout=instance_runtime_layout(instance_root),
        )
        assert dispatch_result.selected_family == case["expected_family"]
        assert dispatch_result.stage_id in blueprint["operating_loops"]
        assert dispatch_result.operating_loops == skill_cfg["operating_loops"]
        assert dispatch_result.loop_id == skill_cfg["loop_id"]


def test_instantiate_company_writes_native_org_runtime_and_supports_company_root(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    brief_path = write_json(
        tmp_path / "instantiate-brief.json",
        {
            "company_name": "Velvet Arc",
            "business_type": "content",
            "delivery_model": "studio",
            "regulation_level": "low",
            "primary_artifacts": ["script", "media"],
        },
    )
    blueprint_path = tmp_path / "content-blueprint.json"
    rc = cli_mod.main(["create-company", "--brief-file", str(brief_path), "--dry-run", "--output", str(blueprint_path)])
    assert rc == 0
    capsys.readouterr()
    blueprint = json.loads(blueprint_path.read_text(encoding="utf-8"))

    instance_dir = tmp_path / "companies"
    rc = cli_mod.main(["instantiate-company", "--blueprint", str(blueprint_path), "--output-dir", str(instance_dir)])
    captured = capsys.readouterr()
    assert rc == 0
    instance_root = Path(captured.out.strip().split(": ", 1)[1])
    assert (instance_root / "active-org-version.json").exists()
    assert (instance_root / "lifecycle.json").exists()
    assert (instance_root / "org-versions" / "v1" / "skill-catalog.json").exists()
    assert (instance_root / "compatibility" / "skill-catalog.json").exists()
    assert (instance_root / "generated" / "agents" / f"{blueprint['owner']}.md").exists()
    assert (instance_root / "generated" / "skills" / blueprint["skills"][0] / "SKILL.md").exists()

    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=repo_root())
    assert instance_company["company"]["mode"] == "instance-generated"
    assert instance_company["departments"][0]["id"] == blueprint["source_department_id"]
    assert instance_skills["skills"][0]["department"] == blueprint["source_department_id"]

    rc = cli_mod.main(["workflow", "--company-root", str(instance_root), "--department", blueprint["source_department_id"]])
    workflow_out = capsys.readouterr().out
    assert rc == 0
    assert blueprint["skills"][0] in workflow_out

    rc = cli_mod.main(
        [
            "dispatch",
            "--company-root",
            str(instance_root),
            "--department",
            blueprint["source_department_id"],
            "--skill",
            blueprint["skills"][0],
            "--objective",
            "validate generated runtime routing",
        ]
    )
    dispatch_out = capsys.readouterr().out
    assert rc == 0
    assert f"department: {blueprint['source_department_id']}" in dispatch_out
    assert f"skill: {blueprint['skills'][0]}" in dispatch_out


def test_build_server_uses_serial_http_server(monkeypatch) -> None:
    from opentower_cli import api_server as api_server_mod

    observed: dict[str, Any] = {}

    class FakeHTTPServer:
        def __init__(self, server_address, handler_cls) -> None:
            observed["server_address"] = server_address
            observed["handler_cls"] = handler_cls
            self.server_address = server_address

    monkeypatch.setattr(api_server_mod, "HTTPServer", FakeHTTPServer)

    server = api_server_mod.build_server(repo_root=repo_root(), host="127.0.0.1", port=0)

    assert isinstance(server, FakeHTTPServer)
    assert observed["server_address"] == ("127.0.0.1", 0)
    assert observed["handler_cls"].__name__ == "OpentowerApiHandler"


def test_build_server_passes_handler_factory_to_http_server(monkeypatch) -> None:
    from opentower_cli import api_server as api_server_mod

    observed: dict[str, Any] = {}

    class FakeHTTPServer:
        def __init__(self, server_address, handler_cls) -> None:
            observed["server_address"] = server_address
            observed["handler_cls"] = handler_cls
            self.server_address = server_address

    monkeypatch.setattr(api_server_mod, "HTTPServer", FakeHTTPServer)

    server = api_server_mod.build_server(repo_root=repo_root(), host="0.0.0.0", port=8765)

    assert isinstance(server, FakeHTTPServer)
    assert observed["server_address"] == ("0.0.0.0", 8765)
    assert observed["handler_cls"] is not None


def test_api_optional_path_accepts_drive_letter_style_paths(tmp_path, monkeypatch) -> None:
    from opentower_cli import api_server as api_server_mod
    from opentower_cli import path_compat

    monkeypatch.setattr(path_compat, "_host_is_windows", lambda: False)

    resolved = api_server_mod._optional_path(tmp_path, "C:/work/companies")

    assert resolved is not None
    assert str(resolved).replace("\\", "/").endswith("/mnt/c/work/companies")


def test_reference_library_root_accepts_drive_letter_style_paths(tmp_path, monkeypatch) -> None:
    from opentower_cli import path_compat
    from opentower_cli import reference_library as reference_library_mod

    monkeypatch.setattr(path_compat, "_host_is_windows", lambda: False)

    resolved = reference_library_mod.reference_library_root(tmp_path, "D:/refs")

    assert str(resolved).replace("\\", "/").endswith("/mnt/d/refs")


def test_resolve_model_falls_back_to_ollama_default_for_anthropic_alias(monkeypatch) -> None:
    from opentower_cli import workflow_executor as workflow_executor_mod

    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "ollama")
    monkeypatch.delenv("OPENTOWER_OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)

    assert workflow_executor_mod._resolve_model({"model": "haiku"}) == workflow_executor_mod.OLLAMA_DEFAULT_MODEL


def test_resolve_model_falls_back_to_openai_default_for_anthropic_alias(monkeypatch) -> None:
    from opentower_cli import workflow_executor as workflow_executor_mod

    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "openai-compatible")
    monkeypatch.delenv("OPENTOWER_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)

    assert workflow_executor_mod._resolve_model({"model": "haiku"}) == workflow_executor_mod.OPENAI_COMPATIBLE_DEFAULT_MODEL


def test_instantiate_company_cli_rejects_existing_non_empty_instance_root(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    brief_path = write_json(
        tmp_path / "instantiate-repeat-brief.json",
        {
            "company_name": "RepeatCo",
            "business_type": "content",
            "delivery_model": "studio",
            "regulation_level": "low",
            "primary_artifacts": ["script", "media"],
        },
    )
    blueprint_path = tmp_path / "repeat-blueprint.json"
    rc = cli_mod.main(["create-company", "--brief-file", str(brief_path), "--dry-run", "--output", str(blueprint_path)])
    assert rc == 0
    capsys.readouterr()

    instance_dir = tmp_path / "companies"
    rc = cli_mod.main(["instantiate-company", "--blueprint", str(blueprint_path), "--output-dir", str(instance_dir)])
    captured = capsys.readouterr()
    assert rc == 0
    instance_root = Path(captured.out.strip().split(": ", 1)[1])

    stale_marker = instance_root / "stale.txt"
    stale_marker.write_text("retain stale runtime marker", encoding="utf-8")

    rc = cli_mod.main(["instantiate-company", "--blueprint", str(blueprint_path), "--output-dir", str(instance_dir)])
    captured = capsys.readouterr()
    assert rc == 2
    assert f"Instance root already exists and is not empty: {instance_root.as_posix()}" in captured.out
    assert stale_marker.read_text(encoding="utf-8") == "retain stale runtime marker"


def test_instantiate_company_cli_rejects_schema_invalid_blueprint(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Schema Breaker",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    blueprint["decision_rights"].pop("escalation_path")
    blueprint_path = write_json(tmp_path / "invalid-blueprint.json", blueprint)

    rc = cli_mod.main(["instantiate-company", "--blueprint", str(blueprint_path), "--output-dir", str(tmp_path / "companies")])
    captured = capsys.readouterr()
    assert rc == 2
    assert "Schema validation failed for blueprint" in captured.out


def test_instantiate_company_cli_rejects_unsafe_company_id_override(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Unsafe Override Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    blueprint_path = write_json(tmp_path / "unsafe-override-blueprint.json", blueprint)
    output_dir = tmp_path / "companies"

    rc = cli_mod.main(
        [
            "instantiate-company",
            "--blueprint",
            str(blueprint_path),
            "--output-dir",
            str(output_dir),
            "--company-id",
            "../escape-company",
        ]
    )
    captured = capsys.readouterr()

    assert rc == 2
    assert "company_id must be a single relative path component" in captured.out
    assert not (tmp_path / "escape-company").exists()


def test_schema_validator_rejects_invalid_payloads_and_blueprint_contract_breaks() -> None:
    root = repo_root()
    with pytest.raises(ValueError, match="Schema validation failed for architecture-discovery"):
        validate_payload(root, "architecture-discovery", {"company_name": "Only Name"})
    with pytest.raises(ValueError, match="Schema validation failed for instance"):
        validate_payload(root, "instance", {"company_id": "broken-instance"})

    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Legacy Leak",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    blueprint["source_department_id"] = "game"
    with pytest.raises(ValueError, match="legacy runtime identifier"):
        validate_blueprint(root, blueprint)

    nested_break_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Nested Break",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    nested_break_blueprint["org_graph"]["departments"][0].pop("owner")
    with pytest.raises(ValueError, match="Schema validation failed for blueprint"):
        validate_blueprint(root, nested_break_blueprint)

    skill_graph_break_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Skill Graph Break",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    skill_graph_break_blueprint["skill_graph"]["skills"][0].pop("handoff_chain")
    with pytest.raises(ValueError, match="Schema validation failed for blueprint"):
        validate_blueprint(root, skill_graph_break_blueprint)

    missing_template_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Missing Templates",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    missing_template_blueprint.pop("operating_loop_templates")
    with pytest.raises(ValueError, match="Schema validation failed for blueprint"):
        validate_blueprint(root, missing_template_blueprint)

    partial_template_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Partial Templates",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    partial_template_blueprint["operating_loop_templates"] = partial_template_blueprint["operating_loop_templates"][:-1]
    with pytest.raises(ValueError, match="operating loop template coverage"):
        validate_blueprint(root, partial_template_blueprint)

    integer_type_break_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Integer Type Break",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    integer_type_break_blueprint["operating_loop_templates"][0]["stage_order"] = "0"
    with pytest.raises(ValueError, match="expected type integer"):
        validate_blueprint(root, integer_type_break_blueprint)

    minimum_break_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Minimum Break",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    minimum_break_blueprint["operating_loop_templates"][0]["stage_order"] = -1
    with pytest.raises(ValueError, match="number must be >= 0"):
        validate_blueprint(root, minimum_break_blueprint)

    missing_tool_catalog_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Missing Tool Catalog",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    missing_tool_catalog_blueprint.pop("tool_catalog")
    with pytest.raises(ValueError, match="Schema validation failed for blueprint"):
        validate_blueprint(root, missing_tool_catalog_blueprint)

    ready_tool_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Ready Tool Blueprint",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    ready_tool_blueprint["tool_catalog"]["tools"][0]["readiness"] = "ready"
    ready_tool_blueprint["tool_catalog"]["tools"][0]["validation_status"] = "validated"
    ready_tool_blueprint["tool_catalog"]["tools"][0]["missing_requirements"] = []
    ready_tool_blueprint["tool_bindings"][0]["binding_state"] = "bound"
    ready_tool_blueprint["tool_bindings"][0]["binding_target"] = root.as_posix()
    ready_tool_blueprint["tool_bindings"][0]["resolution_source"] = "test"
    ready_tool_blueprint["tool_bindings"][0]["missing_requirements"] = []
    ready_tool_blueprint["tool_readiness"][0]["status"] = "ready"
    ready_tool_blueprint["tool_readiness"][0]["validation_status"] = "validated"
    ready_tool_blueprint["tool_readiness"][0]["missing_requirements"] = []
    validate_blueprint(root, ready_tool_blueprint)

    binding_family_break_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Binding Family Break",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    binding_family_break_blueprint["tool_bindings"][0]["selected_family"] = "regulated_analysis_risk"
    with pytest.raises(ValueError, match="tool_bindings entry for tool"):
        validate_blueprint(root, binding_family_break_blueprint)

    readiness_family_break_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Readiness Family Break",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    readiness_family_break_blueprint["tool_readiness"][0]["selected_family"] = "regulated_analysis_risk"
    with pytest.raises(ValueError, match="tool_readiness entry for tool"):
        validate_blueprint(root, readiness_family_break_blueprint)


def test_execute_workflow_persists_kernel_state_for_generated_instance(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nkernel turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 30},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path)
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Persist kernel state",
        root=root,
        runtime_layout=layout,
    )
    execution = execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Persist kernel state",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    assert ctx.event_log.exists()
    assert len(ctx.event_log.read_text(encoding="utf-8").splitlines()) >= 5
    artifacts = list_registered_artifacts(ctx)
    assert {"log", "transcript", "document"}.issubset({artifact["artifact_type"] for artifact in artifacts})
    tokens_budget = next(row for row in budget_report(ctx) if row["resource_type"] == "tokens")
    assert tokens_budget["current_usage"] > 0
    assert list_memory_entries(ctx, layer="working")
    assert list_memory_entries(ctx, layer="episodic")
    assert list_memory_entries(ctx, layer="semantic")
    retrieval_entries = ctx.retrieval_log.read_text(encoding="utf-8").splitlines()
    assert retrieval_entries
    retrieval_payload = json.loads(retrieval_entries[-1])
    assert retrieval_payload["skill_id"] == skill_cfg["id"]
    assert retrieval_payload["workflow_type"] == skill_cfg["phase"]

    run_outcomes = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))
    run_record = run_outcomes["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] == "awaiting_evidence"
    assert run_record["data"]["policy_check_results"]["missing_artifacts"] == skill_cfg["stage_required_artifacts"]
    assert set(run_record["data"]["attached_artifact_ids"])
    assert len(run_record["data"]["attached_artifact_ids"]) == 3 + len(skill_cfg["handoff_chain"])
    checkpoints = list_checkpoints(ctx, run_id=dispatch_result.run_id)
    assert [row["data"]["checkpoint_kind"] for row in checkpoints] == ["dispatch", "execution"]
    assert checkpoints[-1]["data"]["recoverable"] is True
    assert Path(checkpoints[0]["data"]["storage_path"]).exists()
    assert Path(checkpoints[1]["data"]["storage_path"]).exists()
    assert execution.transcript_file.exists()
    assert execution.final_output_file.exists()


def test_execute_workflow_records_provider_failure_incident(tmp_path) -> None:
    class ExplodingClient:
        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            raise RuntimeError("synthetic provider outage")

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Failure Trace Forge",
    )
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Record provider failure",
        root=root,
        runtime_layout=layout,
    )

    with pytest.raises(RuntimeError, match="synthetic provider outage"):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="Record provider failure",
            run_id=dispatch_result.run_id,
            client=ExplodingClient(),
            runtime_layout=layout,
        )

    ctx = load_or_init_kernel(layout, instance_company)
    incidents = list_incidents(ctx, run_id=dispatch_result.run_id)
    assert len(incidents) == 1
    incident = incidents[0]["data"]
    assert incident["severity"] == "P1"
    assert incident["category"] == "reliability"
    assert incident["source_event_type"] == "workflow_execution_failed"
    assert incident["root_cause"] == "synthetic provider outage"


def test_execute_workflow_tracks_company_workflow_and_agent_budget_usage(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nbudget turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 40 + self.calls, "output_tokens": 20 + self.calls},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Budget Scope Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Track budgets across scopes",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Track budgets across scopes",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    rows = budget_report(ctx)
    company_tokens = next(
        row for row in rows
        if row["scope"] == "company" and row["resource_type"] == "tokens"
    )
    workflow_tokens = next(
        row for row in rows
        if row["scope"] == "workflow" and row["scope_id"] == dispatch_result.run_id and row["resource_type"] == "tokens"
    )
    executed_agents = skill_cfg["handoff_chain"] or skill_cfg["default_agents"]
    agent_token_rows = [
        row for row in rows
        if row["scope"] == "agent" and row["scope_id"] in executed_agents and row["resource_type"] == "tokens"
    ]

    assert workflow_tokens["current_usage"] > 0
    assert company_tokens["current_usage"] == workflow_tokens["current_usage"]
    assert agent_token_rows
    assert sum(row["current_usage"] for row in agent_token_rows) == workflow_tokens["current_usage"]


def test_execute_workflow_blocks_when_budget_hits_hard_stop(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text="Summary\n\nshould not run",
                stop_reason="end_turn",
                usage={"input_tokens": 10, "output_tokens": 10},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Budget Block Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    budgets_payload = json.loads(ctx.budgets_file.read_text(encoding="utf-8"))
    for row in budgets_payload["budgets"]:
        if row["scope"] == "company" and row["resource_type"] == "tokens":
            row["limit"] = 100.0
            row["current_usage"] = 100.0
            row["state"] = "stopped"
            row["policy_tier"] = "hard_stop"
    write_json(ctx.budgets_file, budgets_payload)

    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Block on hard stop",
        root=root,
        runtime_layout=layout,
    )
    client = FakeClient()
    with pytest.raises(ValueError, match="Budget gate blocked action 'agent_turn"):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="Block on hard stop",
            run_id=dispatch_result.run_id,
            client=client,
            runtime_layout=layout,
        )

    assert client.calls == 0
    incidents = list_incidents(ctx, run_id=dispatch_result.run_id)
    assert len(incidents) == 1
    incident = incidents[0]["data"]
    assert incident["severity"] == "P1"
    assert incident["category"] == "budget"
    assert incident["status"] == "open"
    assert incident["checkpoint_id"].endswith("-dispatch")
    assert Path(incident["storage_path"]).exists()


def test_execute_workflow_blocks_before_first_turn_when_prompt_input_exceeds_budget(tmp_path) -> None:
    class NeverRunsClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text="Summary\n\nshould not run",
                stop_reason="end_turn",
                usage={"input_tokens": 100, "output_tokens": 1},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Budget Prompt Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    budgets_payload = json.loads(ctx.budgets_file.read_text(encoding="utf-8"))
    for row in budgets_payload["budgets"]:
        if row["scope"] == "company" and row["resource_type"] == "tokens":
            row["limit"] = 50.0
            row["current_usage"] = 0.0
            row["state"] = "healthy"
            row["policy_tier"] = "warn"
    write_json(ctx.budgets_file, budgets_payload)

    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Block before first expensive turn",
        root=root,
        runtime_layout=layout,
    )
    client = NeverRunsClient()
    with pytest.raises(ValueError, match="Budget gate blocked action 'agent_turn"):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="Block before first expensive turn",
            run_id=dispatch_result.run_id,
            client=client,
            runtime_layout=layout,
            max_tokens=1,
        )

    assert client.calls == 0


def test_execute_workflow_honors_degraded_token_cap_below_floor(tmp_path, monkeypatch) -> None:
    class TrackingClient:
        def __init__(self) -> None:
            self.max_tokens: list[int] = []

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.max_tokens.append(max_tokens)
            return AnthropicMessageResponse(
                id=f"msg-{len(self.max_tokens)}",
                model=model or "claude-sonnet-4-20250514",
                text="Summary\n\nbudget-constrained turn",
                stop_reason="end_turn",
                usage={"input_tokens": 10, "output_tokens": 3},
                raw={},
            )

    monkeypatch.setattr(
        "opentower_cli.workflow_executor.plan_agent_turn",
        lambda *args, **kwargs: {
            "decision": "degrade",
            "recommended_max_tokens": 3,
        },
    )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Degraded Token Forge",
    )
    skill_cfg = instance_skills["skills"][0]
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Honor degraded token caps",
        root=root,
        runtime_layout=instance_runtime_layout(instance_root),
    )
    client = TrackingClient()
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Honor degraded token caps",
        run_id=dispatch_result.run_id,
        client=client,
        runtime_layout=instance_runtime_layout(instance_root),
        max_tokens=128,
    )

    assert client.max_tokens
    assert set(client.max_tokens) == {3}


def test_budget_artifacts_and_memory_cli_inspect_kernel_state(tmp_path, monkeypatch, capsys) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nkernel cli turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 50, "output_tokens": 25},
                raw={},
            )

    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Inspect Kernel")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Populate inspectable kernel state",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Populate inspectable kernel state",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    rc = cli_mod.main(["budget", "--company-root", str(instance_root)])
    budget_out = capsys.readouterr().out
    assert rc == 0
    assert "tokens: usage=" in budget_out

    rc = cli_mod.main(["artifacts", "--company-root", str(instance_root)])
    artifact_out = capsys.readouterr().out
    assert rc == 0
    assert "artifact-" in artifact_out

    rc = cli_mod.main(["memory", "--company-root", str(instance_root), "--layer", "semantic"])
    memory_out = capsys.readouterr().out
    assert rc == 0
    assert "memory-semantic-" in memory_out


def test_checkpoint_and_replay_cli_persist_lineage(tmp_path, monkeypatch, capsys) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nreplay turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 55, "output_tokens": 25},
                raw={},
            )

    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Replay CLI Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Create checkpoint lineage",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Create checkpoint lineage",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )
    ctx = load_or_init_kernel(layout, instance_company)
    execution_checkpoint = next(
        row for row in list_checkpoints(ctx, run_id=dispatch_result.run_id)
        if row["data"]["checkpoint_kind"] == "execution"
    )

    rc = cli_mod.main(["checkpoints", "--company-root", str(instance_root), "--run-id", dispatch_result.run_id])
    checkpoints_out = capsys.readouterr().out
    assert rc == 0
    assert execution_checkpoint["data"]["checkpoint_id"] in checkpoints_out

    rc = cli_mod.main(
        [
            "replay-checkpoint",
            "--company-root",
            str(instance_root),
            "--checkpoint-id",
            execution_checkpoint["data"]["checkpoint_id"],
            "--actor",
            "replay-operator",
        ]
    )
    replay_out = capsys.readouterr().out
    assert rc == 0
    replay_run_id = next(line.split(": ", 1)[1].strip() for line in replay_out.splitlines() if line.startswith("new_run_id: "))
    replay_lineage_id = next(
        line.split(": ", 1)[1].strip() for line in replay_out.splitlines() if line.startswith("replay_lineage_id: ")
    )

    ctx = load_or_init_kernel(layout, instance_company)
    replay_lineage = json.loads(ctx.view_path("replay_lineage_record").read_text(encoding="utf-8"))["records"][replay_lineage_id]
    assert replay_lineage["data"]["source_checkpoint_id"] == execution_checkpoint["data"]["checkpoint_id"]
    assert replay_lineage["data"]["source_run_id"] == dispatch_result.run_id
    replay_run = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{replay_run_id}"]
    assert replay_run["data"]["replay_lineage_id"] == replay_lineage_id
    assert replay_run["data"]["replay_source_checkpoint_id"] == execution_checkpoint["data"]["checkpoint_id"]
    assert replay_run["data"]["recovery_strategy"] == "restart_stage_from_checkpoint"
    assert replay_run["data"]["recovered_from_checkpoint_id"] == execution_checkpoint["data"]["checkpoint_id"]
    assert replay_run["data"]["recovery_context"]["approval_record_ids"] == execution_checkpoint["data"]["snapshot"]["approval_record_ids"]
    assert replay_run["data"]["recovery_context"]["rehydrated_approval_record_ids"] == []
    assert replay_run["data"]["recovery_context"]["artifact_ids"] == execution_checkpoint["data"]["snapshot"]["artifact_ids"]
    assert replay_run["data"]["recovery_context"]["budget_states"] == execution_checkpoint["data"]["snapshot"]["budget_states"]
    assert replay_run["data"]["recovery_artifact_id"] in replay_run["data"]["attached_artifact_ids"]
    assert set(replay_run["data"]["recovery_context"]["artifact_ids"]).isdisjoint(set(replay_run["data"]["attached_artifact_ids"]))
    replay_approvals = [
        row
        for row in json.loads(ctx.view_path("approval_record").read_text(encoding="utf-8"))["records"].values()
        if isinstance(row, dict)
        and row.get("data", {}).get("subject_type") == "run_outcome"
        and row.get("data", {}).get("subject_id") == replay_run_id
    ]
    assert replay_approvals == []
    replay_recovery_artifact = next(
        row for row in list_registered_artifacts(ctx)
        if row["artifact_id"] == replay_run["data"]["recovery_artifact_id"]
    )
    assert set(replay_recovery_artifact["lineage"][-1]["parents"]) == set(execution_checkpoint["data"]["snapshot"]["artifact_ids"])


def test_replay_checkpoint_cli_uses_checkpoint_org_version_after_reorg(tmp_path, monkeypatch, capsys) -> None:
    class FakeClient:
        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            return AnthropicMessageResponse(
                id="msg-replay-reorg",
                model=model or "claude-sonnet-4-20250514",
                text="Summary\n\ncheckpoint replay coverage",
                stop_reason="end_turn",
                usage={"input_tokens": 20, "output_tokens": 10},
                raw={},
            )

    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Replay Reorg Forge",
    )
    skill_cfg, reviewed_run_id, _evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Create checkpoint before reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    execution_checkpoint = next(
        row for row in list_checkpoints(ctx, run_id=reviewed_run_id)
        if row["data"]["checkpoint_kind"] == "execution"
    )
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    renamed_skill = {
        **skill_cfg,
        "id": f"{skill_cfg['id']}-v2",
        "command": f"/{skill_cfg['id']}-v2",
        "source_skill_id": str(skill_cfg.get("source_skill_id", "")).strip() or skill_cfg["id"],
    }
    updated_skills = [
        renamed_skill if row["id"] == skill_cfg["id"] else row
        for row in instance_skills["skills"]
    ]
    proposal = propose_reorg(
        ctx,
        actor="replay-reorg-analyst",
        change_type="workflow_rewire",
        rationale="Rename the skill after the checkpoint and verify replay still targets the original org version.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
            "blueprint_overrides": {"skills": [row["id"] for row in updated_skills]},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="replay-reorg-reviewer",
        rationale="Approved for checkpoint org-version replay coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="replay-reorg-operator")

    rc = cli_mod.main(
        [
            "replay-checkpoint",
            "--company-root",
            str(instance_root),
            "--checkpoint-id",
            execution_checkpoint["data"]["checkpoint_id"],
            "--actor",
            "replay-operator",
        ]
    )
    replay_out = capsys.readouterr().out
    assert rc == 0
    replay_run_id = next(line.split(": ", 1)[1].strip() for line in replay_out.splitlines() if line.startswith("new_run_id: "))

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    ctx = load_or_init_kernel(layout, reloaded_company)
    replay_run = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{replay_run_id}"]
    assert replay_run["org_version_id"] == "v1"
    assert replay_run["data"]["recovery_artifact_id"] in replay_run["data"]["attached_artifact_ids"]
    assert set(replay_run["data"]["recovery_context"]["artifact_ids"]).isdisjoint(set(replay_run["data"]["attached_artifact_ids"]))
    assert replay_run["data"]["skill_id"] == skill_cfg["id"]


def test_replay_checkpoint_execute_uses_checkpoint_snapshot_after_reorg(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Replay Execute Reorg Forge",
    )
    skill_cfg, reviewed_run_id, _evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Create execution checkpoint before reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    execution_checkpoint = next(
        row for row in list_checkpoints(ctx, run_id=reviewed_run_id)
        if row["data"]["checkpoint_kind"] == "execution"
    )
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    renamed_skill = {
        **skill_cfg,
        "id": f"{skill_cfg['id']}-v2",
        "command": f"/{skill_cfg['id']}-v2",
        "source_skill_id": str(skill_cfg.get("source_skill_id", "")).strip() or skill_cfg["id"],
    }
    updated_skills = [
        renamed_skill if row["id"] == skill_cfg["id"] else row
        for row in instance_skills["skills"]
    ]
    proposal = propose_reorg(
        ctx,
        actor="replay-execute-reorg-analyst",
        change_type="workflow_rewire",
        rationale="Rename the live skill after the checkpoint and verify execute uses the checkpoint snapshot.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
            "blueprint_overrides": {"skills": [row["id"] for row in updated_skills]},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="replay-execute-reorg-reviewer",
        rationale="Approved for execute-path checkpoint org-version coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="replay-execute-reorg-operator")

    observed: dict[str, Any] = {}

    class FakeExecutionResult:
        def __init__(self, *, run_id: str) -> None:
            self.transcript_file = tmp_path / f"{run_id}-transcript.md"
            self.final_output_file = tmp_path / f"{run_id}-output.md"
            self.group_chat_file = tmp_path / f"{run_id}-group-chat.md"

    def fake_execute_workflow(
        *,
        repo_root: Path,
        company_cfg: dict[str, Any],
        skill_cfg: dict[str, Any],
        department: str,
        objective: str,
        run_id: str,
        max_tokens: int = 1400,
        temperature: float = 0.2,
        runtime_layout=None,
        kernel_ctx=None,
        **_: Any,
    ) -> FakeExecutionResult:
        observed.update(
            {
                "repo_root": repo_root,
                "company_name": company_cfg["company"]["name"],
                "skill_id": skill_cfg["id"],
                "department": department,
                "objective": objective,
                "run_id": run_id,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "runtime_root": runtime_layout.root if runtime_layout is not None else None,
                "org_version_id": getattr(kernel_ctx, "org_version_id", None),
            }
        )
        return FakeExecutionResult(run_id=run_id)

    monkeypatch.setattr(cli_mod, "execute_workflow", fake_execute_workflow)

    rc = cli_mod.main(
        [
            "replay-checkpoint",
            "--company-root",
            str(instance_root),
            "--checkpoint-id",
            execution_checkpoint["data"]["checkpoint_id"],
            "--actor",
            "replay-execute-operator",
            "--execute",
            "--max-tokens",
            "321",
            "--temperature",
            "0.1",
        ]
    )
    replay_out = capsys.readouterr().out
    assert rc == 0
    replay_run_id = next(line.split(": ", 1)[1].strip() for line in replay_out.splitlines() if line.startswith("new_run_id: "))
    assert observed["repo_root"] == root
    assert observed["company_name"] == instance_company["company"]["name"]
    assert observed["skill_id"] == skill_cfg["id"]
    assert observed["department"] == skill_cfg["department"]
    assert observed["objective"] == "Create execution checkpoint before reorg"
    assert observed["run_id"] == replay_run_id
    assert observed["max_tokens"] == 321
    assert observed["temperature"] == 0.1
    assert observed["org_version_id"] == "v1"

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    ctx = load_or_init_kernel(layout, reloaded_company)
    replay_run = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{replay_run_id}"]
    assert replay_run["org_version_id"] == "v1"


def test_replay_checkpoint_execute_uses_checkpoint_prompt_snapshot_after_in_place_reorg(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Replay Prompt Snapshot Forge",
    )
    skill_cfg, reviewed_run_id, _evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Create prompt snapshot checkpoint before reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    execution_checkpoint = next(
        row for row in list_checkpoints(ctx, run_id=reviewed_run_id)
        if row["data"]["checkpoint_kind"] == "execution"
    )
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    handoff_chain = list(skill_cfg.get("handoff_chain", [])) or list(skill_cfg.get("default_agents", []))
    assert handoff_chain
    lead_agent_id = handoff_chain[0]
    old_charter = next(
        row["charter"]
        for row in current_org["data"]["role_charters"]
        if row["role_id"] == lead_agent_id
    )
    old_summary = skill_cfg["summary"]
    new_charter = "V2 charter that should only appear in the live org prompt."
    new_summary = "V2 summary that should only appear in the live org prompt."
    updated_role_charters = [
        {
            **row,
            "charter": new_charter,
        }
        if row["role_id"] == lead_agent_id
        else row
        for row in current_org["data"]["role_charters"]
    ]
    updated_skills = [
        {
            **row,
            "summary": new_summary,
        }
        if row["id"] == skill_cfg["id"]
        else row
        for row in instance_skills["skills"]
    ]
    proposal = propose_reorg(
        ctx,
        actor="replay-prompt-reorg-analyst",
        change_type="workflow_rewire",
        rationale="Refresh the live prompt definitions while preserving checkpoint replay fidelity.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": updated_role_charters,
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="replay-prompt-reorg-reviewer",
        rationale="Approved for prompt snapshot replay coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="replay-prompt-reorg-operator")
    assert new_charter in (instance_root / "generated" / "agents" / f"{lead_agent_id}.md").read_text(encoding="utf-8")
    assert new_summary in (instance_root / "generated" / "skills" / skill_cfg["id"] / "SKILL.md").read_text(encoding="utf-8")

    captured_system_prompts: list[str] = []

    class FakeClient:
        def create_message(
            self,
            *,
            system: str,
            user_text: str,
            model: str | None = None,
            max_tokens: int = 1400,
            temperature: float = 0.2,
        ):
            captured_system_prompts.append(system)
            return AnthropicMessageResponse(
                id=f"msg-replay-prompt-{len(captured_system_prompts)}",
                model=model or "claude-sonnet-4-20250514",
                text="Summary\n\ncheckpoint prompt snapshot coverage",
                stop_reason="end_turn",
                usage={"input_tokens": 20, "output_tokens": 10},
                raw={},
            )

    monkeypatch.setattr("opentower_cli.workflow_executor.AnthropicMessagesClient", FakeClient)

    rc = cli_mod.main(
        [
            "replay-checkpoint",
            "--company-root",
            str(instance_root),
            "--checkpoint-id",
            execution_checkpoint["data"]["checkpoint_id"],
            "--actor",
            "replay-prompt-operator",
            "--execute",
        ]
    )
    replay_out = capsys.readouterr().out
    assert rc == 0
    assert "transcript_file:" in replay_out
    assert captured_system_prompts
    assert any(old_charter in prompt for prompt in captured_system_prompts)
    assert any(old_summary in prompt for prompt in captured_system_prompts)
    assert all(new_charter not in prompt for prompt in captured_system_prompts)
    assert all(new_summary not in prompt for prompt in captured_system_prompts)


def test_incident_and_resume_cli_record_recovery_lineage(tmp_path, monkeypatch, capsys) -> None:
    class FakeClient:
        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            return AnthropicMessageResponse(
                id="msg-never-runs",
                model=model or "claude-sonnet-4-20250514",
                text="Summary\n\nshould not run",
                stop_reason="end_turn",
                usage={"input_tokens": 10, "output_tokens": 10},
                raw={},
            )

    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Resume CLI Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    budgets_payload = json.loads(ctx.budgets_file.read_text(encoding="utf-8"))
    for row in budgets_payload["budgets"]:
        if row["scope"] == "company" and row["resource_type"] == "tokens":
            row["limit"] = 100.0
            row["current_usage"] = 100.0
            row["state"] = "stopped"
            row["policy_tier"] = "hard_stop"
    write_json(ctx.budgets_file, budgets_payload)

    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Create resumable failure",
        root=root,
        runtime_layout=layout,
    )
    with pytest.raises(ValueError, match="Budget gate blocked action 'agent_turn"):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="Create resumable failure",
            run_id=dispatch_result.run_id,
            client=FakeClient(),
            runtime_layout=layout,
        )

    ctx = load_or_init_kernel(layout, instance_company)
    incident = list_incidents(ctx, run_id=dispatch_result.run_id)[0]["data"]
    incident_resolution_actions = list(incident.get("resolution_actions", []))
    rc = cli_mod.main(["incidents", "--company-root", str(instance_root), "--run-id", dispatch_result.run_id])
    incidents_out = capsys.readouterr().out
    assert rc == 0
    assert incident["incident_id"] in incidents_out

    rc = cli_mod.main(
        [
            "resume-run",
            "--company-root",
            str(instance_root),
            "--run-id",
            dispatch_result.run_id,
            "--actor",
            "resume-operator",
        ]
    )
    resume_out = capsys.readouterr().out
    assert rc == 0
    resumed_run_id = next(line.split(": ", 1)[1].strip() for line in resume_out.splitlines() if line.startswith("new_run_id: "))
    resume_lineage_id = next(
        line.split(": ", 1)[1].strip() for line in resume_out.splitlines() if line.startswith("resume_lineage_id: ")
    )

    ctx = load_or_init_kernel(layout, instance_company)
    resume_lineage = json.loads(ctx.view_path("resume_lineage_record").read_text(encoding="utf-8"))["records"][resume_lineage_id]
    assert resume_lineage["data"]["source_run_id"] == dispatch_result.run_id
    assert resume_lineage["data"]["source_checkpoint_id"] == incident["checkpoint_id"]
    resumed_run = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{resumed_run_id}"]
    assert resumed_run["data"]["resume_lineage_id"] == resume_lineage_id
    assert resumed_run["data"]["resume_source_checkpoint_id"] == incident["checkpoint_id"]
    assert resumed_run["data"]["recovered_from_checkpoint_id"] == incident["checkpoint_id"]
    assert resumed_run["data"]["recovery_context"]["budget_states"]
    assert resumed_run["data"]["recovery_artifact_id"] in resumed_run["data"]["attached_artifact_ids"]
    assert set(resumed_run["data"]["recovery_context"]["artifact_ids"]).isdisjoint(set(resumed_run["data"]["attached_artifact_ids"]))
    resumed_incident = inspect_incident(ctx, incident_id=incident["incident_id"])
    assert resumed_incident["data"]["status"] == incident["status"]
    assert resumed_incident["data"]["resolution_actions"] == incident_resolution_actions


def test_performance_report_materializes_authoritative_scorecards(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills, skill_cfg, run_id, evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Performance Forge",
        objective="Materialize performance scorecards",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)

    rows = performance_report(ctx)
    ledger_path = ctx.views_dir / "performance-ledger.json"
    assert ledger_path.exists()

    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["company_id"] == ctx.company_id
    assert ledger["entries"]
    entry = next(item for item in ledger["entries"] if item["run_id"] == run_id)
    assert entry["skill_id"] == skill_cfg["id"]
    assert entry["workflow_type"] == skill_cfg["phase"]
    assert entry["evidence_complete"] is True
    assert entry["quality_pass"] is True
    assert set(evidence_ids).issubset(set(entry["artifact_ids"]))
    assert len(entry["approval_record_ids"]) == len(skill_cfg["stage_required_reviews"])

    scorecards = {(row["scope_type"], row["scope_id"]): row for row in rows}
    executed_agents = skill_cfg["handoff_chain"] or skill_cfg["default_agents"]
    assert ("company", ctx.company_id) in scorecards
    assert ("workflow", skill_cfg["phase"]) in scorecards
    assert ("skill", skill_cfg["id"]) in scorecards
    for agent_id in executed_agents:
        assert ("role", agent_id) in scorecards
        assert ("agent", agent_id) in scorecards

    company_score = scorecards[("company", ctx.company_id)]
    assert company_score["throughput"] == 1.0
    assert company_score["evidence_completion_rate"] == 1.0
    assert company_score["quality_pass_rate"] == 1.0
    assert company_score["handoff_quality"] == 1.0
    assert company_score["confidence"] > 0.8
    assert company_score["kpi_contribution"]["run_count"] == 1
    assert company_score["kpi_contribution"]["token_usage"] > 0
    assert company_score["source_run_ids"] == [run_id]
    assert company_score["source_budget_ids"]
    assert company_score["source_budget_usage_ids"]
    assert set(evidence_ids).issubset(set(company_score["source_artifact_ids"]))

    agent_score = scorecards[("agent", executed_agents[0])]
    assert agent_score["kpi_contribution"]["run_count"] == 1
    assert agent_score["kpi_contribution"]["token_usage"] > 0
    assert agent_score["source_run_ids"] == [run_id]


def test_performance_report_filters_runs_by_created_timestamp(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills, _skill_cfg, run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Performance Timestamp Forge",
        objective="Preserve immutable run timestamps in filtered reports",
    )
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    run_view_path = ctx.view_path("run_outcome")
    run_view = json.loads(run_view_path.read_text(encoding="utf-8"))
    run_record = run_view["records"][f"run-{run_id}"]
    created_at_utc = run_record["created_at_utc"]
    run_record["updated_at_utc"] = "2099-01-01T00:00:00+00:00"
    run_view_path.write_text(json.dumps(run_view, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    filtered_rows = performance_report(ctx, until_utc=created_at_utc)
    filtered_company = next(row for row in filtered_rows if row["scope_type"] == "company")

    assert filtered_company["source_run_ids"] == [run_id]


def test_filtered_performance_report_does_not_overwrite_authoritative_ledger(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Performance Ledger Forge",
    )
    _skill_cfg, run_id_one, _ = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Populate first reviewed run",
    )
    _skill_cfg, run_id_two, _ = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Populate second reviewed run",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    run_view = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"]
    cycle_id_two = run_view[f"run-{run_id_two}"]["data"]["cycle_id"]
    ledger_path = ctx.views_dir / "performance-ledger.json"

    performance_report(ctx)
    canonical_before = json.loads(ledger_path.read_text(encoding="utf-8"))

    filtered_rows = performance_report(ctx, cycle_id=cycle_id_two)
    canonical_after = json.loads(ledger_path.read_text(encoding="utf-8"))
    filtered_company = next(row for row in filtered_rows if row["scope_type"] == "company")
    persisted_company = next(row for row in canonical_after["scorecards"] if row["scope_type"] == "company")

    assert set(filtered_company["source_run_ids"]) == {run_id_two}
    assert canonical_after == canonical_before
    assert set(persisted_company["source_run_ids"]) == {run_id_one, run_id_two}


def test_performance_report_scopes_budget_burn_to_filtered_run_set(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Performance Scope Forge",
    )
    skill_cfg, run_id_one, _ = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Populate first reviewed run",
    )
    skill_cfg, run_id_two, _ = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Populate second reviewed run",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    run_view = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"]
    cycle_id_two = run_view[f"run-{run_id_two}"]["data"]["cycle_id"]
    selected_agent = (skill_cfg["handoff_chain"] or skill_cfg["default_agents"])[0]

    unfiltered_rows = performance_report(ctx)
    filtered_rows = performance_report(ctx, cycle_id=cycle_id_two)
    unfiltered_company = next(row for row in unfiltered_rows if row["scope_type"] == "company")
    filtered_company = next(row for row in filtered_rows if row["scope_type"] == "company")

    assert set(unfiltered_company["source_run_ids"]) == {run_id_one, run_id_two}
    assert filtered_company["source_run_ids"] == [run_id_two]
    assert filtered_company["budget_burn"] > 0
    assert filtered_company["budget_burn"] < unfiltered_company["budget_burn"]
    assert unfiltered_company["budget_burn"] == pytest.approx(filtered_company["budget_burn"] * 2, rel=1e-3)
    assert len(unfiltered_company["source_budget_usage_ids"]) > len(filtered_company["source_budget_usage_ids"])

    unfiltered_agent_rows = performance_report(ctx, agent_id=selected_agent)
    filtered_agent_rows = performance_report(ctx, cycle_id=cycle_id_two, agent_id=selected_agent)
    unfiltered_agent = next(
        row for row in unfiltered_agent_rows
        if row["scope_type"] == "agent" and row["scope_id"] == selected_agent
    )
    filtered_agent = next(
        row for row in filtered_agent_rows
        if row["scope_type"] == "agent" and row["scope_id"] == selected_agent
    )

    assert set(unfiltered_agent["source_run_ids"]) == {run_id_one, run_id_two}
    assert filtered_agent["source_run_ids"] == [run_id_two]
    assert filtered_agent["budget_burn"] > 0
    assert filtered_agent["budget_burn"] < unfiltered_agent["budget_burn"]
    assert unfiltered_agent["budget_burn"] == pytest.approx(filtered_agent["budget_burn"] * 2, abs=1e-4)
    assert len(unfiltered_agent["source_budget_usage_ids"]) > len(filtered_agent["source_budget_usage_ids"])


def test_performance_report_uses_historical_skill_metadata_for_org_version_filters(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Historical Performance Forge",
    )
    skill_cfg_v1, run_id_v1, _ = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Populate v1 performance run",
        skill_id=instance_skills["skills"][0]["id"],
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    original_agents = skill_cfg_v1["handoff_chain"] or skill_cfg_v1["default_agents"]
    old_agent = original_agents[0]
    new_agent = next(
        charter["role_id"]
        for charter in current_org["data"]["role_charters"]
        if charter["role_id"] not in original_agents
    )
    updated_skill = {
        **skill_cfg_v1,
        "default_agents": [new_agent],
        "handoff_chain": [new_agent],
        "escalation_path": [new_agent],
    }
    updated_skills = [
        updated_skill if row["id"] == skill_cfg_v1["id"] else row
        for row in instance_skills["skills"]
    ]
    proposal = propose_reorg(
        ctx,
        actor="historical-performance-analyst",
        change_type="workflow_rewire",
        rationale="Reassign the active handoff agent while keeping the skill id stable.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="historical-performance-reviewer",
        rationale="Approved for historical performance org-version coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="historical-performance-operator")

    reloaded_company, reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    skill_cfg_v2, run_id_v2, _ = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=reloaded_company,
        instance_skills=reloaded_skills,
        objective="Populate v2 performance run",
        skill_id=skill_cfg_v1["id"],
    )
    assert (skill_cfg_v2["handoff_chain"] or skill_cfg_v2["default_agents"])[0] == new_agent

    ctx = load_or_init_kernel(layout, reloaded_company)
    v1_agent_rows = performance_report(ctx, org_version_id="v1", agent_id=old_agent)
    v1_agent = next(
        row for row in v1_agent_rows
        if row["scope_type"] == "agent" and row["scope_id"] == old_agent
    )
    assert run_id_v1 in v1_agent["source_run_ids"]
    assert run_id_v2 not in v1_agent["source_run_ids"]

    v1_role_rows = performance_report(ctx, org_version_id="v1", role_id=old_agent)
    v1_role = next(
        row for row in v1_role_rows
        if row["scope_type"] == "role" and row["scope_id"] == old_agent
    )
    assert v1_role["source_run_ids"] == [run_id_v1]

    v2_agent_rows = performance_report(ctx, org_version_id="v2", agent_id=new_agent)
    v2_agent = next(
        row for row in v2_agent_rows
        if row["scope_type"] == "agent" and row["scope_id"] == new_agent
    )
    assert v2_agent["source_run_ids"] == [run_id_v2]


def test_review_run_outcome_preserves_org_version_across_reorg(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nreorg review turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 64, "output_tokens": 32},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Run Version Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Establish governed baseline before reorg",
    )
    skill_cfg, dispatch_result, evidence_ids = prepare_reviewable_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Create a run before reorg and review it after reorg",
        client=FakeClient(),
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    proposal = propose_reorg(
        ctx,
        actor="run-version-analyst",
        change_type="boundary_change",
        rationale="Apply a benign reorg between execution and review.",
        expected_kpi_impact={"throughput_delta": 0.02},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": {
                **current_org["data"]["org_graph"],
                "departments": [
                    *current_org["data"]["org_graph"]["departments"],
                    {
                        "department_id": "run-version-council",
                        "name": "Run Version Council",
                        "owner": ctx.owner_role,
                        "agents": [ctx.owner_role],
                    },
                ],
            },
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
        },
        evidence_scope_type="company",
    )
    assert proposal["recommendation_state"] == "governed_change"
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="run-version-reviewer",
        rationale="Approved for org-version preservation coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="run-version-operator")

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_ctx = load_or_init_kernel(layout, reloaded_company)
    for review_kind in skill_cfg.get("stage_required_reviews", []):
        review_run_outcome(
            reloaded_ctx,
            run_id=dispatch_result.run_id,
            reviewer=f"{review_kind}-reviewer",
            rationale=f"{review_kind} after reorg.",
            review_kind=review_kind,
            reviewed_artifact_ids=evidence_ids,
            approve=True,
        )

    run_record = json.loads(reloaded_ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["org_version_id"] == "v1"

    v1_rows = performance_report(reloaded_ctx, org_version_id="v1")
    v1_company = next(row for row in v1_rows if row["scope_type"] == "company")
    assert dispatch_result.run_id in v1_company["source_run_ids"]
    assert all(
        dispatch_result.run_id not in row.get("source_run_ids", [])
        for row in performance_report(reloaded_ctx, org_version_id="v2")
    )


def test_performance_cli_prints_filtered_scorecards(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, _instance_company, _instance_skills, skill_cfg, run_id, evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Performance CLI Forge",
        objective="Inspect filtered performance",
    )
    selected_agent = (skill_cfg["handoff_chain"] or skill_cfg["default_agents"])[0]

    rc = cli_mod.main(
        [
            "performance",
            "--company-root",
            str(instance_root),
            "--workflow-type",
            skill_cfg["phase"],
            "--agent-id",
            selected_agent,
        ]
    )
    performance_out = capsys.readouterr().out
    assert rc == 0
    assert "scope=company" in performance_out
    assert f"scope=workflow id={skill_cfg['phase']}" in performance_out
    assert f"scope=skill id={skill_cfg['id']}" in performance_out
    assert f"scope=agent id={selected_agent}" in performance_out
    assert f"source_runs={run_id}" in performance_out
    assert evidence_ids[0] in performance_out


def test_reorg_lifecycle_creates_org_versions_and_rollback_history(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills, _skill_cfg, run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Reorg Forge",
        objective="Create ledger evidence for reorg",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    baseline_departments = list(current_org["data"]["org_graph"]["departments"])

    proposal = propose_reorg(
        ctx,
        actor="reorg-analyst",
        change_type="boundary_change",
        rationale="Split out a live-ops pod after sustained workflow pressure.",
        expected_kpi_impact={"throughput_delta": 0.2, "quality_pass_rate_delta": 0.1},
        rollback_plan={"steps": ["restore previous org snapshot", "reactivate previous ownership map"]},
        changes={
            "org_graph": {
                **current_org["data"]["org_graph"],
                "departments": [
                    *baseline_departments,
                    {
                        "department_id": "live-ops-pod",
                        "name": "Live Ops Pod",
                        "owner": ctx.owner_role,
                        "agents": [ctx.owner_role],
                    },
                ],
            },
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
        },
        evidence_scope_type="company",
    )
    assert proposal["current_org_version_id"] == "v1"
    assert proposal["proposed_org_version_id"] == "v2"
    assert proposal["ledger_evidence"]["source_run_ids"] == [run_id]
    assert proposal["ledger_evidence"]["source_artifact_ids"]
    validate_payload(root, "reorg", proposal)
    assert any(row["proposal_id"] == proposal["proposal_id"] for row in list_reorg_proposals(ctx))

    with pytest.raises(ValueError, match="exact required artifact IDs"):
        review_reorg_proposal(
            ctx,
            proposal_id=proposal["proposal_id"],
            reviewer="reorg-reviewer",
            rationale="Approve the governed org change without explicit evidence review.",
            approve=True,
            reviewed_artifact_ids=[],
        )

    reviewed = review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="reorg-reviewer",
        rationale="Approve the governed org change.",
        approve=True,
    )
    assert reviewed["approval_state"] == "approved"
    approvals = json.loads(ctx.view_path("approval_record").read_text(encoding="utf-8"))["records"]
    reorg_approval = approvals[reviewed["approval_record_id"]]
    assert reorg_approval["data"]["reviewed_artifact_ids"] == proposal["ledger_evidence"]["source_artifact_ids"]

    applied = apply_reorg(
        ctx,
        proposal_id=proposal["proposal_id"],
        actor="reorg-operator",
    )
    assert applied["status"] == "applied"

    active_org_version = json.loads((instance_root / "active-org-version.json").read_text(encoding="utf-8"))
    assert active_org_version["org_version_id"] == "v2"
    assert (instance_root / "org-versions" / "v2" / "blueprint.json").exists()
    assert (instance_root / "org-versions" / "v2" / "skill-catalog.json").exists()

    reloaded_ctx = load_or_init_kernel(layout, instance_company)
    updated_org = json.loads(reloaded_ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    assert updated_org["org_version_id"] == "v2"
    assert any(
        department["department_id"] == "live-ops-pod"
        for department in updated_org["data"]["org_graph"]["departments"]
    )

    history_after_apply = list_org_history(ctx)
    assert [row["org_version_id"] for row in history_after_apply][-2:] == ["v1", "v2"]
    assert history_after_apply[-1]["status"] == "active"

    rolled_back = rollback_reorg(
        reloaded_ctx,
        proposal_id=proposal["proposal_id"],
        actor="reorg-operator",
        rationale="Restore the previous org layout.",
    )
    assert rolled_back["status"] == "rolled_back"
    assert rolled_back["rollback_org_version_id"] == "v3"

    rollback_active_org_version = json.loads((instance_root / "active-org-version.json").read_text(encoding="utf-8"))
    assert rollback_active_org_version["org_version_id"] == "v3"
    assert (instance_root / "org-versions" / "v3" / "blueprint.json").exists()

    rollback_ctx = load_or_init_kernel(layout, instance_company)
    restored_org = json.loads(rollback_ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    assert restored_org["org_version_id"] == "v3"
    assert all(
        department["department_id"] != "live-ops-pod"
        for department in restored_org["data"]["org_graph"]["departments"]
    )

    history_after_rollback = list_org_history(ctx)
    assert [row["org_version_id"] for row in history_after_rollback][-3:] == ["v1", "v2", "v3"]
    assert history_after_rollback[-2]["status"] == "rolled_back"
    assert history_after_rollback[-1]["status"] == "active"


def test_apply_reorg_regenerates_generated_skill_definitions(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nreorg turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 40, "output_tokens": 20},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills, _skill_cfg, _run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Reorg Runtime Forge",
        objective="Create evidence for runtime reorg",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    original_skill = instance_skills["skills"][0]
    new_department_id = "reorg-runtime-pod"
    source_department = current_org["data"]["org_graph"]["departments"][0]
    moved_department_agents = list(dict.fromkeys([source_department["owner"], *source_department["agents"]]))
    renamed_skill = {
        **original_skill,
        "id": f"{original_skill['id']}-reorg",
        "command": f"/{original_skill['id']}-reorg",
        "summary": "Reorganized workflow stage: sync rollout\nKeep YAML-safe regeneration #notes",
        "department": new_department_id,
        "source_skill_id": str(original_skill.get("source_skill_id", "")).strip() or original_skill["id"],
    }
    updated_skills = [renamed_skill, *instance_skills["skills"][1:]]

    proposal = propose_reorg(
        ctx,
        actor="reorg-runtime-analyst",
        change_type="workflow_rewire",
        rationale="Rename the primary stage and regenerate company runtime prompts.",
        expected_kpi_impact={"throughput_delta": 0.1},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": {
                **current_org["data"]["org_graph"],
                "departments": [
                    *current_org["data"]["org_graph"]["departments"],
                    {
                        "department_id": new_department_id,
                        "name": "Reorg Runtime Pod",
                        "owner": source_department["owner"],
                        "agents": moved_department_agents,
                    },
                ],
            },
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
            "blueprint_overrides": {"skills": [row["id"] for row in updated_skills]},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="reorg-runtime-reviewer",
        rationale="Approved for runtime regeneration coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="reorg-runtime-operator")

    generated_skill_path = instance_root / "generated" / "skills" / renamed_skill["id"] / "SKILL.md"
    assert generated_skill_path.exists()
    generated_text = generated_skill_path.read_text(encoding="utf-8")
    generated_frontmatter = generated_text[4 : generated_text.find("\n---\n", 4)]
    assert yaml.safe_load(generated_frontmatter)["summary"] == renamed_skill["summary"]

    runtime_company, runtime_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    runtime_skill = next(row for row in runtime_skills["skills"] if row["id"] == renamed_skill["id"])
    assert runtime_skill["department"] == new_department_id
    assert any(row["id"] == new_department_id and renamed_skill["id"] in row["skills"] for row in runtime_company["departments"])
    dispatch_result = dispatch(
        company_cfg=runtime_company,
        skills_cfg=runtime_skills,
        department=new_department_id,
        skill_id=runtime_skill["id"],
        objective="Verify regenerated skill runtime",
        root=root,
        runtime_layout=layout,
    )
    execution = execute_workflow(
        repo_root=root,
        company_cfg=runtime_company,
        skill_cfg=runtime_skill,
        department=new_department_id,
        objective="Verify regenerated skill runtime",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )
    assert execution.transcript_file.exists()


def test_apply_reorg_rejects_invalid_runtime_snapshot_before_activation(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills, _skill_cfg, _run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Invalid Reorg Forge",
        objective="Create evidence for invalid reorg validation",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    invalid_skills = [
        {
            **instance_skills["skills"][0],
            "command": "/wrong-command",
        },
        *instance_skills["skills"][1:],
    ]
    proposal = propose_reorg(
        ctx,
        actor="invalid-reorg-analyst",
        change_type="workflow_rewire",
        rationale="Attempt to apply an invalid runtime snapshot.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": invalid_skills},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="invalid-reorg-reviewer",
        rationale="Approved to verify pre-activation validation.",
        approve=True,
    )

    with pytest.raises(ValueError, match="Invalid reorg snapshot"):
        apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="invalid-reorg-operator")

    active_org_version = json.loads((instance_root / "active-org-version.json").read_text(encoding="utf-8"))
    assert active_org_version["org_version_id"] == "v1"
    assert not (instance_root / "org-versions" / "v2").exists()


def test_apply_reorg_validates_runtime_within_company_root(tmp_path, monkeypatch) -> None:
    from opentower_cli import collaboration_kernel as collaboration_kernel_mod

    root = repo_root()
    instance_root, instance_company, instance_skills, _skill_cfg, _run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Reorg Validation Root Forge",
        objective="Create evidence for temp-safe reorg validation",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    updated_skills = [
        {
            **instance_skills["skills"][0],
            "summary": "Reorg validation should stage under the instance root",
        },
        *instance_skills["skills"][1:],
    ]
    proposal = propose_reorg(
        ctx,
        actor="reorg-root-analyst",
        change_type="workflow_rewire",
        rationale="Ensure reorg validation does not depend on the process temp directory.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="reorg-root-reviewer",
        rationale="Approved for company-root staging coverage.",
        approve=True,
    )
    staged_dirs: list[Path] = []

    def fake_create_validation_staging_root(parent: Path, *, prefix: str) -> Path:
        assert parent.resolve() == instance_root.resolve()
        candidate = parent / f"{prefix}fixture-{len(staged_dirs)}"
        candidate.mkdir(parents=True, exist_ok=False)
        staged_dirs.append(candidate)
        return candidate

    monkeypatch.setattr(
        collaboration_kernel_mod,
        "_create_validation_staging_root",
        fake_create_validation_staging_root,
    )
    applied = apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="reorg-root-operator")

    assert applied["status"] == "applied"
    assert json.loads((instance_root / "active-org-version.json").read_text(encoding="utf-8"))["org_version_id"] == "v2"
    assert staged_dirs
    assert all(not path.exists() for path in staged_dirs)
    assert not list(instance_root.glob(".opentower-reorg-validate-*"))


def test_apply_reorg_regenerates_blueprint_derived_sections_for_skill_catalog_changes(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills, _skill_cfg, _run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Blueprint Derived Forge",
        objective="Create evidence for blueprint derived-section regeneration",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    original_skill = instance_skills["skills"][0]
    rewritten_skill = {
        **original_skill,
        "id": f"{original_skill['id']}-reorg",
        "command": f"/{original_skill['id']}-reorg",
        "source_skill_id": str(original_skill.get("source_skill_id", "")).strip() or original_skill["id"],
        "acceptance_checks": [*original_skill["acceptance_checks"], "reorg-derived-proof"],
        "output": [*original_skill["output"], "reorg-derived-report"],
    }
    updated_skills = [rewritten_skill, *instance_skills["skills"][1:]]

    proposal = propose_reorg(
        ctx,
        actor="derived-blueprint-analyst",
        change_type="workflow_rewire",
        rationale="Regenerate blueprint-derived sections from the updated skill catalog.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="derived-blueprint-reviewer",
        rationale="Approved for derived blueprint regeneration coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="derived-blueprint-operator")

    active_blueprint = json.loads((instance_root / "blueprint.json").read_text(encoding="utf-8"))
    validate_blueprint(root, active_blueprint)

    assert active_blueprint["skills"][0] == rewritten_skill["id"]
    assert all(row["skill_id"] != original_skill["id"] for row in active_blueprint["skill_graph"]["skills"])

    skill_graph_row = next(
        row for row in active_blueprint["skill_graph"]["skills"]
        if row["skill_id"] == rewritten_skill["id"]
    )
    review_gate_row = next(
        row for row in active_blueprint["review_gates"]
        if row["skill_id"] == rewritten_skill["id"]
    )
    assert skill_graph_row["acceptance_checks"] == rewritten_skill["acceptance_checks"]
    assert review_gate_row["required_outputs"] == rewritten_skill["output"]


def test_apply_reorg_persists_skill_catalog_changes_into_blueprint_without_blueprint_overrides(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills, _skill_cfg, _run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Blueprint Sync Forge",
        objective="Create evidence for blueprint skill catalog sync",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    updated_skills = [
        {
            **instance_skills["skills"][0],
            "summary": "Blueprint-synced skill catalog summary",
        },
        *instance_skills["skills"][1:],
    ]
    proposal = propose_reorg(
        ctx,
        actor="blueprint-sync-analyst",
        change_type="workflow_rewire",
        rationale="Update only the skill catalog and ensure blueprint persistence stays aligned.",
        expected_kpi_impact={"throughput_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": {"skills": updated_skills},
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="blueprint-sync-reviewer",
        rationale="Approved for blueprint skill-catalog sync coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="blueprint-sync-operator")

    active_blueprint = json.loads((instance_root / "blueprint.json").read_text(encoding="utf-8"))
    persisted_skill = next(
        row for row in active_blueprint["skill_catalog"]["skills"]
        if row["id"] == updated_skills[0]["id"]
    )
    assert persisted_skill["summary"] == "Blueprint-synced skill catalog summary"
    assert active_blueprint["skills"][0] == updated_skills[0]["id"]

    versioned_catalog = json.loads((instance_root / "org-versions" / "v2" / "skill-catalog.json").read_text(encoding="utf-8"))
    versioned_skill = next(
        row for row in versioned_catalog["skills"]
        if row["id"] == updated_skills[0]["id"]
    )
    assert versioned_skill["summary"] == persisted_skill["summary"]


def test_apply_reorg_syncs_policy_record_when_blueprint_policy_changes(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills, _skill_cfg, _run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Policy Sync Forge",
        objective="Create evidence for policy-sync reorg coverage",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    original_policy = json.loads(ctx.view_path("policy_record").read_text(encoding="utf-8"))["records"]["policy-company-default"]

    updated_policy_constraints = dict(ctx.blueprint.get("policy_constraints", {}))
    updated_policy_constraints["memory_policy"] = "Reorg-governed semantic approval policy."
    updated_evidence_contract = dict(ctx.blueprint.get("evidence_contract", {}))
    updated_evidence_contract["required_artifacts"] = [
        *updated_evidence_contract.get("required_artifacts", []),
        "reorg-policy-proof",
    ]

    proposal = propose_reorg(
        ctx,
        actor="policy-sync-analyst",
        change_type="policy_refresh",
        rationale="Apply a reorg that changes the active blueprint policy baseline.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.05},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "blueprint_overrides": {
                "policy_constraints": updated_policy_constraints,
                "evidence_contract": updated_evidence_contract,
            },
        },
        evidence_scope_type="company",
    )
    reviewed = review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="policy-sync-reviewer",
        rationale="Approved for policy baseline synchronization coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="policy-sync-operator")

    reloaded_ctx = load_or_init_kernel(layout, instance_company)
    policy_record = json.loads(reloaded_ctx.view_path("policy_record").read_text(encoding="utf-8"))["records"]["policy-company-default"]
    assert policy_record["data"] != original_policy["data"]
    assert policy_record["data"] == {
        "policy_constraints": updated_policy_constraints,
        "evidence_contract": updated_evidence_contract,
        "operating_loops": ctx.blueprint.get("operating_loops", []),
    }
    assert policy_record["org_version_id"] == "v2"
    assert policy_record["provenance"]["proposal_id"] == proposal["proposal_id"]
    assert policy_record["provenance"]["approval_record_id"] == reviewed["approval_record_id"]
    assert policy_record["provenance"]["source"] == "reorg_apply"


def test_apply_reorg_updates_policy_owner_when_org_owner_changes(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills, _skill_cfg, _run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Policy Owner Forge",
        objective="Create evidence for owner-changing reorg coverage",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    current_owner = current_org["data"]["decision_rights"]["org_owner"]
    candidate_roles = [
        str(role).strip()
        for department in current_org["data"]["org_graph"]["departments"]
        for role in [department.get("owner"), *department.get("agents", [])]
        if str(role).strip()
    ]
    new_owner = next((role for role in candidate_roles if role != current_owner), None)
    assert new_owner is not None

    proposal = propose_reorg(
        ctx,
        actor="policy-owner-analyst",
        change_type="owner_change",
        rationale="Route governance ownership to a different org owner after reorg approval.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.02},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": {
                **current_org["data"]["decision_rights"],
                "org_owner": new_owner,
            },
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="policy-owner-reviewer",
        rationale="Approved for owner-transfer coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="policy-owner-operator")

    reloaded_ctx = load_or_init_kernel(layout, instance_company)
    policy_record = json.loads(reloaded_ctx.view_path("policy_record").read_text(encoding="utf-8"))["records"]["policy-company-default"]
    assert policy_record["owner_role"] == new_owner

    governance_proposal = propose_governance_change(
        reloaded_ctx,
        subject_type="policy_record",
        subject_id="policy-company-default",
        actor="policy-owner-operator",
        rationale="Validate that follow-up governance routes to the new owner.",
        proposed_state="active",
        data={
            **policy_record["data"],
            "policy_constraints": {
                **policy_record["data"]["policy_constraints"],
                "memory_policy": "Updated after ownership transfer.",
            },
        },
    )
    assert governance_proposal["owner_role"] == new_owner


def test_reorg_cli_proposes_applies_rolls_back_and_lists_history(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, _instance_skills, _skill_cfg, _run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="CLI Reorg Forge",
        objective="Create reorg evidence for CLI",
    )
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    changes_path = tmp_path / "reorg-changes.json"
    changes_path.write_text(
        json.dumps(
            {
                "org_graph": {
                    **current_org["data"]["org_graph"],
                    "departments": [
                        *current_org["data"]["org_graph"]["departments"],
                        {
                            "department_id": "qa-council",
                            "name": "QA Council",
                            "owner": ctx.owner_role,
                            "agents": [ctx.owner_role],
                        },
                    ],
                },
                "role_charters": current_org["data"]["role_charters"],
                "decision_rights": current_org["data"]["decision_rights"],
            }
        ),
        encoding="utf-8",
    )
    expected_path = tmp_path / "reorg-impact.json"
    expected_path.write_text(json.dumps({"quality_pass_rate_delta": 0.15}), encoding="utf-8")
    rollback_path = tmp_path / "reorg-rollback.json"
    rollback_path.write_text(json.dumps({"steps": ["restore previous org snapshot"]}), encoding="utf-8")

    rc = cli_mod.main(
        [
            "propose-reorg",
            "--company-root",
            str(instance_root),
            "--actor",
            "cli-reorg-analyst",
            "--change-type",
            "control_role_insertion",
            "--rationale",
            "Insert a QA council to tighten release governance.",
            "--changes-file",
            str(changes_path),
            "--expected-kpi-impact-file",
            str(expected_path),
            "--rollback-plan-file",
            str(rollback_path),
            "--evidence-scope-type",
            "company",
        ]
    )
    propose_out = capsys.readouterr().out
    assert rc == 0
    proposal_id = next(line.split(": ", 1)[1] for line in propose_out.splitlines() if line.startswith("proposal_id: "))
    proposal = next(row for row in list_reorg_proposals(ctx) if row["proposal_id"] == proposal_id)

    rc = cli_mod.main(
        [
            "approve-reorg",
            "--company-root",
            str(instance_root),
            "--proposal-id",
            proposal_id,
            "--reviewer",
            "cli-reorg-reviewer",
            "--approve",
            "--rationale",
            "Approve the CLI reorg.",
            *[item for artifact_id in proposal["ledger_evidence"]["source_artifact_ids"] for item in ("--artifact-id", artifact_id)],
        ]
    )
    approve_out = capsys.readouterr().out
    assert rc == 0
    assert "approval_state: approved" in approve_out

    rc = cli_mod.main(
        [
            "apply-reorg",
            "--company-root",
            str(instance_root),
            "--proposal-id",
            proposal_id,
            "--actor",
            "cli-reorg-operator",
        ]
    )
    apply_out = capsys.readouterr().out
    assert rc == 0
    assert "status: applied" in apply_out
    assert "proposed_org_version_id: v2" in apply_out

    rc = cli_mod.main(["org-history", "--company-root", str(instance_root)])
    history_out = capsys.readouterr().out
    assert rc == 0
    assert "v2 [active]" in history_out

    rc = cli_mod.main(["org-history", "--company-root", str(instance_root), "--include-proposals"])
    proposal_out = capsys.readouterr().out
    assert rc == 0
    assert proposal_id in proposal_out

    rc = cli_mod.main(
        [
            "rollback-reorg",
            "--company-root",
            str(instance_root),
            "--proposal-id",
            proposal_id,
            "--actor",
            "cli-reorg-operator",
            "--rationale",
            "Rollback the CLI reorg.",
        ]
    )
    rollback_out = capsys.readouterr().out
    assert rc == 0
    assert "status: rolled_back" in rollback_out
    assert "rollback_org_version_id: v3" in rollback_out

    rc = cli_mod.main(["org-history", "--company-root", str(instance_root)])
    rollback_history_out = capsys.readouterr().out
    assert rc == 0
    assert "v3 [active]" in rollback_history_out


def test_governance_cli_proposes_reviews_and_applies_policy_write(tmp_path, capsys) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="CLI Governance Forge")
    payload_path = tmp_path / "policy-update.json"
    payload_path.write_text(
        json.dumps(
            {
                "policy_constraints": {"memory_policy": "CLI-governed semantic rules."},
                "evidence_contract": {"required_artifacts": ["audit-log"]},
                "operating_loops": ["backlog", "review"],
            }
        ),
        encoding="utf-8",
    )

    rc = cli_mod.main(
        [
            "propose-write",
            "--company-root",
            str(instance_root),
            "--subject-type",
            "policy_record",
            "--subject-id",
            "policy-company-default",
            "--actor",
            "cli-policy-owner",
            "--rationale",
            "Route policy change through governed CLI flow.",
            "--data-file",
            str(payload_path),
            "--state",
            "active",
        ]
    )
    propose_out = capsys.readouterr().out
    assert rc == 0
    proposal_line = next(line for line in propose_out.splitlines() if line.startswith("proposal_id: "))
    proposal_id = proposal_line.split(": ", 1)[1]

    rc = cli_mod.main(["governance", "--company-root", str(instance_root)])
    governance_out = capsys.readouterr().out
    assert rc == 0
    assert proposal_id in governance_out

    rc = cli_mod.main(
        [
            "review-write",
            "--company-root",
            str(instance_root),
            "--proposal-id",
            proposal_id,
            "--reviewer",
            "cli-reviewer",
            "--approve",
            "--rationale",
            "Approve CLI-governed policy update.",
        ]
    )
    review_out = capsys.readouterr().out
    assert rc == 0
    assert "status: approved" in review_out

    rc = cli_mod.main(
        [
            "apply-write",
            "--company-root",
            str(instance_root),
            "--proposal-id",
            proposal_id,
            "--actor",
            "cli-operator",
        ]
    )
    apply_out = capsys.readouterr().out
    assert rc == 0
    assert "status: applied" in apply_out

    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    policy_record = json.loads(ctx.view_path("policy_record").read_text(encoding="utf-8"))["records"]["policy-company-default"]
    assert policy_record["provenance"]["proposal_id"] == proposal_id
    assert policy_record["data"]["policy_constraints"]["memory_policy"] == "CLI-governed semantic rules."


def test_propose_write_cli_rejects_org_shape_subject_type(monkeypatch) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    with pytest.raises(SystemExit):
        cli_mod.main(
            [
                "propose-write",
                "--subject-type",
                "org_shape_record",
                "--subject-id",
                "org-shape-current",
                "--actor",
                "cli-actor",
                "--rationale",
                "Should be rejected.",
                "--data-file",
                "dummy.json",
            ]
        )


def test_governed_policy_writes_require_approved_proposal(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Conflict Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    original_policy = json.loads(ctx.view_path("policy_record").read_text(encoding="utf-8"))["records"]["policy-company-default"]

    with pytest.raises(PermissionError, match="requires an approved governance proposal"):
        upsert_authoritative_record(
            ctx,
            record_type="policy_record",
            record_id="policy-company-default",
            owner_role=ctx.owner_role,
            actor="alternate-policy-owner",
            state="active",
            provenance={"reason": "direct ungoverned change"},
            data={
                "policy_constraints": {"memory_policy": "Tighten semantic approval rules."},
                "evidence_contract": {"required_artifacts": ["audit-log"]},
                "operating_loops": ["backlog", "review"],
            },
        )

    proposal = propose_governance_change(
        ctx,
        subject_type="policy_record",
        subject_id="policy-company-default",
        actor="alternate-policy-owner",
        rationale="Propose stricter semantic approval rules.",
        proposed_state="active",
        data={
            "policy_constraints": {"memory_policy": "Tighten semantic approval rules."},
            "evidence_contract": {"required_artifacts": ["audit-log"]},
            "operating_loops": ["backlog", "review"],
        },
    )
    assert proposal["status"] == "pending_approval"
    assert any(row["proposal_id"] == proposal["proposal_id"] for row in list_governance_proposals(ctx))
    current_policy = json.loads(ctx.view_path("policy_record").read_text(encoding="utf-8"))["records"]["policy-company-default"]
    assert current_policy["data"] == original_policy["data"]
    reviewed = review_governance_proposal(
        ctx,
        proposal_id=proposal["proposal_id"],
        reviewer="human-reviewer",
        rationale="Approve policy update after conflict review.",
        approve=True,
        reviewed_artifact_ids=[],
    )
    assert reviewed["status"] == "approved"
    applied = apply_governance_proposal(
        ctx,
        proposal_id=proposal["proposal_id"],
        actor="operator-admin",
    )
    assert applied["status"] == "applied"
    resolved_policy = json.loads(ctx.view_path("policy_record").read_text(encoding="utf-8"))["records"]["policy-company-default"]
    assert resolved_policy["data"] != original_policy["data"]
    assert resolved_policy["version"] == original_policy["version"] + 1
    assert resolved_policy["provenance"]["proposal_id"] == proposal["proposal_id"]
    assert resolved_policy["provenance"]["approval_record_id"] == reviewed["approval_record_id"]
    assert resolved_policy["provenance"]["governed_write"] is True
    assert resolved_policy["last_actor"] == "operator-admin"
    event_rows = [json.loads(line) for line in ctx.event_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    policy_upsert_event = next(
        event
        for event in reversed(event_rows)
        if event.get("event_type") == "record_upserted"
        and event.get("record_type") == "policy_record"
        and event.get("record_id") == "policy-company-default"
    )
    assert policy_upsert_event["actor"] == "operator-admin"


def test_mergeable_planning_merges_disjoint_fields(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Merge Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)

    upsert_authoritative_record(
        ctx,
        record_type="objective",
        record_id="objective-merge",
        owner_role=ctx.owner_role,
        actor="planner-a",
        state="active",
        provenance={"reason": "initial plan"},
        data={
            "summary": "Keep the original objective framing.",
            "plan": {"brief": "left"},
        },
    )
    merged = upsert_authoritative_record(
        ctx,
        record_type="objective",
        record_id="objective-merge",
        owner_role=ctx.owner_role,
        actor="planner-b",
        state="active",
        provenance={"reason": "expand plan"},
        data={
            "owner": "planner-b",
            "plan": {"detail": "right"},
        },
    )

    current = json.loads(ctx.view_path("objective").read_text(encoding="utf-8"))["records"]["objective-merge"]
    assert current["data"] == {
        "summary": "Keep the original objective framing.",
        "owner": "planner-b",
        "plan": {"brief": "left", "detail": "right"},
    }
    assert merged["data"] == current["data"]
    conflicts = json.loads(ctx.conflicts_file.read_text(encoding="utf-8"))["conflicts"]
    assert conflicts[-1]["record_type"] == "objective"
    assert conflicts[-1]["status"] == "merged"
    assert conflicts[-1]["resolution_path"] == "field_merge"
    assert conflicts[-1]["merged_result"] == current["data"]
    pending = json.loads(ctx.pending_proposals_file.read_text(encoding="utf-8"))["proposals"]
    assert "proposal-objective-objective-merge" not in pending


def test_mergeable_planning_collision_queues_review_without_mutation(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Merge Collision Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)

    original = upsert_authoritative_record(
        ctx,
        record_type="objective",
        record_id="objective-collision",
        owner_role=ctx.owner_role,
        actor="planner-a",
        state="active",
        provenance={"reason": "initial plan"},
        data={
            "left": "keep",
            "shared": "old",
        },
    )
    attempted = upsert_authoritative_record(
        ctx,
        record_type="objective",
        record_id="objective-collision",
        owner_role=ctx.owner_role,
        actor="planner-b",
        state="active",
        provenance={"reason": "conflicting plan"},
        data={
            "right": "new",
            "shared": "new",
        },
    )

    current = json.loads(ctx.view_path("objective").read_text(encoding="utf-8"))["records"]["objective-collision"]
    assert attempted["data"] == original["data"]
    assert current["data"] == original["data"]
    conflicts = json.loads(ctx.conflicts_file.read_text(encoding="utf-8"))["conflicts"]
    assert conflicts[-1]["record_type"] == "objective"
    assert conflicts[-1]["status"] == "queued_review"
    assert conflicts[-1]["collision_fields"] == ["shared"]
    assert conflicts[-1]["merged_preview"] == {"left": "keep", "right": "new"}
    pending = json.loads(ctx.pending_proposals_file.read_text(encoding="utf-8"))["proposals"]
    assert pending["proposal-objective-objective-collision"]["status"] == "pending_review"
    resolve_pending_proposal(
        ctx,
        record_type="objective",
        record_id="objective-collision",
        reviewer="planning-reviewer",
        rationale="Approve merged planning candidate.",
        approve=True,
        reviewed_artifact_ids=[],
    )
    resolved = json.loads(ctx.view_path("objective").read_text(encoding="utf-8"))["records"]["objective-collision"]
    assert resolved["data"] == {"left": "keep", "right": "new", "shared": "new"}
    resolved_conflicts = json.loads(ctx.conflicts_file.read_text(encoding="utf-8"))["conflicts"]
    assert resolved_conflicts[-1]["status"] == "resolved"
    assert resolved_conflicts[-1]["reviewer_identity"] == "planning-reviewer"


def test_governed_budget_and_org_shape_writes_require_proposals(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Governed Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)

    budget_row = next(
        row for row in budget_report(ctx)
        if row["scope"] == "company" and row["resource_type"] == "tokens"
    )
    with pytest.raises(PermissionError, match="requires an approved governance proposal"):
        update_budget_definition(
            ctx,
            budget_id=budget_row["budget_id"],
            actor="alternate-budget-owner",
            changes={"limit": 125.0, "policy_tier": "gate", "state": "gated"},
        )

    budget_proposal = propose_governance_change(
        ctx,
        subject_type="budget_record",
        subject_id=budget_row["budget_id"],
        actor="alternate-budget-owner",
        rationale="Tighten token budget during review-heavy period.",
        data={"limit": 125.0, "policy_tier": "gate", "state": "gated"},
    )
    reviewed_budget = review_governance_proposal(
        ctx,
        proposal_id=budget_proposal["proposal_id"],
        reviewer="budget-reviewer",
        rationale="Approve temporary budget tightening.",
        approve=True,
        reviewed_artifact_ids=[],
    )
    apply_governance_proposal(
        ctx,
        proposal_id=budget_proposal["proposal_id"],
        actor="budget-operator",
    )
    updated_budget = next(
        row for row in budget_report(ctx)
        if row["budget_id"] == budget_row["budget_id"]
    )
    assert updated_budget["limit"] == 125.0
    assert updated_budget["policy_tier"] == "gate"
    assert updated_budget["state"] == "gated"
    assert updated_budget["version"] == 2
    assert updated_budget["provenance"]["proposal_id"] == budget_proposal["proposal_id"]
    assert updated_budget["provenance"]["approval_record_id"] == reviewed_budget["approval_record_id"]

    org_record = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    with pytest.raises(PermissionError, match="dedicated reorg lifecycle"):
        upsert_authoritative_record(
            ctx,
            record_type="org_shape_record",
            record_id="org-shape-current",
            owner_role=ctx.owner_role,
            actor="alternate-org-owner",
            state="active",
            provenance={"reason": "direct org edit"},
            data={
                "selected_family": org_record["data"]["selected_family"],
                "org_graph": {"departments": [{"department_id": "rogue"}]},
                "role_charters": [],
                "decision_rights": org_record["data"]["decision_rights"],
            },
        )

    with pytest.raises(ValueError, match="dedicated reorg lifecycle"):
        propose_governance_change(
            ctx,
            subject_type="org_shape_record",
            subject_id="org-shape-current",
            actor="alternate-org-owner",
            rationale="Adjust org graph after approved staffing change.",
            proposed_state="active",
            data={
                "selected_family": org_record["data"]["selected_family"],
                "org_graph": {
                    **org_record["data"]["org_graph"],
                    "departments": [
                        *org_record["data"]["org_graph"]["departments"],
                        {
                            "department_id": "governed-expansion",
                            "name": "Governed Expansion",
                            "owner": ctx.owner_role,
                            "agents": [ctx.owner_role],
                        },
                    ],
                },
                "role_charters": org_record["data"]["role_charters"],
                "decision_rights": org_record["data"]["decision_rights"],
            },
        )


def test_governance_review_and_apply_reject_stale_budget_proposals(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Stale Proposal Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    budget_row = next(
        row for row in budget_report(ctx)
        if row["scope"] == "company" and row["resource_type"] == "tokens"
    )

    stale_before_review = propose_governance_change(
        ctx,
        subject_type="budget_record",
        subject_id=budget_row["budget_id"],
        actor="budget-analyst",
        rationale="Lower the token ceiling.",
        data={"limit": 150.0, "policy_tier": "gate", "state": "gated"},
    )
    update_budget_definition(
        ctx,
        budget_id=budget_row["budget_id"],
        actor=budget_row["owner_role"],
        changes={"limit": 180.0},
    )
    with pytest.raises(ValueError, match="drifted"):
        review_governance_proposal(
            ctx,
            proposal_id=stale_before_review["proposal_id"],
            reviewer="budget-reviewer",
            rationale="Attempt to approve stale proposal.",
            approve=True,
            reviewed_artifact_ids=[],
        )
    stale_reviewed = next(
        row for row in list_governance_proposals(ctx)
        if row["proposal_id"] == stale_before_review["proposal_id"]
    )
    assert stale_reviewed["status"] == "stale"

    budget_row = next(
        row for row in budget_report(ctx)
        if row["scope"] == "company" and row["resource_type"] == "tokens"
    )
    stale_before_apply = propose_governance_change(
        ctx,
        subject_type="budget_record",
        subject_id=budget_row["budget_id"],
        actor="budget-analyst",
        rationale="Tighten budget after approval.",
        data={"limit": 140.0, "policy_tier": "gate", "state": "gated"},
    )
    review_governance_proposal(
        ctx,
        proposal_id=stale_before_apply["proposal_id"],
        reviewer="budget-reviewer",
        rationale="Approve current proposal.",
        approve=True,
        reviewed_artifact_ids=[],
    )
    update_budget_definition(
        ctx,
        budget_id=budget_row["budget_id"],
        actor=budget_row["owner_role"],
        changes={"limit": 175.0},
    )
    with pytest.raises(ValueError, match="drifted"):
        apply_governance_proposal(
            ctx,
            proposal_id=stale_before_apply["proposal_id"],
            actor="budget-operator",
        )
    stale_applied = next(
        row for row in list_governance_proposals(ctx)
        if row["proposal_id"] == stale_before_apply["proposal_id"]
    )
    assert stale_applied["status"] == "stale"


def test_first_owner_updates_seeded_policy_but_not_org_shape_directly(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Seeded Owner Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)

    upsert_authoritative_record(
        ctx,
        record_type="policy_record",
        record_id="policy-company-default",
        owner_role=ctx.owner_role,
        actor=ctx.owner_role,
        state="active",
        provenance={"reason": "owner policy refinement"},
        data={
            "policy_constraints": {"memory_policy": "Owner-updated semantic approval rules."},
            "evidence_contract": {"required_artifacts": ["audit-log"]},
            "operating_loops": ["backlog", "review"],
        },
    )
    policy_record = json.loads(ctx.view_path("policy_record").read_text(encoding="utf-8"))["records"]["policy-company-default"]
    assert policy_record["last_actor"] == ctx.owner_role
    assert policy_record["version"] == 2
    assert policy_record["data"]["policy_constraints"]["memory_policy"] == "Owner-updated semantic approval rules."

    with pytest.raises(PermissionError, match="dedicated reorg lifecycle"):
        upsert_authoritative_record(
            ctx,
            record_type="org_shape_record",
            record_id="org-shape-current",
            owner_role=ctx.owner_role,
            actor=ctx.owner_role,
            state="active",
            provenance={"reason": "owner org adjustment"},
            data={
                "selected_family": policy_record["selected_family"],
                "org_graph": {
                    "company_node": {"id": ctx.company_id, "type": "company"},
                    "departments": [
                        {
                            "department_id": "owner-updated-department",
                            "name": "Owner Updated Department",
                            "owner": ctx.owner_role,
                            "agents": [ctx.owner_role],
                        }
                    ],
                    "reporting_lines": [],
                },
                "role_charters": [],
                "decision_rights": {"org_owner": ctx.owner_role},
            },
        )
    org_record = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    assert org_record["version"] == 1
    assert all(
        department["department_id"] != "owner-updated-department"
        for department in org_record["data"]["org_graph"]["departments"]
    )
    active_org_version = json.loads((instance_root / "active-org-version.json").read_text(encoding="utf-8"))
    assert active_org_version["org_version_id"] == "v1"
    assert [row["org_version_id"] for row in list_org_history(ctx)] == ["v1"]
    conflicts = json.loads(ctx.conflicts_file.read_text(encoding="utf-8"))["conflicts"]
    assert conflicts == []


def test_regulated_family_conflicts_escalate_mergeable_records(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Risk Conflict Forge",
        business_type="regulated",
        delivery_model="regulated_analysis",
        regulation_level="high",
        primary_artifacts=["risk_report", "execution_plan", "model"],
    )
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)

    original = upsert_authoritative_record(
        ctx,
        record_type="objective",
        record_id="objective-regulated",
        owner_role=ctx.owner_role,
        actor="planner-a",
        state="active",
        provenance={"reason": "initial regulated plan"},
        data={
            "summary": "Preserve the approved execution objective.",
        },
    )
    attempted = upsert_authoritative_record(
        ctx,
        record_type="objective",
        record_id="objective-regulated",
        owner_role=ctx.owner_role,
        actor="planner-b",
        state="active",
        provenance={"reason": "regulated conflict"},
        data={
            "owner": "planner-b",
        },
    )

    current = json.loads(ctx.view_path("objective").read_text(encoding="utf-8"))["records"]["objective-regulated"]
    assert attempted["data"] == original["data"]
    assert current["data"] == original["data"]
    assert current["update_policy"] == "regulated_high_risk"
    assert current["policy_source"] == "family_override"
    assert current["selected_family"] == "regulated_analysis_risk"
    conflicts = json.loads(ctx.conflicts_file.read_text(encoding="utf-8"))["conflicts"]
    assert conflicts[-1]["record_type"] == "objective"
    assert conflicts[-1]["status"] == "escalated"
    assert conflicts[-1]["resolution_path"] == "escalated_review"
    assert conflicts[-1]["update_policy"] == "regulated_high_risk"
    assert conflicts[-1]["base_update_policy"] == "mergeable_planning"
    assert conflicts[-1]["policy_source"] == "family_override"
    assert conflicts[-1]["selected_family"] == "regulated_analysis_risk"
    governance_incident = inspect_incident(ctx, incident_id="incident-governance-objective-objective-regulated")
    assert governance_incident["data"]["severity"] == "P1"
    assert governance_incident["data"]["category"] == "governance"
    assert governance_incident["data"]["status"] == "open"
    pending = json.loads(ctx.pending_proposals_file.read_text(encoding="utf-8"))["proposals"]
    proposal = pending["proposal-objective-objective-regulated"]
    assert proposal["status"] == "pending_review"
    assert proposal["update_policy"] == "regulated_high_risk"
    assert proposal["base_update_policy"] == "mergeable_planning"
    assert proposal["policy_source"] == "family_override"
    assert proposal["selected_family"] == "regulated_analysis_risk"
    resolve_pending_proposal(
        ctx,
        record_type="objective",
        record_id="objective-regulated",
        reviewer="risk-reviewer",
        rationale="Approve the regulated objective change after explicit risk review.",
        approve=True,
        reviewed_artifact_ids=[],
    )
    resolved = json.loads(ctx.view_path("objective").read_text(encoding="utf-8"))["records"]["objective-regulated"]
    assert resolved["data"] == {"owner": "planner-b"}
    assert resolved["update_policy"] == "regulated_high_risk"
    assert resolved["base_update_policy"] == "mergeable_planning"
    assert resolved["policy_source"] == "family_override"
    assert resolved["selected_family"] == "regulated_analysis_risk"
    resolved_conflicts = json.loads(ctx.conflicts_file.read_text(encoding="utf-8"))["conflicts"]
    assert resolved_conflicts[-1]["status"] == "resolved"
    assert resolved_conflicts[-1]["reviewer_identity"] == "risk-reviewer"
    resolved_incident = inspect_incident(ctx, incident_id="incident-governance-objective-objective-regulated")
    assert resolved_incident["data"]["status"] == "resolved"
    assert resolved_incident["data"]["resolution_actions"]


def test_review_run_outcome_requires_contract_artifacts_and_reviews(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nreview gate turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 70, "output_tokens": 35},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Evidence Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Trigger evidence gating",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Trigger evidence gating",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )
    ctx = load_or_init_kernel(layout, instance_company)
    run_view = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"]
    assert run_view[f"run-{dispatch_result.run_id}"]["data"]["completion_state"] == "awaiting_evidence"
    initial_attached_artifact_ids = run_view[f"run-{dispatch_result.run_id}"]["data"]["attached_artifact_ids"]
    assert len(initial_attached_artifact_ids) == 3 + len(skill_cfg["handoff_chain"])
    assert run_view[f"run-{dispatch_result.run_id}"]["data"]["policy_check_results"]["required_artifact_ids"] == []
    assert run_view[f"run-{dispatch_result.run_id}"]["data"]["policy_check_results"]["missing_artifacts"] == skill_cfg["stage_required_artifacts"]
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

    review_run_outcome(
        ctx,
        run_id=dispatch_result.run_id,
        reviewer="design-reviewer",
        rationale="Design review complete.",
        review_kind="design_review",
        reviewed_artifact_ids=evidence_ids,
        approve=True,
    )
    approvals = json.loads(ctx.view_path("approval_record").read_text(encoding="utf-8"))["records"]
    design_review = approvals[f"approval-run_outcome-{dispatch_result.run_id}-design_review"]
    assert design_review["data"]["required_artifact_ids"] == evidence_ids
    assert design_review["data"]["reviewed_artifact_ids"] == evidence_ids
    still_pending = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert still_pending["data"]["completion_state"] == "review_required"
    assert still_pending["data"]["attached_artifact_ids"] == initial_attached_artifact_ids + evidence_ids
    assert still_pending["data"]["policy_check_results"]["schema_valid"] is True
    assert still_pending["data"]["policy_check_results"]["reviews_complete"] is False

    with pytest.raises(ValueError, match="exact required artifact IDs"):
        review_run_outcome(
            ctx,
            run_id=dispatch_result.run_id,
            reviewer="qa-reviewer",
            rationale="QA review missing evidence.",
            review_kind="qa_review",
            reviewed_artifact_ids=[],
            approve=True,
        )

    review_run_outcome(
        ctx,
        run_id=dispatch_result.run_id,
        reviewer="qa-reviewer",
        rationale="QA review complete.",
        review_kind="qa_review",
        reviewed_artifact_ids=evidence_ids,
        approve=True,
    )
    approvals = json.loads(ctx.view_path("approval_record").read_text(encoding="utf-8"))["records"]
    qa_review = approvals[f"approval-run_outcome-{dispatch_result.run_id}-qa_review"]
    assert qa_review["data"]["required_artifact_ids"] == evidence_ids
    assert qa_review["data"]["reviewed_artifact_ids"] == evidence_ids
    completed = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert completed["data"]["completion_state"] == "completed"
    assert completed["data"]["review_status"] == "approved"
    assert completed["data"]["attached_artifact_ids"] == initial_attached_artifact_ids + evidence_ids
    assert completed["data"]["policy_check_results"]["schema_valid"] is True
    assert completed["data"]["policy_check_results"]["reviews_complete"] is True


def test_review_run_outcome_uses_latest_artifacts_on_retry(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nretry review turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 70, "output_tokens": 35},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Evidence Retry Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Trigger retry evidence gating",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Trigger retry evidence gating",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )
    ctx = load_or_init_kernel(layout, instance_company)

    initial_evidence_ids: list[str] = []
    replacement_evidence_ids: list[str] = []
    for evidence_key in ("loop_spec", "qa_report", "telemetry_plan"):
        first_path = tmp_path / f"initial-{evidence_key}.md"
        first_path.write_text(f"initial {evidence_key}\n", encoding="utf-8")
        first_artifact = register_artifact(
            ctx,
            artifact_type="document",
            storage_path=first_path,
            lineage={"run_id": dispatch_result.run_id, "kind": "review-evidence", "evidence_key": evidence_key},
            actor=ctx.owner_role,
        )
        initial_evidence_ids.append(first_artifact["artifact_id"])

    rejected = review_run_outcome(
        ctx,
        run_id=dispatch_result.run_id,
        reviewer="design-reviewer",
        rationale="Initial evidence requires revision.",
        review_kind="design_review",
        reviewed_artifact_ids=initial_evidence_ids,
        approve=False,
    )
    approvals = json.loads(ctx.view_path("approval_record").read_text(encoding="utf-8"))["records"]
    rejected_review = approvals[f"approval-run_outcome-{dispatch_result.run_id}-design_review"]
    assert rejected_review["data"]["status"] == "rejected"

    for evidence_key in ("loop_spec", "qa_report", "telemetry_plan"):
        replacement_path = tmp_path / f"replacement-{evidence_key}.md"
        replacement_path.write_text(f"replacement {evidence_key}\n", encoding="utf-8")
        replacement_artifact = register_artifact(
            ctx,
            artifact_type="document",
            storage_path=replacement_path,
            lineage={"run_id": dispatch_result.run_id, "kind": "review-evidence", "evidence_key": evidence_key},
            actor=ctx.owner_role,
        )
        replacement_evidence_ids.append(replacement_artifact["artifact_id"])

    approved = review_run_outcome(
        ctx,
        run_id=dispatch_result.run_id,
        reviewer="design-reviewer",
        rationale="Replacement evidence approved.",
        review_kind="design_review",
        reviewed_artifact_ids=replacement_evidence_ids,
        approve=True,
    )
    approvals = json.loads(ctx.view_path("approval_record").read_text(encoding="utf-8"))["records"]
    approved_review = approvals[f"approval-run_outcome-{dispatch_result.run_id}-design_review"]
    assert approved_review["data"]["status"] == "approved"
    assert approved_review["data"]["required_artifact_ids"] == replacement_evidence_ids
    assert approved_review["data"]["reviewed_artifact_ids"] == replacement_evidence_ids


def test_review_checkpoints_are_append_only_across_repeated_attempts(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nappend-only review turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 70, "output_tokens": 35},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Append Only Review Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Preserve repeated review checkpoints",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Preserve repeated review checkpoints",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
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

    review_run_outcome(
        ctx,
        run_id=dispatch_result.run_id,
        reviewer="design-reviewer",
        rationale="Reject the first review attempt.",
        review_kind="design_review",
        reviewed_artifact_ids=evidence_ids,
        approve=False,
    )
    review_run_outcome(
        ctx,
        run_id=dispatch_result.run_id,
        reviewer="design-reviewer",
        rationale="Approve the second review attempt.",
        review_kind="design_review",
        reviewed_artifact_ids=evidence_ids,
        approve=True,
    )

    review_checkpoints = [
        row for row in list_checkpoints(ctx, run_id=dispatch_result.run_id)
        if row["data"]["checkpoint_kind"] == "review-design_review"
    ]
    assert len(review_checkpoints) == 2
    assert review_checkpoints[0]["data"]["checkpoint_attempt"] == 1
    assert review_checkpoints[1]["data"]["checkpoint_attempt"] == 2
    assert review_checkpoints[0]["data"]["checkpoint_id"] != review_checkpoints[1]["data"]["checkpoint_id"]


def test_review_run_outcome_rejects_foreign_run_artifacts(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nforeign artifact turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 30},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Foreign Artifact Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Reject foreign review evidence",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Reject foreign review evidence",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )
    ctx = load_or_init_kernel(layout, instance_company)
    foreign_evidence_path = tmp_path / "foreign-review.md"
    foreign_evidence_path.write_text("foreign\n", encoding="utf-8")
    foreign_artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=foreign_evidence_path,
        lineage={"run_id": "different-run", "kind": "review-evidence", "evidence_key": "loop_spec"},
        actor=ctx.owner_role,
    )

    with pytest.raises(ValueError, match="does not belong to run"):
        review_run_outcome(
            ctx,
            run_id=dispatch_result.run_id,
            reviewer="design-reviewer",
            rationale="This should fail.",
            review_kind="design_review",
            reviewed_artifact_ids=[foreign_artifact["artifact_id"]],
            approve=True,
        )

    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] == "awaiting_evidence"


def test_run_outcome_blocks_unsupported_claims(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Unsupported Claim Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    evidence_path = tmp_path / "unsupported-claim-evidence.md"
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

    assert blocked["state"] == "blocked"
    assert blocked["data"]["completion_state"] == "blocked"
    assert blocked["data"]["review_status"] == "blocked"
    assert blocked["data"]["policy_check_results"]["grounding_ok"] is False
    assert blocked["data"]["policy_check_results"]["unsupported_claims"] == ["unsupported-budget-claim"]
    assert "unsupported_claims" in blocked["data"]["policy_check_results"]["validation_errors"]
    incidents = list_incidents(ctx, run_id="manual-claim-run")
    assert len(incidents) == 1
    incident = incidents[0]["data"]
    assert incident["severity"] == "P1"
    assert incident["category"] == "safety"
    assert incident["root_cause"] == "unsupported_claims"


def test_run_outcome_blocks_missing_provenance_on_completion_write(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Missing Provenance Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)

    blocked = upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id="run-missing-provenance",
        owner_role=ctx.owner_role,
        actor=ctx.owner_role,
        state="review_required",
        provenance={"run_id": "run-missing-provenance"},
        data={
            "run_id": "run-missing-provenance",
            "completion_state": "review_required",
            "required_evidence": [],
            "attached_artifact_ids": [],
            "review_status": "pending_review",
            "policy_check_results": {
                "schema_valid": True,
                "evidence_complete": True,
                "reviews_complete": False,
                "budget_ok": True,
                "budget_states": {},
            },
        },
    )

    assert blocked["state"] == "blocked"
    assert blocked["data"]["completion_state"] == "blocked"
    assert blocked["data"]["policy_check_results"]["provenance_valid"] is False
    assert set(blocked["data"]["policy_check_results"]["provenance_issues"]) >= {
        "missing_skill_id",
        "missing_workflow_type",
        "missing_semantic_retrieval_id",
        "missing_artifact_ids",
    }


def test_run_outcome_blocks_invalid_running_to_completed_transition(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Transition Guard Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    evidence_path = tmp_path / "transition-evidence.md"
    evidence_path.write_text("transition evidence\n", encoding="utf-8")
    artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=evidence_path,
        lineage={"run_id": "run-invalid-transition", "kind": "review-evidence", "evidence_key": "loop_spec"},
        actor=ctx.owner_role,
    )

    blocked = upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id="run-invalid-transition",
        owner_role=ctx.owner_role,
        actor=ctx.owner_role,
        state="completed",
        provenance={
            "run_id": "run-invalid-transition",
            "skill_id": "policy-sync",
            "workflow_type": "review",
            "semantic_retrieval_id": "retrieval-invalid-transition",
            "artifact_ids": [artifact["artifact_id"]],
        },
        data={
            "run_id": "run-invalid-transition",
            "completion_state": "completed",
            "required_evidence": [],
            "attached_artifact_ids": [artifact["artifact_id"]],
            "review_status": "approved",
            "policy_check_results": {
                "schema_valid": True,
                "evidence_complete": True,
                "reviews_complete": True,
                "budget_ok": True,
                "budget_states": {},
            },
        },
    )

    assert blocked["state"] == "blocked"
    assert blocked["data"]["completion_state"] == "blocked"
    assert blocked["data"]["policy_check_results"]["transition_source_state"] == "running"
    assert blocked["data"]["policy_check_results"]["transition_target_state"] == "completed"
    assert blocked["data"]["policy_check_results"]["transition_valid"] is False
    assert "invalid_transition" in blocked["data"]["policy_check_results"]["validation_errors"]


def test_direct_run_outcome_upsert_cannot_skip_required_reviews(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nmanual review bypass turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 75, "output_tokens": 35},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Review Bypass Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Keep run in review_required before manual bypass attempt",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Keep run in review_required before manual bypass attempt",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )
    ctx = load_or_init_kernel(layout, instance_company)
    evidence_ids = []
    for evidence_key in ("loop_spec", "qa_report", "telemetry_plan"):
        evidence_path = tmp_path / f"manual-bypass-{evidence_key}.md"
        evidence_path.write_text(f"{evidence_key}\n", encoding="utf-8")
        artifact = register_artifact(
            ctx,
            artifact_type="document",
            storage_path=evidence_path,
            lineage={"run_id": dispatch_result.run_id, "kind": "review-evidence", "evidence_key": evidence_key},
            actor=ctx.owner_role,
        )
        evidence_ids.append(artifact["artifact_id"])
    review_run_outcome(
        ctx,
        run_id=dispatch_result.run_id,
        reviewer="design-reviewer",
        rationale="Only the first required review is approved.",
        review_kind="design_review",
        reviewed_artifact_ids=evidence_ids,
        approve=True,
    )
    pending_run = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert pending_run["data"]["completion_state"] == "review_required"
    assert pending_run["data"]["policy_check_results"]["reviews_complete"] is False

    bypass_attempt = upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id=f"run-{dispatch_result.run_id}",
        owner_role=ctx.owner_role,
        actor=ctx.owner_role,
        state="completed",
        provenance={
            **pending_run["provenance"],
            "artifact_ids": list(pending_run["data"]["attached_artifact_ids"]),
        },
        data={
            **pending_run["data"],
            "completion_state": "completed",
            "review_status": "approved",
            "policy_check_results": {
                "schema_valid": True,
                "evidence_complete": True,
                "reviews_complete": True,
                "budget_ok": True,
                "budget_states": {},
            },
        },
    )

    assert bypass_attempt["data"]["completion_state"] == "review_required"
    assert bypass_attempt["data"]["review_status"] == "pending_review"
    assert bypass_attempt["data"]["policy_check_results"]["reviews_complete"] is False
    assert bypass_attempt["data"]["policy_check_results"]["missing_reviews"] == ["qa_review"]


def test_run_outcome_rejects_fabricated_artifact_grounding(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Fake Artifact Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    fake_artifact_id = "artifact-document-fake123"

    blocked = upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id="run-fake-artifact",
        owner_role=ctx.owner_role,
        actor=ctx.owner_role,
        state="review_required",
        provenance={
            "run_id": "run-fake-artifact",
            "skill_id": "policy-sync",
            "workflow_type": "review",
            "semantic_retrieval_id": "retrieval-fake-artifact",
            "artifact_ids": [fake_artifact_id],
        },
        data={
            "run_id": "run-fake-artifact",
            "completion_state": "review_required",
            "required_evidence": [],
            "attached_artifact_ids": [fake_artifact_id],
            "review_status": "pending_review",
            "claims": [
                {
                    "claim_id": "fake-grounding",
                    "claim": "This claim cites an artifact that was never registered.",
                    "supported_by_artifact_ids": [fake_artifact_id],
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

    assert blocked["state"] == "blocked"
    assert blocked["data"]["attached_artifact_ids"] == []
    assert blocked["data"]["policy_check_results"]["artifact_registry_valid"] is False
    assert blocked["data"]["policy_check_results"]["artifact_validation_errors"] == [f"unknown_artifact_id:{fake_artifact_id}"]
    assert blocked["data"]["policy_check_results"]["unsupported_claims"] == ["fake-grounding"]


def test_artifact_registry_keeps_distinct_versions_for_identical_content(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Artifact Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("same bytes\n", encoding="utf-8")
    second.write_text("same bytes\n", encoding="utf-8")

    artifact_a = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=first,
        lineage={"run_id": "run-a", "kind": "report"},
        actor=ctx.owner_role,
    )
    artifact_b = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=second,
        lineage={"run_id": "run-b", "kind": "report"},
        actor=ctx.owner_role,
    )

    assert artifact_a["artifact_id"] != artifact_b["artifact_id"]
    assert artifact_a["content_fingerprint"] == artifact_b["content_fingerprint"]
    assert artifact_a["storage_path"] != artifact_b["storage_path"]


def test_artifact_lifecycle_feedback_is_schema_valid_and_cli_inspectable(tmp_path, monkeypatch, capsys) -> None:
    root = repo_root()
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: root)
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Artifact Lifecycle Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    base_path = tmp_path / "artifact-base.md"
    correction_path = tmp_path / "artifact-correction.md"
    base_path.write_text("base artifact\n", encoding="utf-8")
    correction_path.write_text("corrected artifact\n", encoding="utf-8")

    base_artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=base_path,
        lineage={"run_id": "artifact-feedback-run", "kind": "report"},
        actor=ctx.owner_role,
    )
    correction_artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=correction_path,
        lineage={"run_id": "artifact-feedback-run", "kind": "corrected-report", "parents": [base_artifact["artifact_id"]]},
        actor=ctx.owner_role,
    )
    validate_payload(root, "artifact", base_artifact)
    validate_payload(root, "artifact", correction_artifact)

    feedback = record_artifact_feedback(
        ctx,
        artifact_id=base_artifact["artifact_id"],
        actor="design-reviewer",
        summary="Needs corrected copy linked to the exact reviewed version.",
        correction_artifact_id=correction_artifact["artifact_id"],
        related_artifact_ids=[correction_artifact["artifact_id"]],
    )
    lifecycle = inspect_artifact_lifecycle(ctx, artifact_id=base_artifact["artifact_id"])
    validate_payload(root, "artifact", lifecycle)
    assert lifecycle["lineage"][0]["run_id"] == "artifact-feedback-run"
    assert lifecycle["feedback_records"][0]["artifact_id"] == base_artifact["artifact_id"]
    assert lifecycle["feedback_records"][0]["artifact_version"] == base_artifact["content_fingerprint"]
    assert lifecycle["correction_queue"][0]["correction_artifact_id"] == correction_artifact["artifact_id"]
    assert correction_artifact["artifact_id"] in lifecycle["descendant_artifact_ids"]
    assert feedback["feedback_record"]["feedback_id"] == lifecycle["feedback_records"][0]["feedback_id"]

    rc = cli_mod.main(["artifacts", "--company-root", str(instance_root), "--artifact-id", base_artifact["artifact_id"]])
    artifact_out = capsys.readouterr().out
    assert rc == 0
    assert "\"feedback_records\"" in artifact_out
    assert correction_artifact["artifact_id"] in artifact_out


def test_artifact_feedback_rejects_unregistered_or_foreign_references(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Artifact Reference Guard Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    base_path = tmp_path / "guard-base.md"
    foreign_path = tmp_path / "guard-foreign.md"
    base_path.write_text("base artifact\n", encoding="utf-8")
    foreign_path.write_text("foreign artifact\n", encoding="utf-8")

    base_artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=base_path,
        lineage={"run_id": "feedback-run-a", "kind": "report"},
        actor=ctx.owner_role,
    )
    foreign_artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=foreign_path,
        lineage={"run_id": "feedback-run-b", "kind": "report"},
        actor=ctx.owner_role,
    )

    with pytest.raises(ValueError, match="Unknown artifact_id"):
        record_artifact_feedback(
            ctx,
            artifact_id=base_artifact["artifact_id"],
            actor="design-reviewer",
            summary="Unknown correction artifact should fail.",
            correction_artifact_id="artifact-document-missing",
        )

    with pytest.raises(ValueError, match="does not belong to run"):
        record_artifact_feedback(
            ctx,
            artifact_id=base_artifact["artifact_id"],
            actor="design-reviewer",
            summary="Foreign-run correction artifact should fail.",
            correction_artifact_id=foreign_artifact["artifact_id"],
        )

    lifecycle = inspect_artifact_lifecycle(ctx, artifact_id=base_artifact["artifact_id"])
    assert lifecycle["feedback_records"] == []
    assert lifecycle["correction_queue"] == []


def test_memory_retrieval_provenance_and_archive_promotion_are_recorded(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\narchive turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 55, "output_tokens": 20},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Archive Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)

    for index in range(2):
        dispatch_result = dispatch(
            company_cfg=instance_company,
            skills_cfg=instance_skills,
            department=skill_cfg["department"],
            skill_id=skill_cfg["id"],
            objective=f"Archive run {index}",
            root=root,
            runtime_layout=layout,
        )
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective=f"Archive run {index}",
            run_id=dispatch_result.run_id,
            client=FakeClient(),
            runtime_layout=layout,
        )

    ctx = load_or_init_kernel(layout, instance_company)
    retrieval_payload = json.loads(ctx.retrieval_log.read_text(encoding="utf-8").splitlines()[-1])
    assert retrieval_payload["company_id"] == ctx.company_id
    assert retrieval_payload["org_version_id"] == ctx.org_version_id
    assert retrieval_payload["skill_id"] == skill_cfg["id"]
    assert retrieval_payload["workflow_type"] == skill_cfg["phase"]
    assert retrieval_payload["memory_ids"]
    assert list((ctx.memory_root / "archive").glob("*.json"))


def test_generated_execution_persists_loop_stage_cycle_metadata(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nloop bound turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 70, "output_tokens": 30},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Loop Bound Forge",
    )
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Persist family loop runtime metadata",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Persist family loop runtime metadata",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    log_payload = json.loads((instance_root / "logs" / "session-logs" / f"{dispatch_result.run_id}.json").read_text(encoding="utf-8"))
    assert log_payload["selected_family"] == skill_cfg["selected_family"]
    assert log_payload["loop_id"] == skill_cfg["loop_id"]
    assert log_payload["stage_id"] == skill_cfg["stage_id"]
    assert log_payload["cycle_id"] == dispatch_result.cycle_id
    assert log_payload["stage_required_artifacts"] == skill_cfg["stage_required_artifacts"]
    assert log_payload["execution"]["stage_required_reviews"] == skill_cfg["stage_required_reviews"]
    assert log_payload["tool_context"]["selected_tools"]
    assert log_payload["tool_context"]["missing_tools"] == []
    assert set(log_payload["tool_context"]["ready_tools"]) == set(log_payload["tool_context"]["selected_tools"])

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["selected_family"] == skill_cfg["selected_family"]
    assert run_record["data"]["loop_id"] == skill_cfg["loop_id"]
    assert run_record["data"]["stage_id"] == skill_cfg["stage_id"]
    assert run_record["data"]["cycle_id"] == dispatch_result.cycle_id
    assert run_record["data"]["stage_required_artifacts"] == skill_cfg["stage_required_artifacts"]
    assert run_record["data"]["stage_required_reviews"] == skill_cfg["stage_required_reviews"]
    assert run_record["data"]["required_evidence"] == skill_cfg["stage_required_artifacts"]
    assert run_record["data"]["tool_context"]["selected_tool_ids"]
    assert run_record["data"]["tool_context"]["missing_tool_ids"] == []
    assert run_record["provenance"]["loop_id"] == skill_cfg["loop_id"]
    assert run_record["provenance"]["stage_id"] == skill_cfg["stage_id"]
    assert run_record["provenance"]["cycle_id"] == dispatch_result.cycle_id
    assert run_record["provenance"]["selected_tool_ids"] == run_record["data"]["tool_context"]["selected_tool_ids"]

    approvals = json.loads(ctx.view_path("approval_record").read_text(encoding="utf-8"))["records"]
    review_kinds = {
        record["data"]["review_kind"]
        for record in approvals.values()
        if record["data"]["subject_type"] == "run_outcome" and record["data"]["subject_id"] == dispatch_result.run_id
    }
    assert review_kinds == set(skill_cfg["stage_required_reviews"])


def test_repo_global_execution_preserves_dispatch_stage_fallbacks(tmp_path) -> None:
    import shutil

    from opentower_cli.runtime_layout import repo_runtime_layout

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-repo-global-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nrepo global stage fallback turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 50, "output_tokens": 20},
                raw={},
            )

    source_root = repo_root()
    root = tmp_path / "repo-global-stage"
    shutil.copytree(source_root / ".claude", root / ".claude")
    shutil.copytree(source_root / "org", root / "org")

    company = load_company_config(root)
    skills = load_skills_catalog(root)
    skill_cfg = next(
        row for row in skills["skills"]
        if row["department"] == "game" and row["id"] == "game-concept-lab"
    )

    dispatch_result = dispatch(
        company_cfg=company,
        skills_cfg=skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Persist repo-global fallback stage metadata",
        root=root,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Persist repo-global fallback stage metadata",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
    )

    ctx = load_or_init_kernel(repo_runtime_layout(root), company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["selected_family"] == dispatch_result.selected_family
    assert run_record["data"]["loop_id"] == dispatch_result.loop_id
    assert run_record["data"]["stage_id"] == dispatch_result.stage_id
    assert run_record["data"]["selected_family"] != "None"
    assert run_record["data"]["loop_id"] != "None"
    assert run_record["data"]["stage_id"] != "None"
    assert run_record["provenance"]["loop_id"] == dispatch_result.loop_id
    assert run_record["provenance"]["stage_id"] == dispatch_result.stage_id

    def primary_lineage(row: dict[str, Any]) -> dict[str, Any]:
        lineage = row.get("lineage", [])
        if isinstance(lineage, list) and lineage:
            return lineage[-1] if isinstance(lineage[-1], dict) else {}
        if isinstance(lineage, dict):
            return lineage
        return {}

    run_artifacts = [
        row for row in list_registered_artifacts(ctx)
        if str(primary_lineage(row).get("run_id", "")).strip() == dispatch_result.run_id
    ]
    assert run_artifacts
    assert all(str(primary_lineage(row).get("loop_id", "")).strip() != "None" for row in run_artifacts)
    assert all(str(primary_lineage(row).get("stage_id", "")).strip() != "None" for row in run_artifacts)

    performance_report(ctx)
    ledger = json.loads((ctx.views_dir / "performance-ledger.json").read_text(encoding="utf-8"))
    entry = next(row for row in ledger["entries"] if row["run_id"] == dispatch_result.run_id)
    assert entry["selected_family"] == dispatch_result.selected_family
    assert entry["loop_id"] == dispatch_result.loop_id
    assert entry["stage_id"] == dispatch_result.stage_id
    assert entry["selected_family"] != "None"
    assert entry["loop_id"] != "None"
    assert entry["stage_id"] != "None"


def test_promote_stale_memory_uses_created_timestamp_not_filename(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Memory Clock Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)

    write_memory_entry(
        ctx,
        layer="working",
        memory_type="working",
        owner_scope=ctx.owner_role,
        source_record_ids=["record-a"],
        content={"slot": "a"},
        retrieval_metadata={"reason": "test"},
        state="working",
    )
    write_memory_entry(
        ctx,
        layer="working",
        memory_type="working",
        owner_scope=ctx.owner_role,
        source_record_ids=["record-b"],
        content={"slot": "b"},
        retrieval_metadata={"reason": "test"},
        state="working",
    )

    working_paths = sorted((ctx.memory_root / "working").glob("*.json"))
    assert len(working_paths) == 2
    newer_path = working_paths[0]
    older_path = working_paths[-1]

    newer_payload = json.loads(newer_path.read_text(encoding="utf-8"))
    newer_payload["created_at_utc"] = "2026-02-01T00:00:00+00:00"
    write_json(newer_path, newer_payload)

    older_payload = json.loads(older_path.read_text(encoding="utf-8"))
    older_payload["created_at_utc"] = "2026-01-01T00:00:00+00:00"
    write_json(older_path, older_payload)

    promote_stale_memory(ctx, source_layer="working", target_layer="archive", keep=1)

    remaining = list_memory_entries(ctx, layer="working")
    archived = list_memory_entries(ctx, layer="archive")
    assert [entry["memory_id"] for entry in remaining] == [newer_payload["memory_id"]]
    assert [entry["memory_id"] for entry in archived] == [older_payload["memory_id"]]


def test_record_execution_ignores_semantic_draft_memory(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\ndraft filter turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 65, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Semantic Guard Forge")
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    draft_memory = write_memory_entry(
        ctx,
        layer="semantic",
        memory_type="semantic_draft",
        owner_scope=ctx.owner_role,
        source_record_ids=["draft-policy"],
        content={"unsafe": True},
        retrieval_metadata={"seeded_from": "test"},
        state="semantic_draft",
    )

    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Ignore draft semantic memory",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Ignore draft semantic memory",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    retrieval_payload = json.loads(ctx.retrieval_log.read_text(encoding="utf-8").splitlines()[-1])
    assert draft_memory["memory_id"] not in retrieval_payload["memory_ids"]


def test_semantic_retrieval_only_uses_current_approved_subject_versions(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(root=root, tmp_path=tmp_path, company_name="Semantic Currentness Forge")
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)

    seeded_policy = next(
        entry for entry in list_memory_entries(ctx, layer="semantic")
        if entry["source_record_ids"] == ["policy-company-default"]
    )
    write_memory_entry(
        ctx,
        layer="semantic",
        memory_type="semantic_approved",
        owner_scope=ctx.owner_role,
        source_record_ids=["policy-v1"],
        content={"version": "v1"},
        retrieval_metadata={"semantic_subject": "policy-company-default"},
        state="semantic_approved",
    )
    policy_v2 = write_memory_entry(
        ctx,
        layer="semantic",
        memory_type="semantic_approved",
        owner_scope=ctx.owner_role,
        source_record_ids=["policy-v2"],
        content={"version": "v2"},
        retrieval_metadata={"semantic_subject": "policy-company-default"},
        state="semantic_approved",
    )
    playbook = write_memory_entry(
        ctx,
        layer="semantic",
        memory_type="semantic_approved",
        owner_scope=ctx.owner_role,
        source_record_ids=["playbook-v1"],
        content={"version": "v1"},
        retrieval_metadata={"semantic_subject": "qa-playbook"},
        state="semantic_approved",
    )

    semantic_entries = {
        entry["memory_id"]: entry
        for entry in list_memory_entries(ctx, layer="semantic")
    }
    assert semantic_entries[seeded_policy["memory_id"]]["state"] == "semantic_superseded"
    assert semantic_entries[policy_v2["memory_id"]]["state"] == "semantic_approved"
    assert semantic_entries[playbook["memory_id"]]["state"] == "semantic_approved"

    retrieval = retrieve_memory_entries(
        ctx,
        layer="semantic",
        reason="authoritative-write",
        workflow_type="review",
        skill_id="policy-sync",
        limit=10,
    )
    retrieved_sources = [entry["source_record_ids"] for entry in retrieval["entries"]]
    assert ["policy-company-default"] not in retrieved_sources
    assert ["policy-v1"] not in retrieved_sources
    assert ["policy-v2"] in retrieved_sources
    assert ["playbook-v1"] in retrieved_sources


def test_execute_workflow_writes_transcript_and_output(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, str]] = []

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls.append((system, user_text, model or ""))
            return AnthropicMessageResponse(
                id=f"msg-{len(self.calls)}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nagent turn {len(self.calls)}",
                stop_reason="end_turn",
                usage={"input_tokens": 100, "output_tokens": 50},
                raw={},
            )

    root = repo_root()
    company = load_company_config(root)
    skills_catalog = load_skills_catalog(root)
    skill_cfg = next(skill for skill in skills_catalog["skills"] if skill["id"] == "game-core-loop-spec")
    dispatch_result = dispatch(
        company_cfg=company,
        skills_cfg=skills_catalog,
        department="game",
        skill_id="game-core-loop-spec",
        objective="Define a one-button arcade loop",
        root=tmp_path,
    )
    client = FakeClient()
    execution = execute_workflow(
        repo_root=root,
        company_cfg=company,
        skill_cfg=skill_cfg,
        department="game",
        objective="Define a one-button arcade loop",
        run_id=dispatch_result.run_id,
        client=client,
        state_root=tmp_path,
    )
    assert len(client.calls) == len(skill_cfg["handoff_chain"])
    assert execution.transcript_file.exists()
    assert execution.final_output_file.exists()
    assert execution.group_chat_file.exists()
    transcript_text = execution.transcript_file.read_text(encoding="utf-8")
    group_chat_text = execution.group_chat_file.read_text(encoding="utf-8")
    assert "game-systems-architect" in transcript_text
    assert "工作群纪要" in group_chat_text
    assert "Systems Architect" in group_chat_text or "systems-architect" in group_chat_text or "系统架构" in group_chat_text
    log_payload = json.loads((tmp_path / "production" / "session-logs" / f"{dispatch_result.run_id}.json").read_text(encoding="utf-8"))
    assert log_payload["execution"]["turn_count"] == len(skill_cfg["handoff_chain"])
    assert log_payload["execution"]["provider"] == "anthropic"
    assert log_payload["execution"]["group_chat_file"] == execution.group_chat_file.as_posix()


def test_execute_workflow_includes_materialized_tool_definitions_in_system_prompt(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, str]] = []

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls.append((system, user_text, model or ""))
            return AnthropicMessageResponse(
                id=f"msg-tool-prompt-{len(self.calls)}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nprompt turn {len(self.calls)}",
                stop_reason="end_turn",
                usage={"input_tokens": 100, "output_tokens": 50},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Prompt Tool Forge",
        business_type="finance",
        delivery_model="analysis",
        regulation_level="high",
        primary_artifacts=["memo", "risk_report"],
    )
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Use tool runtime context in prompt",
        root=root,
        runtime_layout=layout,
    )
    client = FakeClient()
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Use tool runtime context in prompt",
        run_id=dispatch_result.run_id,
        client=client,
        runtime_layout=layout,
    )

    assert client.calls
    system_prompt = client.calls[0][0]
    assert "Tool runtime metadata:" in system_prompt
    assert "market-data" in system_prompt
    assert "binding_state=bound" in system_prompt
    assert "capabilities=quotes, timeseries, instrument_lookup" in system_prompt


def test_execute_workflow_records_tooling_sessions_and_tool_records(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nturn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 80, "output_tokens": 30},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Tool Session Forge",
    )
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Record tooling sessions",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Record tooling sessions",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["tooling_status"] == "ready"
    assert run_record["data"]["tooling_session_count"] == len(skill_cfg["handoff_chain"])
    assert len(run_record["data"]["tooling_sessions"]) == len(skill_cfg["handoff_chain"])
    assert len(run_record["data"]["tooling_artifact_ids"]) == len(skill_cfg["handoff_chain"])
    assert all(Path(session["artifact_file"]).exists() for session in run_record["data"]["tooling_sessions"])

    resolution_records = json.loads(ctx.view_path("tool_resolution_record").read_text(encoding="utf-8"))["records"]
    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert len(resolution_records) == len(skill_cfg["handoff_chain"])
    assert len(output_records) == len(skill_cfg["handoff_chain"])

    log_payload = json.loads((instance_root / "logs" / "session-logs" / f"{dispatch_result.run_id}.json").read_text(encoding="utf-8"))
    assert len(log_payload["execution"]["tooling_sessions"]) == len(skill_cfg["handoff_chain"])


def test_execute_workflow_degraded_tooling_records_incident_and_backlog(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-degraded-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\ndegraded turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Degraded Tool Forge",
    )
    first_definition = instance_company["tooling"]["tool_definitions"][0]
    first_definition["catalog"]["readiness"] = "degraded"
    first_definition["catalog"]["missing_requirements"] = ["binding_resolution_pending"]
    first_definition["binding"]["binding_state"] = "degraded"
    first_definition["binding"]["missing_requirements"] = ["binding_resolution_pending"]
    first_definition["readiness"]["status"] = "degraded"
    first_definition["readiness"]["missing_requirements"] = ["binding_resolution_pending"]

    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Force degraded tooling",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Force degraded tooling",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["tooling_status"] == "degraded"
    assert run_record["data"]["tooling_degraded_turn_count"] > 0

    incidents = list_incidents(ctx, run_id=dispatch_result.run_id)
    assert any(incident["data"]["category"] == "tooling" for incident in incidents)
    assert any(incident["data"]["source_event_type"] == "tooling_degraded" for incident in incidents)

    backlog_records = json.loads(ctx.view_path("backlog_item").read_text(encoding="utf-8"))["records"]
    assert any(record_id.startswith("backlog-tooling-") for record_id in backlog_records)


def test_execute_workflow_blocks_when_external_tool_quota_blocks_required_tooling(tmp_path) -> None:
    class ShouldNotRunClient:
        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            raise AssertionError("Model call should not happen when tooling is blocked")

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Quota Block Forge",
        business_type="finance",
        delivery_model="analysis",
        regulation_level="high",
        primary_artifacts=["memo", "risk_report"],
    )
    base_skill = instance_skills["skills"][0]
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
        objective="Require external news tooling",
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

    with pytest.raises(ToolBrokerBlockedError, match="Tooling blocked run"):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="Require external news tooling",
            run_id=dispatch_result.run_id,
            client=ShouldNotRunClient(),
            runtime_layout=layout,
        )

    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] == "blocked"
    assert run_record["data"]["review_status"] == "blocked"
    assert run_record["data"]["tooling_status"] == "blocked"
    assert run_record["data"]["policy_check_results"]["tooling_blocked"] is True

    incidents = list_incidents(ctx, run_id=dispatch_result.run_id)
    assert any(incident["data"]["category"] == "tooling" for incident in incidents)

    log_payload = json.loads((instance_root / "logs" / "session-logs" / f"{dispatch_result.run_id}.json").read_text(encoding="utf-8"))
    assert log_payload["execution"]["blocked_by_tooling"] is True


def test_propose_reorg_consumes_tooling_remediation_candidates(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Tooling Remediation Reorg Forge",
        business_type="finance",
        delivery_model="analysis",
        regulation_level="high",
        primary_artifacts=["memo", "risk_report"],
    )
    base_skill = instance_skills["skills"][0]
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
        objective="Create tooling remediation evidence",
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

    with pytest.raises(ToolBrokerBlockedError):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="Create tooling remediation evidence",
            run_id=dispatch_result.run_id,
            client=object(),
            runtime_layout=layout,
        )

    remediation_records = build_tooling_remediation_candidates(
        ctx,
        actor="tooling-remediation-analyst",
        scope_type="company",
    )
    assert remediation_records
    assert any(
        str(record.get("data", {}).get("candidate_type", "")).strip() == "strategy_switch"
        for record in remediation_records
        if isinstance(record, dict)
    )

    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        ctx,
        actor="tooling-remediation-analyst",
        change_type="tooling_governance",
        rationale="Escalate repeated tooling failures into the governed reorg loop.",
        expected_kpi_impact={"throughput_delta": 0.02},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
        },
        evidence_scope_type="company",
    )

    assert proposal["ledger_evidence"]["tooling_recommendation_ids"]
    assert proposal["tooling_recommendations"]
    assert any(
        recommendation["candidate_type"] == "strategy_switch"
        for recommendation in proposal["tooling_recommendations"]
    )


def test_execute_workflow_emits_progress_events(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nprogress event turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 50, "output_tokens": 20},
                raw={},
            )

    events: list[dict[str, Any]] = []
    root = repo_root()
    company = load_company_config(root)
    skills_catalog = load_skills_catalog(root)
    skill_cfg = next(skill for skill in skills_catalog["skills"] if skill["id"] == "game-core-loop-spec")
    dispatch_result = dispatch(
        company_cfg=company,
        skills_cfg=skills_catalog,
        department="game",
        skill_id="game-core-loop-spec",
        objective="Emit progress events",
        root=tmp_path,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=company,
        skill_cfg=skill_cfg,
        department="game",
        objective="Emit progress events",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        state_root=tmp_path,
        progress_callback=events.append,
    )

    assert events[0]["event"] == "workflow_started"
    assert events[0]["phase"] == "design"
    assert events[0]["turn_count"] == len(skill_cfg["handoff_chain"])
    started = [event for event in events if event["event"] == "turn_started"]
    completed = [event for event in events if event["event"] == "turn_completed"]
    assert len(started) == len(skill_cfg["handoff_chain"])
    assert len(completed) == len(skill_cfg["handoff_chain"])
    assert started[0]["agent_id"] == "game-systems-architect"
    assert completed[-1]["agent_id"] == "game-qa-lead"
    assert events[-1]["event"] == "workflow_completed"


def test_execute_workflow_uses_ollama_provider_when_configured(tmp_path, monkeypatch) -> None:
    created_clients: list["FakeOllamaClient"] = []

    class FakeOllamaClient:
        provider_name = "ollama"

        def __init__(self) -> None:
            self.calls: list[tuple[str, str, str]] = []

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls.append((system, user_text, model or ""))
            return AnthropicMessageResponse(
                id=f"ollama-msg-{len(self.calls)}",
                model=model or "qwen3:8b",
                text=f"Summary\n\nlocal ollama turn {len(self.calls)}",
                stop_reason="end_turn",
                usage={"input_tokens": 90, "output_tokens": 45},
                raw={},
            )

    def _build_client():
        client = FakeOllamaClient()
        created_clients.append(client)
        return client

    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "ollama")
    monkeypatch.setenv("OPENTOWER_OLLAMA_MODEL", "qwen3:8b")
    monkeypatch.setattr("opentower_cli.workflow_executor.OllamaMessagesClient", _build_client)

    root = repo_root()
    company = load_company_config(root)
    skills_catalog = load_skills_catalog(root)
    skill_cfg = next(skill for skill in skills_catalog["skills"] if skill["id"] == "game-core-loop-spec")
    dispatch_result = dispatch(
        company_cfg=company,
        skills_cfg=skills_catalog,
        department="game",
        skill_id="game-core-loop-spec",
        objective="Run with local Ollama",
        root=tmp_path,
    )

    execution = execute_workflow(
        repo_root=root,
        company_cfg=company,
        skill_cfg=skill_cfg,
        department="game",
        objective="Run with local Ollama",
        run_id=dispatch_result.run_id,
        state_root=tmp_path,
    )

    assert execution.transcript_file.exists()
    assert execution.final_output_file.exists()
    assert len(created_clients) == 1
    assert len(created_clients[0].calls) == len(skill_cfg["handoff_chain"])
    assert all(model == "qwen3:8b" for _system, _user_text, model in created_clients[0].calls)
    log_payload = json.loads((tmp_path / "production" / "session-logs" / f"{dispatch_result.run_id}.json").read_text(encoding="utf-8"))
    assert log_payload["execution"]["provider"] == "ollama"


def test_execute_workflow_matrix_across_departments(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nturn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 80, "output_tokens": 40},
                raw={},
            )

    root = repo_root()
    company = load_company_config(root)
    skills_catalog = load_skills_catalog(root)
    cases = [
        ("game", "game-core-loop-spec"),
        ("finance", "finance-risk-war-room"),
        ("drama", "drama-season-arc"),
    ]
    for department, skill_id in cases:
        skill_cfg = next(skill for skill in skills_catalog["skills"] if skill["id"] == skill_id)
        dispatch_result = dispatch(
            company_cfg=company,
            skills_cfg=skills_catalog,
            department=department,
            skill_id=skill_id,
            objective=f"Run {skill_id}",
            root=tmp_path,
        )
        execution = execute_workflow(
            repo_root=root,
            company_cfg=company,
            skill_cfg=skill_cfg,
            department=department,
            objective=f"Run {skill_id}",
            run_id=dispatch_result.run_id,
            client=FakeClient(),
            state_root=tmp_path,
        )
        assert execution.transcript_file.exists()
        assert execution.final_output_file.exists()


def test_instance_scoped_execution_keeps_companies_isolated(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nturn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 80, "output_tokens": 40},
                raw={},
            )

    root = repo_root()
    company = load_company_config(root)
    skills_catalog = load_skills_catalog(root)
    materialized = [
        (
            materialize_legacy_department_instance(
                root=root,
                company_cfg=company,
                skills_cfg=skills_catalog,
                department_id="game",
                company_id="instance-game",
                output_root=tmp_path / "companies",
            ),
            "game",
            "game-core-loop-spec",
        ),
        (
            materialize_legacy_department_instance(
                root=root,
                company_cfg=company,
                skills_cfg=skills_catalog,
                department_id="finance",
                company_id="instance-finance",
                output_root=tmp_path / "companies",
            ),
            "finance",
            "finance-risk-war-room",
        ),
    ]

    active_snapshots: list[tuple[Path, str]] = []
    for company_root, department, skill_id in materialized:
        instance_company, instance_skills = load_materialized_company_runtime(company_root)
        skill_cfg = next(skill for skill in instance_skills["skills"] if skill["id"] == skill_id)
        layout = instance_runtime_layout(company_root)
        dispatch_result = dispatch(
            company_cfg=instance_company,
            skills_cfg=instance_skills,
            department=department,
            skill_id=skill_id,
            objective=f"Run {skill_id}",
            root=root,
            runtime_layout=layout,
        )
        execution = execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=department,
            objective=f"Run {skill_id}",
            run_id=dispatch_result.run_id,
            client=FakeClient(),
            runtime_layout=layout,
        )
        assert execution.transcript_file.exists()
        assert execution.final_output_file.exists()
        assert execution.transcript_file.is_relative_to(company_root)
        assert execution.final_output_file.is_relative_to(company_root)
        active_snapshots.append(((company_root / "runs" / "session-state" / "active.md"), dispatch_result.run_id))

    for company_root, _department, skill_id in materialized:
        instance_company, instance_skills = load_materialized_company_runtime(company_root)
        skill_cfg = next(skill for skill in instance_skills["skills"] if skill["id"] == skill_id)
        expected_output_count = 1
        assert len(list((company_root / "logs" / "session-logs").glob("*.json"))) == 1
        assert len(list((company_root / "runs" / "session-transcripts").glob("*.md"))) == 1
        assert len(list((company_root / "runs" / "group-chat-recaps").glob("*.md"))) == 1
        assert len(list((company_root / "artifacts" / "session-outputs").glob("*.md"))) == expected_output_count

    for active_file, run_id in active_snapshots:
        active_text = active_file.read_text(encoding="utf-8")
        assert run_id in active_text

def test_provider_status_from_env(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("OPENTOWER_CLAUDE_MODEL", "claude-sonnet-4-20250514")
    status = anthropic_provider_status()
    assert status.provider == "anthropic"
    assert status.api_key_present is True
    assert status.execute_ready is True
    assert status.configured_model == "claude-sonnet-4-20250514"


def test_anthropic_provider_status_normalizes_base_url(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("OPENTOWER_ANTHROPIC_API_URL", "https://example.com/v1")

    status = anthropic_provider_status()

    assert status.api_url == "https://example.com/v1/messages"


def test_ollama_provider_status_from_local_tags(monkeypatch) -> None:
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "models": [
                        {"name": "qwen3:8b"},
                        {"name": "gemma3:4b"},
                    ]
                }
            ).encode("utf-8")

    monkeypatch.setenv("OPENTOWER_OLLAMA_MODEL", "qwen3:8b")
    monkeypatch.setattr("opentower_cli.ollama_client.request.urlopen", lambda req, timeout=0: FakeResponse())

    status = ollama_provider_status()
    assert status.provider == "ollama"
    assert status.execute_ready is True
    assert status.model_available is True
    assert status.configured_model == "qwen3:8b"
    assert status.api_url.endswith("/api")
    assert status.available_models == ["qwen3:8b", "gemma3:4b"]


def test_ollama_provider_status_accepts_endpoint_style_base_url(monkeypatch) -> None:
    observed: dict[str, Any] = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def read(self) -> bytes:
            return json.dumps({"models": [{"name": "qwen3:8b"}]}).encode("utf-8")

    def _fake_urlopen(req, timeout=0):
        observed["url"] = req.full_url
        observed["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setenv("OPENTOWER_OLLAMA_MODEL", "qwen3:8b")
    monkeypatch.setenv("OPENTOWER_OLLAMA_BASE_URL", "http://localhost:11434/api/tags")
    monkeypatch.setattr("opentower_cli.ollama_client.request.urlopen", _fake_urlopen)

    status = ollama_provider_status()

    assert observed["url"] == "http://localhost:11434/api/tags"
    assert status.api_url == "http://localhost:11434/api"
    assert status.execute_ready is True


def test_openai_compatible_provider_status_from_env(monkeypatch) -> None:
    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "openai-compatible")
    monkeypatch.setenv("OPENTOWER_OPENAI_MODEL", "qwen3.5:397b-cloud")
    monkeypatch.setenv("OPENTOWER_OPENAI_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    status = openai_compatible_provider_status()
    assert status.provider == "openai-compatible"
    assert status.execute_ready is True
    assert status.api_key_present is True
    assert status.configured_model == "qwen3.5:397b-cloud"
    assert status.api_url == "https://example.com/v1/chat/completions"


def test_ollama_messages_client_parses_chat_response(monkeypatch) -> None:
    observed: dict[str, Any] = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "model": "qwen3:8b",
                    "created_at": "2026-04-16T00:00:00Z",
                    "done": True,
                    "message": {"role": "assistant", "content": "local ollama reply"},
                    "prompt_eval_count": 120,
                    "eval_count": 48,
                    "total_duration": 1000,
                }
            ).encode("utf-8")

    def _fake_urlopen(req, timeout=0):
        observed["url"] = req.full_url
        observed["body"] = json.loads(req.data.decode("utf-8"))
        observed["headers"] = dict(req.header_items())
        observed["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("opentower_cli.ollama_client.request.urlopen", _fake_urlopen)

    client = OllamaMessagesClient(api_url="http://localhost:11434")
    response = client.create_message(
        system="system prompt",
        user_text="user prompt",
        model="qwen3:8b",
        max_tokens=256,
        temperature=0.3,
    )

    assert observed["url"] == "http://localhost:11434/api/chat"
    assert observed["body"]["model"] == "qwen3:8b"
    assert observed["body"]["stream"] is False
    assert observed["body"]["think"] is False
    assert observed["body"]["options"]["num_predict"] == 256
    assert observed["body"]["options"]["temperature"] == 0.3
    assert response.text == "local ollama reply"
    assert response.usage["input_tokens"] == 120
    assert response.usage["output_tokens"] == 48


def test_ollama_messages_client_accepts_endpoint_style_api_url(monkeypatch) -> None:
    observed: dict[str, Any] = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "model": "qwen3:8b",
                    "created_at": "2026-04-16T00:00:00Z",
                    "done": True,
                    "message": {"role": "assistant", "content": "endpoint-style ollama reply"},
                    "prompt_eval_count": 100,
                    "eval_count": 40,
                }
            ).encode("utf-8")

    def _fake_urlopen(req, timeout=0):
        observed["url"] = req.full_url
        observed["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse()

    monkeypatch.setattr("opentower_cli.ollama_client.request.urlopen", _fake_urlopen)

    client = OllamaMessagesClient(api_url="http://localhost:11434/api/chat")
    response = client.create_message(
        system="system prompt",
        user_text="user prompt",
        model="qwen3:8b",
    )

    assert observed["url"] == "http://localhost:11434/api/chat"
    assert observed["body"]["model"] == "qwen3:8b"
    assert response.text == "endpoint-style ollama reply"


def test_ollama_messages_client_uses_configured_timeout(monkeypatch) -> None:
    observed: dict[str, Any] = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "model": "qwen3.5:4b",
                    "created_at": "2026-04-16T00:00:00Z",
                    "done": True,
                    "message": {"role": "assistant", "content": "OK"},
                    "prompt_eval_count": 8,
                    "eval_count": 2,
                }
            ).encode("utf-8")

    def _fake_urlopen(req, timeout=0):
        observed["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setenv("OPENTOWER_OLLAMA_REQUEST_TIMEOUT_SECONDS", "300")
    monkeypatch.setattr("opentower_cli.ollama_client.request.urlopen", _fake_urlopen)

    client = OllamaMessagesClient(api_url="http://localhost:11434")
    response = client.create_message(
        system="Reply with OK",
        user_text="test",
        model="qwen3.5:4b",
        max_tokens=8,
        temperature=0,
    )

    assert observed["timeout"] == 300.0
    assert response.text == "OK"


def test_openai_compatible_messages_client_parses_chat_response(monkeypatch) -> None:
    observed: dict[str, Any] = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "id": "chatcmpl-123",
                    "model": "qwen3.5:397b-cloud",
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": "cloud reply"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 111,
                        "completion_tokens": 22,
                        "total_tokens": 133,
                    },
                }
            ).encode("utf-8")

    def _fake_urlopen(req, timeout=0):
        observed["url"] = req.full_url
        observed["body"] = json.loads(req.data.decode("utf-8"))
        observed["headers"] = dict(req.header_items())
        observed["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("opentower_cli.openai_compatible_client.request.urlopen", _fake_urlopen)

    client = OpenAICompatibleMessagesClient(
        api_url="https://example.com/v1",
        api_key="sk-test",
    )
    response = client.create_message(
        system="system prompt",
        user_text="user prompt",
        model="qwen3.5:397b-cloud",
        max_tokens=256,
        temperature=0.1,
    )

    assert observed["url"] == "https://example.com/v1/chat/completions"
    assert observed["body"]["model"] == "qwen3.5:397b-cloud"
    assert observed["body"]["max_tokens"] == 256
    assert observed["body"]["temperature"] == 0.1
    assert response.text == "cloud reply"
    assert response.usage["input_tokens"] == 111
    assert response.usage["output_tokens"] == 22


def test_anthropic_messages_client_normalizes_base_url() -> None:
    client = AnthropicMessagesClient(
        api_key="sk-ant",
        api_url="https://api.anthropic.com/v1",
    )

    assert client.api_url == "https://api.anthropic.com/v1/messages"


def test_provider_status_cli(capsys, monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    rc = cli_mod.main(["provider-status"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "provider: anthropic" in captured.out
    assert "execute_ready: false" in captured.out


def test_provider_status_cli_for_ollama(capsys, monkeypatch) -> None:
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def read(self) -> bytes:
            return json.dumps({"models": [{"name": "qwen3:8b"}]}).encode("utf-8")

    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "ollama")
    monkeypatch.setenv("OPENTOWER_OLLAMA_MODEL", "qwen3:8b")
    monkeypatch.setattr("opentower_cli.ollama_client.request.urlopen", lambda req, timeout=0: FakeResponse())

    rc = cli_mod.main(["provider-status"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "provider: ollama" in captured.out
    assert "model_available: true" in captured.out
    assert "execute_ready: true" in captured.out
    assert "available_models: qwen3:8b" in captured.out


def test_provider_status_cli_accepts_anthropic_overrides(capsys, monkeypatch) -> None:
    observed: dict[str, str] = {}

    def fake_provider_status():
        observed["api_key"] = cli_mod.os.environ.get("ANTHROPIC_API_KEY", "")
        observed["preferred_api_key"] = cli_mod.os.environ.get("OPENTOWER_ANTHROPIC_API_KEY", "")
        return anthropic_provider_status()

    monkeypatch.setenv("OPENTOWER_ANTHROPIC_API_KEY", "stale-key")
    monkeypatch.setattr(cli_mod, "provider_status", fake_provider_status)

    rc = cli_mod.main(
        [
            "provider-status",
            "--provider",
            "anthropic",
            "--model",
            "claude-sonnet-4-20250514",
            "--api-base-url",
            "https://api.anthropic.com/v1",
            "--api-key",
            "sk-ant",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert observed["api_key"] == "sk-ant"
    assert observed["preferred_api_key"] == "sk-ant"
    assert "provider: anthropic" in captured.out
    assert "configured_model: claude-sonnet-4-20250514" in captured.out
    assert "api_url: https://api.anthropic.com/v1/messages" in captured.out
    assert "execute_ready: true" in captured.out


def test_provider_status_cli_accepts_openai_compatible_overrides(capsys, monkeypatch) -> None:
    observed: dict[str, str] = {}

    def fake_provider_status():
        observed["api_key"] = cli_mod.os.environ.get("OPENAI_API_KEY", "")
        observed["preferred_api_key"] = cli_mod.os.environ.get("OPENTOWER_OPENAI_API_KEY", "")
        return openai_compatible_provider_status()

    monkeypatch.setenv("OPENTOWER_OPENAI_API_KEY", "stale-key")
    monkeypatch.setattr(cli_mod, "provider_status", fake_provider_status)

    rc = cli_mod.main(
        [
            "provider-status",
            "--provider",
            "openai-compatible",
            "--model",
            "qwen3.5:397b-cloud",
            "--api-base-url",
            "https://example.com/v1",
            "--api-key",
            "sk-test",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert observed["api_key"] == "sk-test"
    assert observed["preferred_api_key"] == "sk-test"
    assert "provider: openai-compatible" in captured.out
    assert "configured_model: qwen3.5:397b-cloud" in captured.out
    assert "api_url: https://example.com/v1/chat/completions" in captured.out
    assert "execute_ready: true" in captured.out


def test_dispatch_cli_execute_accepts_provider_overrides(tmp_path, monkeypatch, capsys) -> None:
    class _Execution:
        def __init__(self) -> None:
            self.transcript_file = tmp_path / "transcript.md"
            self.final_output_file = tmp_path / "final.md"
            self.group_chat_file = tmp_path / "group-chat.md"

    observed: dict[str, str] = {}

    def fake_execute_workflow(
        *,
        repo_root: Path,
        company_cfg: dict[str, Any],
        skill_cfg: dict[str, Any],
        department: str,
        objective: str,
        run_id: str,
        max_tokens: int = 1400,
        temperature: float = 0.2,
        state_root: Path | None = None,
        runtime_layout=None,
        kernel_ctx=None,
        progress_callback=None,
        **_: Any,
    ):
        observed["provider"] = cli_mod.os.environ.get("OPENTOWER_MODEL_PROVIDER", "")
        observed["model"] = cli_mod.os.environ.get("OPENTOWER_OPENAI_MODEL", "")
        observed["api_base_url"] = cli_mod.os.environ.get("OPENTOWER_OPENAI_BASE_URL", "")
        observed["preferred_api_key"] = cli_mod.os.environ.get("OPENTOWER_OPENAI_API_KEY", "")
        observed["api_key"] = cli_mod.os.environ.get("OPENAI_API_KEY", "")
        return _Execution()

    monkeypatch.setenv("OPENTOWER_OPENAI_API_KEY", "stale-key")
    monkeypatch.setattr(cli_mod, "execute_workflow", fake_execute_workflow)

    rc = cli_mod.main(
        [
            "dispatch",
            "--department",
            "game",
            "--skill",
            "game-core-loop-spec",
            "--objective",
            "Use external API",
            "--execute",
            "--provider",
            "openai-compatible",
            "--model",
            "qwen3.5:397b-cloud",
            "--api-base-url",
            "https://example.com/v1",
            "--api-key",
            "sk-test",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert observed["provider"] == "openai-compatible"
    assert observed["model"] == "qwen3.5:397b-cloud"
    assert observed["api_base_url"] == "https://example.com/v1"
    assert observed["preferred_api_key"] == "sk-test"
    assert observed["api_key"] == "sk-test"
    assert "execution_provider: openai-compatible" in captured.out
    assert "execution_model: qwen3.5:397b-cloud" in captured.out
    assert "group_chat_file:" in captured.out


def test_json_payload_from_arg_accepts_drive_letter_style_paths(tmp_path, monkeypatch) -> None:
    payload_path = write_json(tmp_path / "payload.json", {"change_type": "reorg"})
    configure_posix_drive_mapping(
        monkeypatch,
        {
            "/mnt/c/tmp/payload.json": payload_path,
        },
    )

    payload = cli_mod._json_payload_from_arg("C:/tmp/payload.json", tmp_path)

    assert payload == {"change_type": "reorg"}


def test_load_brief_preserves_drive_letter_constraint_paths_on_posix(tmp_path, monkeypatch) -> None:
    from opentower_cli import path_compat
    from opentower_cli.company_builder import load_brief

    brief_path = write_json(
        tmp_path / "brief.json",
        {
            "company_name": "Drive Letter Forge",
            "constraints": {
                "reference_library_root": "D:/refs",
                "reference_library_file": "D:/refs/library.json",
                "rollout_manifest_file": "D:/rollout/activation-manifest.json",
            },
        },
    )
    monkeypatch.setattr(path_compat, "_host_is_windows", lambda: False)

    brief = load_brief(brief_path)

    constraints = brief["constraints"]
    assert str(constraints["reference_library_root"]).replace("\\", "/").endswith("/mnt/d/refs")
    assert str(constraints["reference_library_file"]).replace("\\", "/").endswith("/mnt/d/refs/library.json")
    assert str(constraints["rollout_manifest_file"]).replace("\\", "/").endswith("/mnt/d/rollout/activation-manifest.json")


def test_load_reference_file_entries_accepts_drive_letter_style_paths_on_posix(tmp_path, monkeypatch) -> None:
    from opentower_cli.reference_library import load_reference_file_entries

    reference_file = write_json(
        tmp_path / "references.json",
        {
                "references": [
                    {
                        "reference_id": "drive-letter-ref",
                        "title": "Drive Letter Reference",
                        "source_department_id": "game",
                        "proposed_family": "interactive_product_studio",
                        "reference_level": "promoted_reference",
                    }
                ]
            },
        )
    configure_posix_drive_mapping(
        monkeypatch,
        {
            "/mnt/d/refs.json": reference_file,
        },
    )

    entries = load_reference_file_entries("D:/refs.json", root=tmp_path)

    assert [entry["reference_id"] for entry in entries] == ["drive-letter-ref"]


def test_rollout_manifest_path_accepts_drive_letter_style_paths_on_posix(tmp_path, monkeypatch) -> None:
    from opentower_cli import path_compat
    from opentower_cli.rollout_control import rollout_manifest_path

    monkeypatch.setattr(path_compat, "_host_is_windows", lambda: False)

    resolved = rollout_manifest_path(tmp_path, "D:/rollout/activation-manifest.json")

    assert str(resolved).replace("\\", "/").endswith("/mnt/d/rollout/activation-manifest.json")


def test_simulation_report_root_accepts_drive_letter_style_paths_on_posix(tmp_path, monkeypatch) -> None:
    from opentower_cli import path_compat

    monkeypatch.setattr(path_compat, "_host_is_windows", lambda: False)

    resolved = simulation_suite_mod._simulation_report_root(tmp_path, "D:/rollout/activation-manifest.json")

    assert str(resolved).replace("\\", "/").endswith("/mnt/d/rollout")


def test_discover_architecture_cli_accepts_drive_letter_paths_on_posix(tmp_path, monkeypatch, capsys) -> None:
    brief_path = write_json(
        tmp_path / "brief.json",
        {
            "company_name": "CLI Drive Letter Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec"],
        },
    )
    output_path = tmp_path / "discovery.json"
    configure_posix_drive_mapping(
        monkeypatch,
        {
            "/mnt/d/brief.json": brief_path,
            "/mnt/d/discovery.json": output_path,
        },
    )
    monkeypatch.setattr(
        cli_mod,
        "discover_company_architecture",
        lambda **_: {"selected_family": "interactive_product_studio"},
    )

    rc = cli_mod.main(
        [
            "discover-architecture",
            "--brief-file",
            "D:/brief.json",
            "--output",
            "D:/discovery.json",
        ]
    )
    captured = capsys.readouterr()

    assert rc == 0
    assert "interactive_product_studio" in captured.out
    assert json.loads(output_path.read_text(encoding="utf-8"))["selected_family"] == "interactive_product_studio"


def test_instantiate_company_cli_accepts_drive_letter_paths_on_posix(tmp_path, monkeypatch, capsys) -> None:
    blueprint_path = write_json(tmp_path / "blueprint.json", {"company_id": "drive-letter-demo"})
    output_dir = tmp_path / "companies"
    observed: dict[str, Any] = {}

    configure_posix_drive_mapping(
        monkeypatch,
        {
            "/mnt/d/blueprint.json": blueprint_path,
            "/mnt/d/companies": output_dir,
        },
    )

    def fake_instantiate_company_from_blueprint(*, root: Path, blueprint: dict[str, Any], output_root: Path | None, company_id: str | None):
        observed["root"] = root
        observed["blueprint"] = blueprint
        observed["output_root"] = output_root
        observed["company_id"] = company_id
        return (output_root or tmp_path) / "drive-letter-demo"

    monkeypatch.setattr(cli_mod, "instantiate_company_from_blueprint", fake_instantiate_company_from_blueprint)

    rc = cli_mod.main(
        [
            "instantiate-company",
            "--blueprint",
            "D:/blueprint.json",
            "--output-dir",
            "D:/companies",
        ]
    )
    captured = capsys.readouterr()

    assert rc == 0
    assert observed["blueprint"]["company_id"] == "drive-letter-demo"
    assert observed["output_root"] == output_dir
    assert "instance_root:" in captured.out


def test_humanize_root_from_env(monkeypatch) -> None:
    monkeypatch.setenv("CODEX_HOME", "D:/custom/codex-home")
    resolved = _resolve_humanize_root("gitbash")
    assert str(resolved).replace("\\", "/").endswith("D:/custom/codex-home".replace("\\", "/"))


def test_shell_path_conversion() -> None:
    path = Path("D:/Code/OpenTower/plans/opentower-plan.md")
    wsl = _shell_path(path, "wsl")
    gitbash = _shell_path(path, "gitbash")
    assert wsl.startswith("/mnt/d/")
    assert gitbash.startswith("/d/")


def test_humanize_root_keeps_posix_for_wsl(monkeypatch) -> None:
    monkeypatch.setenv("CODEX_HOME", "/home/alice/.codex")
    resolved = _resolve_humanize_root("wsl")
    assert resolved == "/home/alice/.codex"
    script = _humanize_script_path(resolved, "rlcr-stop-gate.sh", "wsl")
    assert script == "/home/alice/.codex/skills/humanize/scripts/rlcr-stop-gate.sh"


def test_humanize_root_keeps_posix_for_gitbash(monkeypatch) -> None:
    monkeypatch.setenv("CODEX_HOME", "/c/Users/alice/.codex")
    resolved = _resolve_humanize_root("gitbash")
    assert resolved == "/c/Users/alice/.codex"
    script = _humanize_script_path(resolved, "setup-rlcr-loop.sh", "gitbash")
    assert script == "/c/Users/alice/.codex/skills/humanize/scripts/setup-rlcr-loop.sh"


def test_humanize_script_env_bootstraps_windows_gitbash(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cli_mod.os, "name", "nt", raising=False)
    monkeypatch.setattr(cli_mod.Path, "home", lambda: tmp_path)
    runtime = ShellRuntime("gitbash", ["bash", "-lc"])

    env = _humanize_script_env(runtime)

    expected = tmp_path / ".codex" / "memories" / "tmp"
    assert env is not None
    assert expected.is_dir()
    assert env["HUMANIZE_CODEX_BYPASS_SANDBOX"] == "true"
    assert env["TMP"] == str(expected)
    assert env["TEMP"] == str(expected)
    assert env["TMPDIR"] == str(expected)


def test_humanize_script_env_skips_non_windows_or_non_gitbash(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cli_mod.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(cli_mod.os, "name", "posix", raising=False)
    assert _humanize_script_env(ShellRuntime("gitbash", ["bash", "-lc"])) is None
    monkeypatch.setattr(cli_mod.os, "name", "nt", raising=False)
    assert _humanize_script_env(ShellRuntime("wsl", ["wsl.exe", "bash", "-lc"])) is None


def test_run_humanize_script_passes_bootstrap_env(monkeypatch, tmp_path, capsys) -> None:
    captured: dict[str, Any] = {}

    class _Proc:
        returncode = 0
        stdout = "stdout line\n"
        stderr = "stderr line\n"

    def fake_run(cmd, cwd, env, capture_output, text, encoding, errors):
        captured["cmd"] = cmd
        captured["cwd"] = cwd
        captured["env"] = env
        captured["capture_output"] = capture_output
        captured["text"] = text
        captured["encoding"] = encoding
        captured["errors"] = errors
        return _Proc()

    monkeypatch.setattr(cli_mod, "_humanize_script_env", lambda runtime: {"HUMANIZE_CODEX_BYPASS_SANDBOX": "true"})
    monkeypatch.setattr(cli_mod.subprocess, "run", fake_run)

    rc = cli_mod._run_humanize_script("echo hi", tmp_path, ShellRuntime("gitbash", ["bash", "-lc"]))
    captured_io = capsys.readouterr()

    assert rc == 0
    assert captured["cmd"] == ["bash", "-lc", "echo hi"]
    assert captured["cwd"] == str(tmp_path)
    assert captured["env"] == {"HUMANIZE_CODEX_BYPASS_SANDBOX": "true"}
    assert captured["capture_output"] is True
    assert captured["text"] is True
    assert captured["encoding"] == "utf-8"
    assert captured["errors"] == "replace"
    assert "stdout line" in captured_io.out
    assert "stderr line" in captured_io.out


def test_probe_runtime_timeout_is_handled(monkeypatch) -> None:
    def _boom(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd=["bash"], timeout=5)

    monkeypatch.setattr(subprocess, "run", _boom)
    runtime = ShellRuntime("gitbash", ["bash", "-lc"])
    assert _probe_runtime(runtime) is False


def test_wsl_default_humanize_root_uses_wsl_home(monkeypatch) -> None:
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(cli_mod, "_detect_wsl_home", lambda: "/home/alice")
    resolved = _resolve_humanize_root("wsl")
    assert resolved == "/home/alice/.codex"


def test_gitbash_default_humanize_root_uses_gitbash_home(monkeypatch) -> None:
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(cli_mod, "_detect_gitbash_home", lambda _launcher=None: "/c/Users/alice")
    resolved = _resolve_humanize_root("gitbash")
    assert resolved == "/c/Users/alice/.codex"


def test_codex_home_flavor_preference(monkeypatch) -> None:
    monkeypatch.setenv("CODEX_HOME", "/home/alice/.codex")
    assert _preferred_flavors_from_codex_home()[0] == "wsl"
    monkeypatch.setenv("CODEX_HOME", "/c/Users/alice/.codex")
    assert _preferred_flavors_from_codex_home()[0] == "gitbash"
    monkeypatch.setenv("CODEX_HOME", "/opt/codex")
    assert _preferred_flavors_from_codex_home()[0] == "wsl"


def test_translate_posix_path_for_shell_flavor() -> None:
    assert _translate_posix_path_for_flavor("/c/Users/alice/.codex", "wsl") == "/mnt/c/Users/alice/.codex"
    assert _translate_posix_path_for_flavor("/mnt/d/Code/.codex", "gitbash") == "/d/Code/.codex"
