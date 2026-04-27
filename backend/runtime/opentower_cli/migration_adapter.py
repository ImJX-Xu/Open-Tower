from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .catalog_contract import (
    DEFAULT_SKILL_READINESS,
    DEFAULT_SKILL_SOURCE_TYPE,
    DEFAULT_SKILL_STRATEGY,
    DEFAULT_SKILL_VALIDATION_STATUS,
    build_catalog_contract_fields,
)
from .path_compat import ensure_safe_path_component, path_from_user_input
from .platform_bootstrap import FAMILY_BY_DEPARTMENT, INSTANCE_SKELETON_DIRS, build_reference_seed_packages
from .schema_validator import validate_payload
from .strategy_selector import skill_strategy_decision
from .tool_catalog import (
    build_family_tool_catalog,
    default_tool_bindings,
    default_tool_readiness,
    materialize_tool_runtime,
    tool_definition_payloads,
)


DEFAULT_COMPANY_ROOT = Path("production") / "companies"
LEGACY_CUSTOM_FAMILY_TOOL_FALLBACK = "interactive_product_studio"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_generated_tool_definition_files(
    company_root: Path,
    *,
    tool_rows: list[dict[str, Any]],
    binding_rows: list[dict[str, Any]],
    readiness_rows: list[dict[str, Any]],
    org_version_id: str | None = None,
    include_active_root: bool = True,
) -> None:
    roots: list[Path] = []
    normalized_org_version_id = str(org_version_id or "").strip()
    if normalized_org_version_id:
        roots.append(company_root / "org-versions" / normalized_org_version_id / "generated" / "tools")
    if include_active_root:
        roots.append(company_root / "generated" / "tools")
    if not roots:
        return
    for row in tool_definition_payloads(tool_rows, binding_rows, readiness_rows):
        for root in roots:
            _write_json(root / f"{row['tool_id']}.json", row["payload"])


def _generated_tool_definition_path(company_root: Path, tool_id: str, org_version_id: str | None = None) -> Path:
    safe_tool_id = ensure_safe_path_component(tool_id, label="tool_id")
    normalized_org_version_id = str(org_version_id or "").strip()
    if normalized_org_version_id:
        return company_root / "org-versions" / normalized_org_version_id / "generated" / "tools" / f"{safe_tool_id}.json"
    return company_root / "generated" / "tools" / f"{safe_tool_id}.json"


def _validate_generated_tool_definition(
    *,
    path: Path,
    payload: dict[str, Any],
    tool_id: str,
    catalog_row: dict[str, Any],
    binding_row: dict[str, Any],
    readiness_row: dict[str, Any],
) -> dict[str, Any]:
    payload_tool_id = str(payload.get("tool_id", "")).strip()
    if payload_tool_id != tool_id:
        raise ValueError(
            f"Generated tool definition '{path.as_posix()}' tool_id mismatch: {payload_tool_id or '<missing>'} != {tool_id}"
        )
    catalog_payload = payload.get("catalog", {})
    if not isinstance(catalog_payload, dict) or str(catalog_payload.get("id", "")).strip() != tool_id:
        raise ValueError(f"Generated tool definition '{path.as_posix()}' is missing a matching catalog payload for '{tool_id}'")
    binding_payload = payload.get("binding", {})
    if not isinstance(binding_payload, dict) or str(binding_payload.get("tool_id", "")).strip() != tool_id:
        raise ValueError(f"Generated tool definition '{path.as_posix()}' is missing a matching binding payload for '{tool_id}'")
    readiness_payload = payload.get("readiness", {})
    if not isinstance(readiness_payload, dict) or str(readiness_payload.get("tool_id", "")).strip() != tool_id:
        raise ValueError(f"Generated tool definition '{path.as_posix()}' is missing a matching readiness payload for '{tool_id}'")
    if catalog_payload != catalog_row:
        raise ValueError(f"Generated tool definition '{path.as_posix()}' does not match runtime tool catalog for '{tool_id}'")
    if binding_payload != binding_row:
        raise ValueError(f"Generated tool definition '{path.as_posix()}' does not match runtime tool binding for '{tool_id}'")
    if readiness_payload != readiness_row:
        raise ValueError(f"Generated tool definition '{path.as_posix()}' does not match runtime tool readiness for '{tool_id}'")
    return payload


