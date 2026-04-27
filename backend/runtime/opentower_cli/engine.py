from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .collaboration_kernel import KernelContext, record_dispatch
from .runtime_layout import RuntimeLayout, repo_runtime_layout
from .skill_catalog import list_skill_rows, require_skill_config
from .tool_registry import build_tool_registry
from .tool_resolver import resolve_tooling


@dataclass
class DispatchResult:
    run_id: str
    department: str
    skill_id: str
    objective: str
    phase: str
    agents: list[str]
    handoff_chain: list[str]
    escalation_path: list[str]
    acceptance_checks: list[str]
    selected_family: str
    operating_loops: list[str]
    loop_id: str
    stage_id: str
    cycle_id: str
    stage_required_artifacts: list[str]
    stage_required_reviews: list[str]
    log_file: Path


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _dispatch_stage_metadata(*, company_cfg: dict[str, Any], department: str, skill: dict[str, Any], run_id: str) -> dict[str, Any]:
    skill_selected_family = str(skill.get("selected_family", "")).strip()
    company_family = str(company_cfg.get("company", {}).get("family", "")).strip()
    selected_family = skill_selected_family or company_family
    operating_loops = _string_list(skill.get("operating_loops"))
    loop_id = str(skill.get("loop_id", "")).strip()
    stage_id = str(skill.get("stage_id", "")).strip()
    stage_required_artifacts = _string_list(skill.get("stage_required_artifacts"))
    stage_required_reviews = _string_list(skill.get("stage_required_reviews"))
    has_skill_binding = any(
        (
            skill_selected_family,
            operating_loops,
            loop_id,
            stage_id,
            stage_required_artifacts,
            stage_required_reviews,
        )
    )

    if has_skill_binding:
        if not selected_family:
            raise ValueError(f"Skill '{skill.get('id')}' missing selected_family metadata")
        if company_family and company_family != selected_family:
            raise ValueError(
                f"Skill '{skill.get('id')}' selected_family '{selected_family}' does not match company family '{company_family}'"
            )
        if not operating_loops:
            raise ValueError(f"Skill '{skill.get('id')}' missing operating_loops metadata")
        if not stage_id:
            raise ValueError(f"Skill '{skill.get('id')}' missing stage_id metadata")
        if stage_id not in operating_loops:
            raise ValueError(
                f"Skill '{skill.get('id')}' stage_id '{stage_id}' does not belong to selected family loop {operating_loops}"
            )
        if not loop_id:
            raise ValueError(f"Skill '{skill.get('id')}' missing loop_id metadata")
        cycle_id = f"{loop_id}:{stage_id}:{run_id}"
    else:
        selected_family = ""
        stage_id = str(skill.get("phase", "")).strip() or "dispatch"
        loop_id = f"{department}:{stage_id}"
        operating_loops = [stage_id]
        cycle_id = f"{loop_id}:{run_id}"

    return {
        "selected_family": selected_family,
        "operating_loops": operating_loops,
        "loop_id": loop_id,
        "stage_id": stage_id,
        "cycle_id": cycle_id,
        "stage_required_artifacts": stage_required_artifacts,
        "stage_required_reviews": stage_required_reviews,
    }