def _load_generated_tool_definitions(
    company_root: Path,
    *,
    tool_catalog: dict[str, Any],
    binding_rows: list[dict[str, Any]],
    readiness_rows: list[dict[str, Any]],
    org_version_id: str | None = None,
) -> list[dict[str, Any]]:
    tool_rows = tool_catalog.get("tools", []) if isinstance(tool_catalog, dict) else []
    if not isinstance(tool_rows, list) or not tool_rows:
        return []
    binding_by_tool = {
        str(row.get("tool_id", "")).strip(): row
        for row in binding_rows
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    readiness_by_tool = {
        str(row.get("tool_id", "")).strip(): row
        for row in readiness_rows
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    generated_payload_by_tool = {
        str(row["tool_id"]).strip(): dict(row["payload"])
        for row in tool_definition_payloads(tool_rows, binding_rows, readiness_rows)
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip() and isinstance(row.get("payload"), dict)
    }
    definitions: list[dict[str, Any]] = []
    for row in tool_rows:
        if not isinstance(row, dict):
            continue
        tool_id = str(row.get("id", "")).strip()
        if not tool_id:
            continue
        definition_path = _generated_tool_definition_path(company_root, tool_id, org_version_id)
        if definition_path.exists():
            payload = _read_json(definition_path)
            if not isinstance(payload, dict):
                raise ValueError(f"Generated tool definition must be a mapping: {definition_path.as_posix()}")
        elif org_version_id:
            payload = generated_payload_by_tool.get(tool_id)
            if not isinstance(payload, dict):
                raise ValueError(f"Missing generated tool definition for '{tool_id}': {definition_path.as_posix()}")
        else:
            raise ValueError(f"Missing generated tool definition for '{tool_id}': {definition_path.as_posix()}")
        definitions.append(
            _validate_generated_tool_definition(
                path=definition_path,
                payload=payload,
                tool_id=tool_id,
                catalog_row=row,
                binding_row=binding_by_tool.get(tool_id, {}),
                readiness_row=readiness_by_tool.get(tool_id, {}),
            )
        )
    return definitions


def _stable_unique_strings(values: list[Any]) -> list[str]:
    return list(dict.fromkeys(str(value).strip() for value in values if isinstance(value, str) and str(value).strip()))


def _display_name(identifier: str) -> str:
    return identifier.replace("-", " ").replace("_", " ").title()


def _normalize_seed_agent_list(values: list[Any], *, owner: str) -> list[str]:
    normalized: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        agent_id = value.strip()
        if not agent_id:
            continue
        if agent_id == "department-lead":
            agent_id = owner
        normalized.append(agent_id)
    return _stable_unique_strings(normalized)


def _fallback_seed_profile(operating_loops: list[str]) -> dict[str, Any]:
    return {
        "operating_cadence": {
            "daily": "Department planning and delivery sync",
            "weekly": "Workflow health and evidence review",
            "monthly": "Operating model retrospective",
        },
        "kpi_profile": {
            "north_star": "workflow_throughput",
            "leading_indicators": ["throughput", "quality_pass_rate", "handoff_quality"],
            "lagging_indicators": ["budget_burn", "incident_rate"],
        },
        "evidence_profile": {
            "required_artifacts": ["handoff_record"],
            "required_reviews": ["owner_review"],
            "completion_state_rules": ["missing_reviews_blocks_completion"],
        },
        "operating_loops": operating_loops,
        "policy_constraints": {
            "memory_policy": "Keep compatibility seeds scoped to current workflow context.",
            "budget_policy": "Preserve owner review gates before major changes.",
            "artifact_policy": "Carry forward evidence lineage when migrating seed instances.",
        },
    }


def _legacy_seed_blueprint(
    *,
    company_id: str,
    company_cfg: dict[str, Any],
    department: dict[str, Any],
    department_id: str,
    skill_rows: list[dict[str, Any]],
    seed_reference_id: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    from .company_builder import (
        FAMILY_PROFILES,
        _operating_loop_templates,
        _resolve_stage_template,
        build_company_tool_gates,
        tool_policy_from_gate,
    )

    selected_family = FAMILY_BY_DEPARTMENT.get(department_id, "custom_family")
    raw_phases = _stable_unique_strings([str(row.get("phase", "")).strip() for row in skill_rows if isinstance(row, dict)])
    fallback_loops = raw_phases or ["operate"]
    profile = dict(FAMILY_PROFILES.get(selected_family, _fallback_seed_profile(fallback_loops)))
    operating_loops = list(profile.get("operating_loops", [])) or fallback_loops
    company_name = str(department.get("name", "")).strip() or _display_name(company_id)
    generated_at_utc = _utc_now_iso()

    if selected_family in FAMILY_PROFILES:
        operating_loop_templates = _operating_loop_templates(company_id=company_id, family_id=selected_family)
        loop_id = str(operating_loop_templates[0]["loop_id"]).strip() if operating_loop_templates else f"{company_id}-seed-loop"
    else:
        loop_id = f"{company_id}-seed-loop"
        operating_loop_templates = [
            {
                "loop_id": loop_id,
                "selected_family": selected_family,
                "stage_id": phase,
                "stage_order": index,
                "phase_aliases": [phase],
                "required_artifacts": ["handoff_record"],
                "required_reviews": ["owner_review"],
            }
            for index, phase in enumerate(operating_loops)
        ]

    template_by_phase: dict[str, dict[str, Any]] = {}
    if selected_family in FAMILY_PROFILES:
        for phase in raw_phases:
            try:
                stage_order, template = _resolve_stage_template(selected_family, phase)
            except ValueError:
                stage_order = operating_loops.index(phase) if phase in operating_loops else len(operating_loops)
                if phase not in operating_loops:
                    operating_loops.append(phase)
                template = {
                    "stage_id": phase,
                    "required_artifacts": ["handoff_record"],
                    "required_reviews": ["owner_review"],
                }
                operating_loop_templates.append(
                    {
                        "loop_id": loop_id,
                        "selected_family": selected_family,
                        "stage_id": phase,
                        "stage_order": stage_order,
                        "phase_aliases": [phase],
                        "required_artifacts": list(template["required_artifacts"]),
                        "required_reviews": list(template["required_reviews"]),
                    }
                )
            template_by_phase[phase] = {
                "stage_id": str(template["stage_id"]).strip() or phase,
                "stage_order": int(stage_order),
                "required_artifacts": _stable_unique_strings(list(template.get("required_artifacts", []))) or ["handoff_record"],
                "required_reviews": _stable_unique_strings(list(template.get("required_reviews", []))) or ["owner_review"],
            }
    else:
        for index, phase in enumerate(operating_loops):
            template_by_phase[phase] = {
                "stage_id": phase,
                "stage_order": index,
                "required_artifacts": ["handoff_record"],
                "required_reviews": ["owner_review"],
            }

    referenced_agents: list[str] = []
    for row in skill_rows:
        if not isinstance(row, dict):
            continue
        for key in ("default_agents", "handoff_chain", "escalation_path"):
            referenced_agents.extend(agent for agent in row.get(key, []) if isinstance(agent, str))

    owner = str(department.get("owner", "")).strip()
    agents = _stable_unique_strings(
        ([owner] if owner else [])
        + list(department.get("agents", []))
        + referenced_agents
    )
    if not owner:
        owner = agents[0] if agents else f"{department_id}-owner"
        agents = _stable_unique_strings([owner] + agents)

    global_escalation_path = _normalize_seed_agent_list(
        list(company_cfg.get("coordination", {}).get("escalation_path", [])),
        owner=owner,
    )
    leading_kpis = _stable_unique_strings(list(profile.get("kpi_profile", {}).get("leading_indicators", []))) or ["throughput"]
    evidence_profile = dict(profile.get("evidence_profile", {})) if isinstance(profile.get("evidence_profile"), dict) else {}
    legacy_skill_strategy = skill_strategy_decision(
        brief={"company_id": company_id, "constraints": {}},
        matched_references=[
            {
                "reference_id": seed_reference_id,
                "provenance": {"source": "local_reference_library"},
            }
        ],
        selected_family=selected_family,
    )
    skill_strategy = str(legacy_skill_strategy.get("strategy", DEFAULT_SKILL_STRATEGY)).strip() or DEFAULT_SKILL_STRATEGY
    skill_source_type = (
        str(legacy_skill_strategy.get("source_type", DEFAULT_SKILL_SOURCE_TYPE)).strip() or DEFAULT_SKILL_SOURCE_TYPE
    )
    skill_source_id = str(legacy_skill_strategy.get("source_id", seed_reference_id)).strip() or seed_reference_id
    strategy_rationale = [
        str(item).strip()
        for item in legacy_skill_strategy.get("strategy_rationale", [])
        if str(item).strip()
    ]
    strategy_inputs = legacy_skill_strategy.get("strategy_inputs", {})
    if not isinstance(strategy_inputs, dict):
        strategy_inputs = {}

    normalized_skill_rows: list[dict[str, Any]] = []
    for row in skill_rows:
        if not isinstance(row, dict):
            continue
        phase = str(row.get("phase", "")).strip() or "operate"
        stage_metadata = template_by_phase.get(
            phase,
            {
                "stage_id": phase,
                "stage_order": operating_loops.index(phase) if phase in operating_loops else len(operating_loops),
                "required_artifacts": ["handoff_record"],
                "required_reviews": ["owner_review"],
            },
        )
        if phase not in operating_loops:
            operating_loops.append(phase)
        skill_id = str(row.get("id", "")).strip()
        normalized_skill_rows.append(
            {
                **row,
                "id": skill_id,
                "source_skill_id": skill_id,
                "department": department_id,
                "default_agents": _normalize_seed_agent_list(list(row.get("default_agents", [])), owner=owner) or ([owner] if owner else []),
                "handoff_chain": _normalize_seed_agent_list(list(row.get("handoff_chain", [])), owner=owner) or ([owner] if owner else []),
                "escalation_path": _normalize_seed_agent_list(list(row.get("escalation_path", [])) + global_escalation_path, owner=owner) or ([owner] if owner else []),
                "acceptance_checks": _stable_unique_strings(list(row.get("acceptance_checks", []))) or ["owner_review"],
                "output": _stable_unique_strings(list(row.get("output", []))) or ["handoff_record"],
                "selected_family": selected_family,
                "loop_id": loop_id,
                "stage_id": str(stage_metadata["stage_id"]).strip() or phase,
                "stage_order": int(stage_metadata["stage_order"]),
                "stage_required_artifacts": _stable_unique_strings(list(stage_metadata["required_artifacts"])) or ["handoff_record"],
                "stage_required_reviews": _stable_unique_strings(list(stage_metadata["required_reviews"])) or ["owner_review"],
                "operating_loops": list(operating_loops),
                **build_catalog_contract_fields(
                    company_id=company_id,
                    selected_family=selected_family,
                    strategy=skill_strategy,
                    source_type=skill_source_type,
                    source_id=skill_source_id,
                    readiness=DEFAULT_SKILL_READINESS,
                    validation_status=DEFAULT_SKILL_VALIDATION_STATUS,
                    validated_at_utc=generated_at_utc,
                    builder="migration_adapter._legacy_seed_blueprint",
                    extra_provenance={
                        "compatibility_mode": "legacy_department_seed",
                        "source_department_id": department_id,
                        "strategy_rationale": list(strategy_rationale),
                        "strategy_inputs": dict(strategy_inputs),
                    },
                ),
            }
        )

    escalation_path = _stable_unique_strings(
        global_escalation_path
        + [owner]
        + [agent for row in normalized_skill_rows for agent in row.get("escalation_path", []) if isinstance(agent, str)]
    ) or [owner]
    role_charters = [
        {
            "role_id": agent_id,
            "source_role_id": agent_id,
            "display_name": _display_name(agent_id),
            "department_id": department_id,
            "charter": f"Operate the {company_name} seed workflow in compatibility mode.",
            "decision_scope": "department_governance" if agent_id == owner else "workflow_delivery",
            "primary_kpis": leading_kpis,
        }
        for agent_id in agents
    ]

    tool_rows = build_family_tool_catalog(
        company_id=company_id,
        family_id=selected_family,
        brief={"company_id": company_id, "constraints": {}},
        generated_at_utc=generated_at_utc,
    )
    if not tool_rows:
        fallback_tool_rows = build_family_tool_catalog(
            company_id=company_id,
            family_id=LEGACY_CUSTOM_FAMILY_TOOL_FALLBACK,
            brief={"company_id": company_id, "constraints": {}},
            generated_at_utc=generated_at_utc,
        )
        tool_rows = [
            {
                **row,
                "selected_family": selected_family,
            }
            for row in fallback_tool_rows
            if isinstance(row, dict)
        ]
    tool_gates = build_company_tool_gates(normalized_skill_rows, tool_rows)
    tool_gate_by_skill = {
        str(row.get("skill_id", "")).strip(): row
        for row in tool_gates
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    for row in normalized_skill_rows:
        gate_row = tool_gate_by_skill.get(str(row.get("id", "")).strip(), {})
        row["tool_gate_id"] = str(gate_row.get("tool_gate_id", "")).strip()
        row["tool_policy"] = tool_policy_from_gate(gate_row)

    blueprint = {
        "schema_version": "1.0",
        "blueprint_id": f"blueprint-{company_id}-v1",
        "company_id": company_id,
        "company_name": company_name,
        "selected_family": selected_family,
        "proposed_family": selected_family,
        "source_department_id": department_id,
        "owner": owner,
        "agents": agents,
        "skills": [row["id"] for row in normalized_skill_rows],
        "legacy_seed_reference": seed_reference_id,
        "architecture_rationale": {
            "compatibility_mode": "legacy_department_seed",
            "source_department_id": department_id,
            "seed_reference_id": seed_reference_id,
            "source_configs": ["org/company.yaml", "org/skills.yaml"],
        },
        "decision_rights": {
            "org_owner": owner,
            "budget_owner": owner,
            "evidence_owner": owner,
            "escalation_path": escalation_path,
        },
        "org_graph": {
            "company_node": {"id": company_id, "type": "company"},
            "departments": [
                {
                    "department_id": department_id,
                    "name": company_name,
                    "owner": owner,
                    "agents": agents,
                }
            ],
            "reporting_lines": [
                {"from": agent_id, "to": owner}
                for agent_id in agents
                if agent_id != owner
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
                for row in normalized_skill_rows
            ],
            "handoff_edges": [
                {
                    "skill_id": row["id"],
                    "from": source_agent,
                    "to": target_agent,
                }
                for row in normalized_skill_rows
                for source_agent, target_agent in zip(row["handoff_chain"], row["handoff_chain"][1:])
            ],
        },
        "operating_cadence": dict(profile.get("operating_cadence", {})),
        "operating_loops": list(operating_loops),
        "operating_loop_templates": operating_loop_templates,
        "kpi_model": dict(profile.get("kpi_profile", {})),
        "evidence_contract": {
            **evidence_profile,
            "required_artifacts": _stable_unique_strings(list(evidence_profile.get("required_artifacts", []))) or ["handoff_record"],
            "required_reviews": _stable_unique_strings(list(evidence_profile.get("required_reviews", []))) or ["owner_review"],
        },
        "policy_constraints": {
            **(dict(profile.get("policy_constraints", {})) if isinstance(profile.get("policy_constraints"), dict) else {}),
            "compatibility_mode": "legacy_department_seed",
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
            for row in normalized_skill_rows
        ],
        "tool_gates": tool_gates,
        "skill_catalog": {"skills": normalized_skill_rows},
        "tool_catalog": {"tools": tool_rows},
    }
    blueprint["tool_bindings"] = default_tool_bindings(blueprint["tool_catalog"]["tools"])
    blueprint["tool_readiness"] = default_tool_readiness(blueprint["tool_catalog"]["tools"])
    return blueprint, {"skills": normalized_skill_rows}


def _resolved_org_version_id(company_root: Path, org_version_id: str | None = None) -> str:
    if org_version_id and str(org_version_id).strip():
        return str(org_version_id).strip()
    active_version_payload = _read_json(company_root / "active-org-version.json") if (company_root / "active-org-version.json").exists() else {}
    return str(active_version_payload.get("org_version_id", "v1")).strip() or "v1"


def _skill_catalog_path(company_root: Path, org_version_id: str | None = None) -> Path:
    active_version_id = _resolved_org_version_id(company_root, org_version_id)
    native_catalog = company_root / "org-versions" / active_version_id / "skill-catalog.json"
    if native_catalog.exists():
        return native_catalog
    return company_root / "compatibility" / "skill-catalog.json"


def _tool_catalog_path(company_root: Path, org_version_id: str | None = None) -> Path:
    active_version_id = _resolved_org_version_id(company_root, org_version_id)
    native_catalog = company_root / "org-versions" / active_version_id / "tool-catalog.json"
    if native_catalog.exists():
        return native_catalog
    return native_catalog if org_version_id is not None else company_root / "compatibility" / "tool-catalog.json"


def _tool_gates_path(company_root: Path, org_version_id: str | None = None) -> Path:
    active_version_id = _resolved_org_version_id(company_root, org_version_id)
    native_gates = company_root / "org-versions" / active_version_id / "tool-gates.json"
    if native_gates.exists():
        return native_gates
    return native_gates if org_version_id is not None else company_root / "compatibility" / "tool-gates.json"


def _tool_bindings_path(company_root: Path, org_version_id: str | None = None) -> Path:
    active_version_id = _resolved_org_version_id(company_root, org_version_id)
    current_active_version_id = _resolved_org_version_id(company_root, None)
    runtime_bindings = company_root / "runtime" / "tool-bindings.json"
    native_bindings = company_root / "org-versions" / active_version_id / "tool-bindings.json"
    if org_version_id is None and runtime_bindings.exists():
        return runtime_bindings
    if native_bindings.exists():
        return native_bindings
    if org_version_id is not None and active_version_id == current_active_version_id and runtime_bindings.exists():
        return runtime_bindings
    return native_bindings if org_version_id is not None else runtime_bindings


def _tool_readiness_path(company_root: Path, org_version_id: str | None = None) -> Path:
    active_version_id = _resolved_org_version_id(company_root, org_version_id)
    current_active_version_id = _resolved_org_version_id(company_root, None)
    runtime_readiness = company_root / "runtime" / "tool-readiness.json"
    native_readiness = company_root / "org-versions" / active_version_id / "tool-readiness.json"
    if org_version_id is None and runtime_readiness.exists():
        return runtime_readiness
    if native_readiness.exists():
        return native_readiness
    if org_version_id is not None and active_version_id == current_active_version_id and runtime_readiness.exists():
        return runtime_readiness
    return native_readiness if org_version_id is not None else runtime_readiness


def _fallback_versioned_tool_runtime_rows(
    company_root: Path,
    *,
    tool_rows: list[dict[str, Any]],
    org_version_id: str,
    row_key: str,
) -> list[dict[str, Any]]:
    generated_rows: list[dict[str, Any]] = []
    payload_key = "binding" if row_key == "tool_bindings" else "readiness"
    for row in tool_rows:
        if not isinstance(row, dict):
            continue
        tool_id = str(row.get("id", "")).strip()
        if not tool_id:
            continue
        definition_path = _generated_tool_definition_path(company_root, tool_id, org_version_id)
        if not definition_path.exists():
            generated_rows = []
            break
        definition_payload = _read_json(definition_path)
        payload = definition_payload.get(payload_key, {}) if isinstance(definition_payload, dict) else {}
        if not isinstance(payload, dict):
            generated_rows = []
            break
        generated_rows.append(dict(payload))
    if generated_rows:
        return generated_rows

    blueprint_path = _blueprint_path(company_root, org_version_id)
    blueprint_payload = _read_json(blueprint_path) if blueprint_path.exists() else {}
    blueprint_rows = blueprint_payload.get(row_key, []) if isinstance(blueprint_payload, dict) else []
    if isinstance(blueprint_rows, list) and blueprint_rows:
        return [dict(row) for row in blueprint_rows if isinstance(row, dict)]
    if row_key == "tool_bindings":
        return default_tool_bindings(tool_rows)
    return default_tool_readiness(tool_rows)


def _fallback_versioned_tool_catalog(
    company_root: Path,
    *,
    org_version_id: str,
) -> dict[str, Any]:
    blueprint_path = _blueprint_path(company_root, org_version_id)
    blueprint_payload = _read_json(blueprint_path) if blueprint_path.exists() else {}
    blueprint_tool_catalog = blueprint_payload.get("tool_catalog", {}) if isinstance(blueprint_payload, dict) else {}
    blueprint_tool_rows = blueprint_tool_catalog.get("tools", []) if isinstance(blueprint_tool_catalog, dict) else []
    generated_rows: list[dict[str, Any]] = []
    for row in blueprint_tool_rows if isinstance(blueprint_tool_rows, list) else []:
        if not isinstance(row, dict):
            continue
        tool_id = str(row.get("id", "")).strip()
        if not tool_id:
            continue
        definition_path = _generated_tool_definition_path(company_root, tool_id, org_version_id)
        if not definition_path.exists():
            generated_rows = []
            break
        definition_payload = _read_json(definition_path)
        catalog_payload = definition_payload.get("catalog", {}) if isinstance(definition_payload, dict) else {}
        if not isinstance(catalog_payload, dict) or str(catalog_payload.get("id", "")).strip() != tool_id:
            generated_rows = []
            break
        generated_rows.append(dict(catalog_payload))
    if generated_rows:
        return {"tools": generated_rows}
    if isinstance(blueprint_tool_rows, list) and blueprint_tool_rows:
        return {"tools": [dict(row) for row in blueprint_tool_rows if isinstance(row, dict)]}
    return {"tools": []}


def _tool_runtime_payload(company_root: Path, org_version_id: str | None = None) -> dict[str, Any]:
    tool_catalog_path = _tool_catalog_path(company_root, org_version_id)
    tool_gates_path = _tool_gates_path(company_root, org_version_id)
    tool_catalog = _read_json(tool_catalog_path) if tool_catalog_path.exists() else (
        _fallback_versioned_tool_catalog(
            company_root,
            org_version_id=_resolved_org_version_id(company_root, org_version_id),
        ) if org_version_id is not None else {"tools": []}
    )
    tool_gates_payload = _read_json(tool_gates_path) if tool_gates_path.exists() else {"tool_gates": []}
    bindings_path = _tool_bindings_path(company_root, org_version_id)
    readiness_path = _tool_readiness_path(company_root, org_version_id)
    tool_rows = tool_catalog.get("tools", []) if isinstance(tool_catalog, dict) else []
    binding_payload = _read_json(bindings_path) if bindings_path.exists() else {
        "tool_bindings": _fallback_versioned_tool_runtime_rows(
            company_root,
            tool_rows=tool_rows if isinstance(tool_rows, list) else [],
            org_version_id=_resolved_org_version_id(company_root, org_version_id),
            row_key="tool_bindings",
        ) if org_version_id is not None else []
    }
    readiness_payload = _read_json(readiness_path) if readiness_path.exists() else {
        "tool_readiness": _fallback_versioned_tool_runtime_rows(
            company_root,
            tool_rows=tool_rows if isinstance(tool_rows, list) else [],
            org_version_id=_resolved_org_version_id(company_root, org_version_id),
            row_key="tool_readiness",
        ) if org_version_id is not None else []
    }
    tool_bindings = binding_payload.get("tool_bindings", [])
    tool_readiness = readiness_payload.get("tool_readiness", [])
    valid_tool_ids = {
        str(row.get("id", "")).strip()
        for row in tool_rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    if isinstance(tool_bindings, list):
        tool_bindings = [
            row for row in tool_bindings
            if isinstance(row, dict) and str(row.get("tool_id", "")).strip() in valid_tool_ids
        ]
    else:
        tool_bindings = []
    if isinstance(tool_readiness, list):
        tool_readiness = [
            row for row in tool_readiness
            if isinstance(row, dict) and str(row.get("tool_id", "")).strip() in valid_tool_ids
        ]
    else:
        tool_readiness = []
    return {
        "tool_catalog": tool_catalog,
        "tool_gates": tool_gates_payload.get("tool_gates", []),
        "tool_bindings": tool_bindings,
        "tool_readiness": tool_readiness,
        "tool_definitions": _load_generated_tool_definitions(
            company_root,
            tool_catalog=tool_catalog,
            binding_rows=tool_bindings if isinstance(tool_bindings, list) else [],
            readiness_rows=tool_readiness if isinstance(tool_readiness, list) else [],
            org_version_id=org_version_id,
        ),
    }


def _backfill_tooling_governance(
    *,
    blueprint: dict[str, Any],
    skills_cfg: dict[str, Any],
    tooling: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    from .company_builder import build_company_tool_gates, tool_policy_from_gate

    skill_rows = skills_cfg.get("skills", []) if isinstance(skills_cfg, dict) else []
    if not isinstance(skill_rows, list):
        skill_rows = []
    tool_catalog = tooling.get("tool_catalog", {}) if isinstance(tooling, dict) else {}
    tool_rows = tool_catalog.get("tools", []) if isinstance(tool_catalog, dict) else []
    if not isinstance(tool_rows, list):
        tool_rows = []
    blueprint_gate_rows = blueprint.get("tool_gates", []) if isinstance(blueprint.get("tool_gates", []), list) else []
    tooling_gate_rows = tooling.get("tool_gates", []) if isinstance(tooling.get("tool_gates", []), list) else []
    gate_rows = tooling_gate_rows or blueprint_gate_rows
    if not gate_rows and skill_rows and tool_rows:
        gate_rows = build_company_tool_gates(skill_rows, tool_rows)
    gate_by_skill = {
        str(row.get("skill_id", "")).strip(): row
        for row in gate_rows
        if isinstance(row, dict) and str(row.get("skill_id", "")).strip()
    }
    for row in skill_rows:
        if not isinstance(row, dict):
            continue
        gate_row = gate_by_skill.get(str(row.get("id", "")).strip(), {})
        if not str(row.get("tool_gate_id", "")).strip():
            row["tool_gate_id"] = str(gate_row.get("tool_gate_id", "")).strip()
        gate_policy = tool_policy_from_gate(gate_row)
        row_tool_policy = dict(row.get("tool_policy", {})) if isinstance(row.get("tool_policy"), dict) else {}
        row["tool_policy"] = {**gate_policy, **row_tool_policy} if gate_policy or row_tool_policy else {}
    if gate_rows and (not isinstance(blueprint.get("tool_gates"), list) or not blueprint.get("tool_gates")):
        blueprint["tool_gates"] = gate_rows
    if gate_rows and (not isinstance(tooling.get("tool_gates"), list) or not tooling.get("tool_gates")):
        tooling["tool_gates"] = gate_rows
    return blueprint, skills_cfg, tooling


def _blueprint_path(company_root: Path, org_version_id: str | None = None) -> Path:
    active_version_id = _resolved_org_version_id(company_root, org_version_id)
    native_blueprint = company_root / "org-versions" / active_version_id / "blueprint.json"
    if native_blueprint.exists():
        return native_blueprint
    return company_root / "blueprint.json"


def _runtime_departments(
    blueprint: dict[str, Any],
    skills_cfg: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    role_agents_by_department: dict[str, list[str]] = {}
    role_charters = blueprint.get("role_charters", [])
    if isinstance(role_charters, list):
        for charter in role_charters:
            if not isinstance(charter, dict):
                continue
            department_id = str(charter.get("department_id", "")).strip()
            role_id = str(charter.get("role_id", "")).strip()
            if department_id and role_id:
                role_agents_by_department.setdefault(department_id, []).append(role_id)

    skills_by_department: dict[str, list[str]] = {}
    referenced_agents_by_department: dict[str, list[str]] = {}
    referenced_agents: list[str] = []
    escalation_path: list[str] = []
    for skill in skills_cfg.get("skills", []):
        if not isinstance(skill, dict):
            continue
        department_id = str(skill.get("department", "")).strip()
        skill_id = str(skill.get("id", "")).strip()
        if department_id and skill_id:
            skills_by_department.setdefault(department_id, []).append(skill_id)
        for key in ("default_agents", "handoff_chain", "escalation_path"):
            raw_agents = skill.get(key, [])
            if not isinstance(raw_agents, list):
                continue
            normalized_agents = _stable_unique_strings(raw_agents)
            referenced_agents.extend(normalized_agents)
            if department_id:
                referenced_agents_by_department.setdefault(department_id, []).extend(normalized_agents)
            if key == "escalation_path":
                escalation_path.extend(normalized_agents)

    department_rows: list[dict[str, Any]] = []
    seen_department_ids: set[str] = set()
    org_graph = blueprint.get("org_graph", {})
    raw_departments = org_graph.get("departments", []) if isinstance(org_graph, dict) else []
    if isinstance(raw_departments, list):
        for row in raw_departments:
            if not isinstance(row, dict):
                continue
            department_id = str(row.get("department_id", row.get("id", ""))).strip()
            if not department_id:
                continue
            seen_department_ids.add(department_id)
            owner = str(row.get("owner", "")).strip()
            declared_agents = row.get("agents", [])
            if not isinstance(declared_agents, list):
                declared_agents = []
            agents = _stable_unique_strings(
                list(declared_agents)
                + role_agents_by_department.get(department_id, [])
                + referenced_agents_by_department.get(department_id, [])
            )
            if owner and owner not in agents:
                agents = _stable_unique_strings([owner] + agents)
            if not owner and agents:
                owner = agents[0]
            department_rows.append(
                {
                    "id": department_id,
                    "name": str(row.get("name", "")).strip() or _display_name(department_id),
                    "owner": owner,
                    "agents": agents,
                    "skills": skills_by_department.get(department_id, []),
                    "goals": [],
                    "interfaces": {},
                }
            )

    for department_id, skill_ids in skills_by_department.items():
        if department_id in seen_department_ids:
            continue
        agents = _stable_unique_strings(
            role_agents_by_department.get(department_id, [])
            + referenced_agents_by_department.get(department_id, [])
        )
        owner = agents[0] if agents else ""
        department_rows.append(
            {
                "id": department_id,
                "name": _display_name(department_id),
                "owner": owner,
                "agents": agents,
                "skills": skill_ids,
                "goals": [],
                "interfaces": {},
            }
        )

    if not department_rows:
        department_id = str(blueprint.get("source_department_id", "")).strip()
        agents = _stable_unique_strings(
            list(blueprint.get("agents", [])) if isinstance(blueprint.get("agents"), list) else []
        )
        owner = str(blueprint.get("owner", "")).strip()
        if owner and owner not in agents:
            agents = _stable_unique_strings([owner] + agents)
        department_rows = [
            {
                "id": department_id,
                "name": str(blueprint.get("company_name", "")).strip() or _display_name(department_id or "materialized-company"),
                "owner": owner,
                "agents": agents,
                "skills": skills_by_department.get(department_id, []),
                "goals": [],
                "interfaces": {},
            }
        ]

    all_agents = _stable_unique_strings(
        (list(blueprint.get("agents", [])) if isinstance(blueprint.get("agents"), list) else [])
        + [str(charter.get("role_id", "")).strip() for charter in role_charters if isinstance(charter, dict)]
        + [agent for row in department_rows for agent in row.get("agents", []) if isinstance(agent, str)]
        + referenced_agents
    )
    global_escalation = blueprint.get("decision_rights", {}).get("escalation_path", [])
    if not isinstance(global_escalation, list):
        global_escalation = []
    return department_rows, all_agents, _stable_unique_strings(list(global_escalation) + escalation_path)


def resolve_materialized_company_root(
    *,
    root: Path,
    company_id: str | None = None,
    company_root: Path | None = None,
) -> Path:
    if company_id and company_root:
        raise ValueError("Specify only one of company_id or company_root")
    if company_root is not None:
        candidate = path_from_user_input(company_root, root=root)
    elif company_id:
        candidate = root / DEFAULT_COMPANY_ROOT / ensure_safe_path_component(company_id, label="company_id")
    else:
        raise ValueError("A company_id or company_root is required")
    if not candidate.exists():
        raise ValueError(f"Materialized company root not found: {candidate}")
    return candidate.resolve()


def load_materialized_company_runtime_snapshot(
    company_root: Path,
    *,
    org_version_id: str | None = None,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    resolved_root = company_root.resolve()
    catalog_path = _skill_catalog_path(resolved_root, org_version_id)
    is_native_generated_runtime = catalog_path.parent.parent.name == "org-versions"
    instance = _read_json(resolved_root / "instance.json")
    if repo_root is not None and is_native_generated_runtime:
        validate_payload(repo_root, "instance", instance)
    blueprint = _read_json(_blueprint_path(resolved_root, org_version_id))
    skills_cfg = _read_json(catalog_path)
    tooling = _tool_runtime_payload(resolved_root, org_version_id)
    blueprint, skills_cfg, tooling = _backfill_tooling_governance(
        blueprint=blueprint,
        skills_cfg=skills_cfg,
        tooling=tooling,
    )
    if repo_root is not None and is_native_generated_runtime:
        validate_payload(repo_root, "blueprint", blueprint)
    departments, agents, escalation_path = _runtime_departments(blueprint, skills_cfg)

    company_cfg = {
        "company": {
            "name": blueprint.get("company_name", instance.get("company_name", "Materialized Company")),
            "mode": "instance-generated" if is_native_generated_runtime else "instance-compatibility",
            "company_id": instance.get("company_id"),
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
        "tooling": tooling,
    }
    return company_cfg, skills_cfg


def load_materialized_company_runtime(
    company_root: Path,
    *,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    return load_materialized_company_runtime_snapshot(
        company_root,
        repo_root=repo_root,
    )


def _snapshot_instance_definitions(
    *,
    root: Path,
    company_root: Path,
    blueprint: dict[str, Any],
) -> None:
    generated_definitions = {"agents": [], "skills": []}
    for agent_id in [str(item).strip() for item in blueprint.get("agents", []) if str(item).strip()]:
        source_path = root / "agent_runtime" / "agents" / f"{agent_id}.md"
        if not source_path.exists():
            continue
        body = source_path.read_text(encoding="utf-8").strip()
        generated_definitions["agents"].append({"agent_id": agent_id, "body": body})
        target_path = company_root / "generated" / "agents" / f"{agent_id}.md"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(body + "\n", encoding="utf-8")
    for skill_id in [str(item).strip() for item in blueprint.get("skills", []) if str(item).strip()]:
        source_path = root / "agent_runtime" / "skills" / skill_id / "SKILL.md"
        if not source_path.exists():
            continue
        body = source_path.read_text(encoding="utf-8").strip()
        generated_definitions["skills"].append({"skill_id": skill_id, "body": body})
        target_path = company_root / "generated" / "skills" / skill_id / "SKILL.md"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(body + "\n", encoding="utf-8")
    if generated_definitions["agents"] or generated_definitions["skills"]:
        blueprint["generated_definitions"] = generated_definitions


def materialize_legacy_department_instance(
    *,
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    department_id: str,
    company_id: str,
    output_root: Path | None = None,
) -> Path:
    company_id = ensure_safe_path_component(company_id, label="company_id")
    departments = [row for row in company_cfg.get("departments", []) if isinstance(row, dict)]
    department = next((row for row in departments if row.get("id") == department_id), None)
    if department is None:
        raise ValueError(f"Unknown department: {department_id}")

    seed_package = next(
        package for package in build_reference_seed_packages(root=root, company_cfg=company_cfg, skills_cfg=skills_cfg)
        if package["source_department_id"] == department_id
    )
    skill_rows = [
        row for row in skills_cfg.get("skills", [])
        if isinstance(row, dict) and row.get("department") == department_id
    ]

    company_root = (output_root or (root / DEFAULT_COMPANY_ROOT)) / company_id
    if company_root.exists():
        if not company_root.is_dir():
            raise ValueError(f"Instance root path already exists and is not a directory: {company_root.as_posix()}")
        if any(company_root.iterdir()):
            raise ValueError(f"Instance root already exists and is not empty: {company_root.as_posix()}")
    else:
        company_root.mkdir(parents=True, exist_ok=True)
    for rel_dir in INSTANCE_SKELETON_DIRS:
        (company_root / rel_dir).mkdir(parents=True, exist_ok=True)

    blueprint, normalized_skill_catalog = _legacy_seed_blueprint(
        company_id=company_id,
        company_cfg=company_cfg,
        department=department,
        department_id=department_id,
        skill_rows=skill_rows,
        seed_reference_id=seed_package["reference_id"],
    )
    created_at_utc = _utc_now_iso()
    metadata = {
        "company_id": company_id,
        "company_name": blueprint["company_name"],
        "selected_family": blueprint["selected_family"],
        "active_org_version_id": "v1",
        "lifecycle_state": "active",
        "compatibility_mode": "legacy_department_seed",
        "created_at_utc": created_at_utc,
        "source_department_id": department_id,
        "source_configs": ["org/company.yaml", "org/skills.yaml"],
        "instance_root": company_root.resolve().as_posix(),
    }
    legacy_mapping = {
        "department_id": department_id,
        "legacy_dispatch_mode": "repo-global demo",
        "instance_dispatch_mode": "instance-scoped compatibility adapter",
        "company_id": company_id,
    }
    active_org_version = {
        "org_version_id": "v1",
        "company_id": company_id,
        "selected_family": blueprint["selected_family"],
        "status": "active",
        "effective_at_utc": created_at_utc,
        "blueprint_snapshot": "org-versions/v1/blueprint.json",
    }
    lifecycle_payload = {
        "company_id": company_id,
        "status": "active",
        "created_at_utc": created_at_utc,
        "last_transition": "materialize_legacy_department_instance",
        "selected_family": blueprint["selected_family"],
        "legacy_seed_reference": seed_package["reference_id"],
        "active_org_version_id": "v1",
    }

    _snapshot_instance_definitions(
        root=root,
        company_root=company_root,
        blueprint=blueprint,
    )
    resolved_tool_catalog, resolved_tool_bindings, resolved_tool_readiness = materialize_tool_runtime(
        blueprint.get("tool_catalog", {}).get("tools", []),
        repo_root=root,
        company_root=company_root,
        validated_at_utc=created_at_utc,
    )
    validate_payload(root, "instance", metadata)
    validate_payload(root, "blueprint", blueprint)

    _write_json(company_root / "instance.json", metadata)
    _write_json(company_root / "blueprint.json", blueprint)
    _write_json(company_root / "active-org-version.json", active_org_version)
    _write_json(company_root / "lifecycle.json", lifecycle_payload)
    _write_json(company_root / "compatibility" / "legacy-department.json", legacy_mapping)
    _write_json(company_root / "compatibility" / "reference-seed.json", seed_package)
    _write_json(company_root / "compatibility" / "skill-catalog.json", normalized_skill_catalog)
    _write_json(company_root / "compatibility" / "tool-catalog.json", {"tools": resolved_tool_catalog})
    _write_json(company_root / "compatibility" / "tool-gates.json", {"tool_gates": blueprint.get("tool_gates", [])})
    _write_json(company_root / "org-versions" / "v1" / "blueprint.json", blueprint)
    _write_json(company_root / "org-versions" / "v1" / "tool-catalog.json", {"tools": resolved_tool_catalog})
    _write_json(company_root / "org-versions" / "v1" / "tool-gates.json", {"tool_gates": blueprint.get("tool_gates", [])})
    _write_json(company_root / "org-versions" / "v1" / "tool-bindings.json", {"tool_bindings": resolved_tool_bindings})
    _write_json(company_root / "org-versions" / "v1" / "tool-readiness.json", {"tool_readiness": resolved_tool_readiness})
    _write_json(company_root / "runtime" / "tool-bindings.json", {"tool_bindings": resolved_tool_bindings})
    _write_json(company_root / "runtime" / "tool-readiness.json", {"tool_readiness": resolved_tool_readiness})
    _write_generated_tool_definition_files(
        company_root,
        tool_rows=resolved_tool_catalog,
        binding_rows=resolved_tool_bindings,
        readiness_rows=resolved_tool_readiness,
        org_version_id="v1",
    )
    return company_root


def verify_materialized_instances(instance_roots: list[Path]) -> dict[str, Any]:
    normalized = [path.resolve() for path in instance_roots]
    unique_roots = len({str(path) for path in normalized}) == len(normalized)
    required_dirs_present = all(
        all((root / rel_dir).exists() for rel_dir in INSTANCE_SKELETON_DIRS)
        for root in normalized
    )
    return {
        "instance_count": len(normalized),
        "unique_roots": unique_roots,
        "required_dirs_present": required_dirs_present,
        "roots": [path.as_posix() for path in normalized],
    }