def _dispatch_tool_context(*, company_cfg: dict[str, Any], selected_family: str, skill: dict[str, Any]) -> dict[str, Any]:
    tooling = company_cfg.get("tooling", {})
    tool_policy = skill.get("tool_policy", {}) if isinstance(skill.get("tool_policy", {}), dict) else {}
    required_tool_ids = _string_list(tool_policy.get("required_tool_ids") or tool_policy.get("required_tools"))
    required_capabilities = _string_list(
        tool_policy.get("required_tool_capabilities") or tool_policy.get("required_capabilities")
    )
    if not isinstance(tooling, dict):
        return {
            "selected_tools": [],
            "ready_tools": [],
            "degraded_tools": [],
            "missing_tools": [],
            "tool_rows": [],
            "tool_gate_id": str(skill.get("tool_gate_id", "")).strip(),
            "tool_policy": tool_policy,
            "required_tool_ids": required_tool_ids,
            "required_capabilities": required_capabilities,
        }
    registry_rows = build_tool_registry(company_cfg, selected_family=selected_family)
    resolution = resolve_tooling(
        selected_family=selected_family,
        policy_inputs=skill,
        registry_rows=registry_rows,
    )
    registry_by_tool = {
        str(row.get("tool_id", "")).strip(): row
        for row in registry_rows
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    selected_tool_ids = list(
        dict.fromkeys(
            [
                *[
                    str(item).strip()
                    for item in resolution.get("allowed_tool_ids", [])
                    if str(item).strip()
                ],
                *[
                    str(item).strip()
                    for item in resolution.get("degraded_tool_ids", [])
                    if str(item).strip()
                ],
            ]
        )
    )
    missing_tools: list[str] = []
    for blocked_row in resolution.get("blocked_tools", []):
        if not isinstance(blocked_row, dict):
            continue
        tool_id = str(blocked_row.get("tool_id", "")).strip()
        reasons = _string_list(blocked_row.get("reasons"))
        if (
            not tool_id
            or tool_id in selected_tool_ids
            or "filtered_by_allowed_tool_ids" in reasons
            or "filtered_by_allowed_capabilities" in reasons
            or "prohibited_tool_id" in reasons
            or any(reason.startswith("prohibited_capability:") for reason in reasons)
        ):
            continue
        missing_tools.append(tool_id)
    row_ids = list(dict.fromkeys([*selected_tool_ids, *missing_tools]))
    rows: list[dict[str, Any]] = []
    for tool_id in row_ids:
        source = registry_by_tool.get(tool_id, {})
        if not source:
            continue
        rows.append(
            {
                "tool_id": tool_id,
                "source_id": source.get("source_id", source.get("source_tool_id")),
                "kind": str(source.get("kind", "")).strip(),
                "summary": str(source.get("summary", "")).strip(),
                "capabilities": _string_list(source.get("capabilities")),
                "strategy": str(source.get("strategy", "")).strip(),
                "source_type": str(source.get("source_type", "")).strip(),
                "binding_state": str(source.get("binding_state", "")).strip(),
                "binding_target": str(source.get("binding_target", "")).strip(),
                "readiness": str(source.get("readiness", "")).strip(),
                "validation_status": str(source.get("validation_status", "")).strip(),
                "missing_requirements": _string_list(source.get("missing_requirements")),
            }
        )
    return {
        "selected_tools": [row["tool_id"] for row in rows],
        "ready_tools": [
            str(item).strip()
            for item in resolution.get("ready_tool_ids", [])
            if str(item).strip()
        ],
        "degraded_tools": [
            str(item).strip()
            for item in resolution.get("degraded_tool_ids", [])
            if str(item).strip()
        ],
        "missing_tools": missing_tools,
        "tool_rows": rows,
        "tool_gate_id": str(skill.get("tool_gate_id", "")).strip(),
        "tool_policy": tool_policy,
        "required_tool_ids": required_tool_ids,
        "required_capabilities": required_capabilities,
    }


def format_hierarchy(company_cfg: dict[str, Any]) -> str:
    lines: list[str] = []
    company = company_cfg.get("company", {})
    lines.append(f"Company: {company.get('name', 'Unknown')}")
    lines.append(f"Mode: {company.get('mode', 'unknown')}")
    for layer in company_cfg.get("layers", []):
        lines.append(f"- {layer.get('name', 'Layer')} [{layer.get('id', '-')}]")
        for agent in layer.get("agents", []):
            lines.append(f"  * {agent}")
    return "\n".join(lines)


def list_agents(company_cfg: dict[str, Any], department: str | None = None) -> list[str]:
    if not department:
        out: list[str] = []
        for layer in company_cfg.get("layers", []):
            out.extend(layer.get("agents", []))
        return out

    departments = company_cfg.get("departments", [])
    target = next((d for d in departments if d.get("id") == department), None)
    if not target:
        raise ValueError(f"Unknown department: {department}")

    output = list(target.get("agents", []))
    if not output and target.get("owner"):
        output = [target["owner"]]
    return output


def list_skills(skills_cfg: dict[str, Any], department: str | None = None) -> list[dict[str, Any]]:
    return list_skill_rows(skills_cfg, department=department)


def list_workflows(
    skills_cfg: dict[str, Any],
    department: str,
    phase: str | None = None,
) -> list[dict[str, Any]]:
    return list_skill_rows(skills_cfg, department=department, phase=phase)


def dispatch(
    *,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    department: str,
    skill_id: str,
    objective: str,
    root: Path,
    runtime_layout: RuntimeLayout | None = None,
    kernel_ctx: KernelContext | None = None,
) -> DispatchResult:
    department_ids = {d.get("id") for d in company_cfg.get("departments", [])}
    if department not in department_ids:
        raise ValueError(f"Unknown department: {department}")

    skill = require_skill_config(skills_cfg, skill_id=skill_id)
    if skill.get("department") != department:
        raise ValueError(f"Skill '{skill_id}' does not belong to department '{department}'")

    required_keys = ["phase", "default_agents", "handoff_chain", "escalation_path", "acceptance_checks", "output"]
    missing = [key for key in required_keys if key not in skill or not skill.get(key)]
    if missing:
        raise ValueError(f"Skill '{skill_id}' missing required metadata: {', '.join(missing)}")

    now = _utc_now()
    run_id = f"run-{now.strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:6]}"
    layout = runtime_layout or repo_runtime_layout(root)
    layout.ensure_dirs()
    log_file = layout.log_file(run_id)
    dispatch_stage = _dispatch_stage_metadata(
        company_cfg=company_cfg,
        department=department,
        skill=skill,
        run_id=run_id,
    )
    tool_context = _dispatch_tool_context(
        company_cfg=company_cfg,
        selected_family=dispatch_stage["selected_family"],
        skill=skill,
    )

    payload = {
        "run_id": run_id,
        "timestamp_utc": now.isoformat(),
        "department": department,
        "skill_id": skill_id,
        "skill_command": skill.get("command"),
        "phase": skill.get("phase"),
        "objective": objective,
        "assigned_agents": skill.get("default_agents", []),
        "handoff_chain": skill.get("handoff_chain", []),
        "escalation_path": skill.get("escalation_path", []),
        "acceptance_checks": skill.get("acceptance_checks", []),
        "expected_output": skill.get("output", []),
        "selected_family": dispatch_stage["selected_family"],
        "operating_loops": dispatch_stage["operating_loops"],
        "loop_id": dispatch_stage["loop_id"],
        "stage_id": dispatch_stage["stage_id"],
        "cycle_id": dispatch_stage["cycle_id"],
        "stage_required_artifacts": dispatch_stage["stage_required_artifacts"],
        "stage_required_reviews": dispatch_stage["stage_required_reviews"],
        "tool_context": tool_context,
        "runtime_context": layout.describe(),
    }
    log_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    active_file = layout.active_file
    active_file.write_text(
        "\n".join(
            [
                "# Active Session",
                "",
                f"- run_id: {run_id}",
                f"- department: {department}",
                f"- skill: {skill_id}",
                f"- phase: {skill.get('phase')}",
                f"- selected_family: {dispatch_stage['selected_family'] or '-'}",
                f"- loop_id: {dispatch_stage['loop_id']}",
                f"- stage_id: {dispatch_stage['stage_id']}",
                f"- cycle_id: {dispatch_stage['cycle_id']}",
                f"- objective: {objective}",
                f"- stage_required_artifacts: {', '.join(dispatch_stage['stage_required_artifacts'])}",
                f"- stage_required_reviews: {', '.join(dispatch_stage['stage_required_reviews'])}",
                f"- selected_tools: {', '.join(tool_context['selected_tools'])}",
                f"- ready_tools: {', '.join(tool_context['ready_tools'])}",
                f"- degraded_tools: {', '.join(tool_context['degraded_tools'])}",
                f"- missing_tools: {', '.join(tool_context['missing_tools'])}",
                f"- tool_gate_id: {tool_context['tool_gate_id'] or '-'}",
                f"- required_tool_ids: {', '.join(tool_context['required_tool_ids'])}",
                f"- required_capabilities: {', '.join(tool_context['required_capabilities'])}",
                f"- handoff_chain: {', '.join(skill.get('handoff_chain', []))}",
                f"- escalation_path: {', '.join(skill.get('escalation_path', []))}",
                f"- acceptance_checks: {', '.join(skill.get('acceptance_checks', []))}",
                f"- runtime_mode: {layout.mode}",
                f"- runtime_root: {layout.root.as_posix()}",
                f"- log_file: {log_file.as_posix()}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    record_dispatch(
        layout=layout,
        company_cfg=company_cfg,
        department=department,
        skill_cfg=skill,
        run_id=run_id,
        objective=objective,
        log_file=log_file,
        cycle_id=dispatch_stage["cycle_id"],
        ctx=kernel_ctx,
    )

    return DispatchResult(
        run_id=run_id,
        department=department,
        skill_id=skill_id,
        objective=objective,
        phase=str(skill.get("phase")),
        agents=list(skill.get("default_agents", [])),
        handoff_chain=list(skill.get("handoff_chain", [])),
        escalation_path=list(skill.get("escalation_path", [])),
        acceptance_checks=list(skill.get("acceptance_checks", [])),
        selected_family=dispatch_stage["selected_family"],
        operating_loops=dispatch_stage["operating_loops"],
        loop_id=dispatch_stage["loop_id"],
        stage_id=dispatch_stage["stage_id"],
        cycle_id=dispatch_stage["cycle_id"],
        stage_required_artifacts=dispatch_stage["stage_required_artifacts"],
        stage_required_reviews=dispatch_stage["stage_required_reviews"],
        log_file=log_file,
    )
