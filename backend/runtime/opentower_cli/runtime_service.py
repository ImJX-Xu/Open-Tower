from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .collaboration_kernel import (
    annotate_run_incidents_with_resolution,
    attach_run_lineage,
    build_tooling_remediation_candidates,
    create_replay_lineage,
    create_resume_lineage,
    hydrate_run_from_checkpoint,
    list_reorg_proposals,
    load_or_init_kernel,
    PerformanceFilters,
)
from .config_loader import load_company_config, load_skills_catalog, validate_repository_integrity
from .engine import DispatchResult, dispatch
from .operator_contract import ensure_company_operator_config
from .migration_adapter import (
    load_materialized_company_runtime,
    load_materialized_company_runtime_snapshot,
    resolve_materialized_company_root,
)
from .runtime_layout import instance_runtime_layout
from .skill_catalog import require_skill_config
from .tool_registry import build_tool_registry
from .tool_resolver import resolve_tooling
from .workflow_executor import WorkflowExecutionResult, execute_workflow


@dataclass(frozen=True)
class RuntimeBundle:
    company_cfg: dict[str, Any]
    skills_cfg: dict[str, Any]
    runtime_root: Path | None = None
    tooling: dict[str, Any] | None = None


@dataclass(frozen=True)
class DispatchExecutionBundle:
    runtime: RuntimeBundle
    dispatch_result: DispatchResult
    execution_result: WorkflowExecutionResult | None = None
    runtime_layout: Any | None = None
    kernel_ctx: Any | None = None


def _stable_unique_strings(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        text = str(value).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        ordered.append(text)
    return ordered


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return _stable_unique_strings(value)


def _skill_by_id(skills_cfg: dict[str, Any], *, skill_id: str) -> dict[str, Any]:
    matches = [
        row
        for row in skills_cfg.get("skills", [])
        if isinstance(row, dict) and str(row.get("id", "")).strip() == skill_id
    ]
    if not matches:
        raise ValueError(f"Unknown skill '{skill_id}'")
    if len(matches) > 1:
        raise ValueError(f"Skill id '{skill_id}' is ambiguous across departments")
    return matches[0]


def _tooling_payload(runtime: RuntimeBundle) -> dict[str, Any]:
    if isinstance(runtime.tooling, dict):
        return runtime.tooling
    company_tooling = runtime.company_cfg.get("tooling", {}) if isinstance(runtime.company_cfg, dict) else {}
    return company_tooling if isinstance(company_tooling, dict) else {}


def _tool_row_identity(row: dict[str, Any]) -> tuple[str, str]:
    catalog = row.get("catalog", {}) if isinstance(row.get("catalog", {}), dict) else {}
    row_tool_id = str(row.get("id", row.get("tool_id", catalog.get("id", "")))).strip()
    row_family = str(row.get("selected_family", catalog.get("selected_family", ""))).strip()
    return row_tool_id, row_family


def _filter_tool_rows(
    rows: Any,
    *,
    allowed_ids: set[str],
    allowed_ids_specified: bool,
    selected_family: str,
    tool_id: str | None,
) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []
    selected_tool_id = str(tool_id or "").strip()
    matching_allowed_ids = {
        row_tool_id
        for row in rows
        if isinstance(row, dict)
        for row_tool_id, row_family in [_tool_row_identity(row)]
        if row_tool_id and (not selected_family or not row_family or row_family == selected_family) and row_tool_id in allowed_ids
    }
    apply_allowed_id_filter = allowed_ids_specified and (not allowed_ids or bool(matching_allowed_ids))
    filtered: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_tool_id, row_family = _tool_row_identity(row)
        if selected_family and row_family and row_family != selected_family:
            continue
        if apply_allowed_id_filter and row_tool_id and row_tool_id not in allowed_ids and row_tool_id != selected_tool_id:
            continue
        if selected_tool_id and row_tool_id != selected_tool_id:
            continue
        filtered.append(row)
    return filtered


def inspect_tooling(
    *,
    root: Path,
    runtime: RuntimeBundle | None = None,
    company_id: str | None = None,
    company_root: str | None = None,
    skill_id: str | None = None,
    tool_id: str | None = None,
    include_definitions: bool = False,
) -> dict[str, Any]:
    loaded_runtime = runtime or load_runtime_bundle(
        root=root,
        company_id=company_id,
        company_root=company_root,
    )
    company_cfg = loaded_runtime.company_cfg
    skills_cfg = loaded_runtime.skills_cfg
    tooling = _tooling_payload(loaded_runtime)
    company = company_cfg.get("company", {}) if isinstance(company_cfg.get("company", {}), dict) else {}
    selected_skill_id = str(skill_id or "").strip()
    selected_skill = _skill_by_id(skills_cfg, skill_id=selected_skill_id) if selected_skill_id else None
    selected_family = (
        str((selected_skill or {}).get("selected_family", "")).strip()
        or str(company.get("family", "")).strip()
    )
    tool_policy = (
        dict(selected_skill.get("tool_policy", {}))
        if isinstance(selected_skill, dict) and isinstance(selected_skill.get("tool_policy", {}), dict)
        else {}
    )
    selected_gate_id = str((selected_skill or {}).get("tool_gate_id", "")).strip()
    tool_gates = tooling.get("tool_gates", [])
    selected_tool_gate = next(
        (
            row
            for row in (tool_gates if isinstance(tool_gates, list) else [])
            if isinstance(row, dict)
            and (
                (selected_gate_id and str(row.get("tool_gate_id", "")).strip() == selected_gate_id)
                or (
                    selected_skill_id
                    and str(row.get("skill_id", "")).strip() == selected_skill_id
                )
            )
        ),
        None,
    )
    if not tool_policy and isinstance(selected_tool_gate, dict):
        tool_policy = {
            "execution_mode": str(selected_tool_gate.get("execution_mode", "")).strip() or "best_effort",
            "allow_degraded_tools": bool(selected_tool_gate.get("allow_degraded_tools", False)),
            "allowed_tool_ids": _string_list(selected_tool_gate.get("allowed_tool_ids")),
            "required_tool_ids": _string_list(selected_tool_gate.get("required_tool_ids")),
            "prohibited_tool_ids": _string_list(selected_tool_gate.get("prohibited_tool_ids")),
            "required_tool_capabilities": _string_list(selected_tool_gate.get("required_capabilities")),
            "prohibited_tool_capabilities": _string_list(selected_tool_gate.get("prohibited_capabilities")),
        }

    allowed_ids_specified = bool(tool_policy) and any(key in tool_policy for key in ("allowed_tool_ids", "allowed_tools"))
    allowed_ids = set(_string_list(tool_policy.get("allowed_tool_ids") or tool_policy.get("allowed_tools")))
    raw_registry_rows = build_tool_registry(company_cfg, selected_family=selected_family)
    selected_tool_id = str(tool_id or "").strip()
    family_registry_rows = _filter_tool_rows(
        raw_registry_rows,
        allowed_ids=set(),
        allowed_ids_specified=False,
        selected_family=selected_family,
        tool_id=None,
    )
    registry_rows = _filter_tool_rows(
        raw_registry_rows,
        allowed_ids=allowed_ids,
        allowed_ids_specified=allowed_ids_specified,
        selected_family=selected_family,
        tool_id=selected_tool_id or None,
    )
    resolution_registry_rows = (
        family_registry_rows
        if allowed_ids_specified and not allowed_ids and not selected_tool_id
        else registry_rows
    )
    resolution_preview = resolve_tooling(
        selected_family=selected_family,
        policy_inputs={"tool_policy": tool_policy} if tool_policy else {},
        registry_rows=resolution_registry_rows,
    )
    family_resolution_preview = resolve_tooling(
        selected_family=selected_family,
        policy_inputs={"tool_policy": tool_policy} if tool_policy else {},
        registry_rows=family_registry_rows,
    )
    filtered_catalog = _filter_tool_rows(
        tooling.get("tool_catalog", {}).get("tools", []),
        allowed_ids=allowed_ids,
        allowed_ids_specified=allowed_ids_specified,
        selected_family=selected_family,
        tool_id=selected_tool_id or None,
    )
    filtered_bindings = _filter_tool_rows(
        tooling.get("tool_bindings", []),
        allowed_ids=allowed_ids,
        allowed_ids_specified=allowed_ids_specified,
        selected_family=selected_family,
        tool_id=selected_tool_id or None,
    )
    filtered_readiness = _filter_tool_rows(
        tooling.get("tool_readiness", []),
        allowed_ids=allowed_ids,
        allowed_ids_specified=allowed_ids_specified,
        selected_family=selected_family,
        tool_id=selected_tool_id or None,
    )
    filtered_gates = _filter_tool_rows(
        tool_gates,
        allowed_ids=set(),
        allowed_ids_specified=False,
        selected_family=selected_family,
        tool_id=None,
    )
    if selected_skill_id:
        filtered_gates = [
            row for row in filtered_gates
            if str(row.get("skill_id", "")).strip() == selected_skill_id
        ]
    filtered_definitions = _filter_tool_rows(
        tooling.get("tool_definitions", []),
        allowed_ids=allowed_ids,
        allowed_ids_specified=allowed_ids_specified,
        selected_family=selected_family,
        tool_id=selected_tool_id or None,
    )
    return {
        "company_id": str(company.get("company_id", company.get("id", ""))).strip() or str(company_id or "").strip(),
        "company_name": str(company.get("name", "")).strip(),
        "runtime_root": loaded_runtime.runtime_root.resolve().as_posix() if loaded_runtime.runtime_root is not None else None,
        "selected_family": selected_family,
        "skill": selected_skill,
        "tool_policy": tool_policy,
        "tool_gate": selected_tool_gate,
        "tool_catalog": {"tools": filtered_catalog},
        "tool_gates": filtered_gates,
        "tool_bindings": filtered_bindings,
        "tool_readiness": filtered_readiness,
        "tool_definitions": filtered_definitions if include_definitions else [],
        "registry_rows": registry_rows,
        "family_registry_rows": family_registry_rows,
        "resolution_preview": resolution_preview,
        "family_resolution_preview": family_resolution_preview,
    }


def inspect_tooling_remediation(
    *,
    root: Path,
    actor: str,
    runtime: RuntimeBundle | None = None,
    company_id: str | None = None,
    company_root: str | None = None,
    scope_type: str = "company",
    scope_id: str | None = None,
    skill_id: str | None = None,
    candidate_type: str | None = None,
    include_proposals: bool = True,
) -> dict[str, Any]:
    loaded_runtime = runtime or load_runtime_bundle(
        root=root,
        company_id=company_id,
        company_root=company_root,
    )
    if loaded_runtime.runtime_root is None:
        raise ValueError("Tooling remediation inspection requires a materialized company runtime.")
    selected_skill_id = str(skill_id or "").strip()
    selected_scope_type = str(scope_type or "").strip() or "company"
    resolved_scope_id = str(scope_id or "").strip()
    if selected_scope_type == "skill":
        if not resolved_scope_id and not selected_skill_id:
            raise ValueError("Skill-scoped tooling remediation inspection requires skill_id or scope_id.")
        if resolved_scope_id and selected_skill_id and resolved_scope_id != selected_skill_id:
            raise ValueError("Skill-scoped tooling remediation inspection requires matching scope_id and skill_id.")
        if not resolved_scope_id:
            resolved_scope_id = selected_skill_id
        if not selected_skill_id:
            selected_skill_id = resolved_scope_id
    filters = PerformanceFilters(skill_id=selected_skill_id or None)
    company_cfg = loaded_runtime.company_cfg
    company = company_cfg.get("company", {}) if isinstance(company_cfg.get("company", {}), dict) else {}
    tooling_payload = inspect_tooling(
        root=root,
        runtime=loaded_runtime,
        skill_id=selected_skill_id or None,
    )
    ctx = load_or_init_kernel(instance_runtime_layout(loaded_runtime.runtime_root), company_cfg)
    remediation_candidates = build_tooling_remediation_candidates(
        ctx,
        actor=actor,
        scope_type=selected_scope_type,
        scope_id=resolved_scope_id or None,
        filters=filters,
    )
    selected_candidate_type = str(candidate_type or "").strip()
    if selected_candidate_type:
        remediation_candidates = [
            row
            for row in remediation_candidates
            if isinstance(row, dict)
            and str(row.get("data", {}).get("candidate_type", "")).strip() == selected_candidate_type
        ]
    effective_scope_id = resolved_scope_id or next(
        (
            str(row.get("data", {}).get("scope_id", "")).strip()
            for row in remediation_candidates
            if isinstance(row, dict)
            and isinstance(row.get("data", {}), dict)
            and str(row.get("data", {}).get("scope_id", "")).strip()
        ),
        "",
    )
    candidate_record_ids = {
        str(row.get("record_id", "")).strip()
        for row in remediation_candidates
        if isinstance(row, dict) and str(row.get("record_id", "")).strip()
    }
    related_reorg_proposals = []
    if include_proposals and candidate_record_ids:
        related_reorg_proposals = [
            row
            for row in list_reorg_proposals(ctx)
            if isinstance(row, dict)
            and candidate_record_ids.intersection(
                set(
                    _string_list(
                        row.get("ledger_evidence", {}).get("tooling_recommendation_ids")
                        if isinstance(row.get("ledger_evidence", {}), dict)
                        else []
                    )
                )
            )
        ]
    return {
        "company_id": str(company.get("company_id", company.get("id", ""))).strip() or str(company_id or "").strip(),
        "company_name": str(company.get("name", "")).strip(),
        "runtime_root": loaded_runtime.runtime_root.resolve().as_posix(),
        "actor": actor,
        "scope_type": selected_scope_type,
        "scope_id": effective_scope_id or None,
        "filters": {
            "skill_id": selected_skill_id or None,
        },
        "tooling": tooling_payload,
        "remediation_candidates": remediation_candidates,
        "related_reorg_proposals": related_reorg_proposals,
    }


def skill_config(skills_cfg: dict[str, Any], *, department: str, skill_id: str) -> dict[str, Any]:
    return require_skill_config(skills_cfg, department=department, skill_id=skill_id)


def load_repo_configs(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    company = ensure_company_operator_config(load_company_config(root))
    skills_cfg = load_skills_catalog(root)
    validate_repository_integrity(root, company, skills_cfg)
    return company, skills_cfg


def load_dispatch_runtime(
    *,
    root: Path,
    company_id: str | None,
    company_root: str | None,
) -> tuple[dict[str, Any], dict[str, Any], Path]:
    resolved_root = resolve_materialized_company_root(
        root=root,
        company_id=company_id,
        company_root=Path(company_root) if company_root else None,
    )
    company_cfg, skills_cfg = load_materialized_company_runtime(resolved_root, repo_root=root)
    company_cfg = ensure_company_operator_config(company_cfg)
    validate_repository_integrity(
        root,
        company_cfg,
        skills_cfg,
        extra_definition_roots=[resolved_root / "generated"],
        enforce_department_minimums=False,
    )
    return company_cfg, skills_cfg, resolved_root


def load_runtime_bundle(
    *,
    root: Path,
    company_id: str | None = None,
    company_root: str | None = None,
) -> RuntimeBundle:
    if company_id or company_root:
        company_cfg, skills_cfg, runtime_root = load_dispatch_runtime(
            root=root,
            company_id=company_id,
            company_root=company_root,
        )
        return RuntimeBundle(
            company_cfg=company_cfg,
            skills_cfg=skills_cfg,
            runtime_root=runtime_root,
            tooling=company_cfg.get("tooling") if isinstance(company_cfg.get("tooling"), dict) else None,
        )

    company_cfg, skills_cfg = load_repo_configs(root)
    return RuntimeBundle(
        company_cfg=company_cfg,
        skills_cfg=skills_cfg,
        runtime_root=None,
        tooling=company_cfg.get("tooling") if isinstance(company_cfg.get("tooling"), dict) else None,
    )


def dispatch_and_maybe_execute(
    *,
    root: Path,
    department: str,
    skill_id: str,
    objective: str,
    runtime: RuntimeBundle | None = None,
    company_id: str | None = None,
    company_root: str | None = None,
    execute: bool = False,
    max_tokens: int = 1400,
    temperature: float = 0.2,
    progress_callback: Any | None = None,
    dispatch_impl: Any | None = None,
    execute_workflow_impl: Any | None = None,
    kernel_loader: Any | None = None,
) -> DispatchExecutionBundle:
    dispatch_fn = dispatch_impl or dispatch
    execute_fn = execute_workflow_impl or execute_workflow
    kernel_loader_fn = kernel_loader or load_or_init_kernel
    loaded_runtime = runtime or load_runtime_bundle(
        root=root,
        company_id=company_id,
        company_root=company_root,
    )
    runtime_layout = instance_runtime_layout(loaded_runtime.runtime_root) if loaded_runtime.runtime_root is not None else None
    kernel_ctx = kernel_loader_fn(runtime_layout, loaded_runtime.company_cfg) if runtime_layout is not None else None

    dispatch_result = dispatch_fn(
        company_cfg=loaded_runtime.company_cfg,
        skills_cfg=loaded_runtime.skills_cfg,
        department=department,
        skill_id=skill_id,
        objective=objective,
        root=root,
        runtime_layout=runtime_layout,
        kernel_ctx=kernel_ctx,
    )

    execution_result = None
    if execute:
        execution_result = execute_fn(
            repo_root=root,
            company_cfg=loaded_runtime.company_cfg,
            skill_cfg=skill_config(loaded_runtime.skills_cfg, department=department, skill_id=skill_id),
            department=department,
            objective=objective,
            run_id=dispatch_result.run_id,
            max_tokens=max_tokens,
            temperature=temperature,
            runtime_layout=runtime_layout,
            kernel_ctx=kernel_ctx,
            progress_callback=progress_callback,
        )

    return DispatchExecutionBundle(
        runtime=loaded_runtime,
        dispatch_result=dispatch_result,
        execution_result=execution_result,
        runtime_layout=runtime_layout,
        kernel_ctx=kernel_ctx,
    )


def checkpoint_dispatch_context(checkpoint_record: dict[str, Any]) -> tuple[str, str, str, str]:
    checkpoint_data = checkpoint_record.get("data", {})
    if not isinstance(checkpoint_data, dict):
        checkpoint_data = {}
    dispatch_context = checkpoint_data.get("dispatch_context", {})
    if not isinstance(dispatch_context, dict):
        dispatch_context = {}
    department = str(dispatch_context.get("department", "")).strip()
    skill_id = str(dispatch_context.get("skill_id", "")).strip()
    objective = str(dispatch_context.get("objective", "")).strip()
    source_run_id = str(checkpoint_data.get("run_id", "")).strip()
    if not department or not skill_id or not objective or not source_run_id:
        raise ValueError("Checkpoint is missing replay/resume dispatch context.")
    return department, skill_id, objective, source_run_id


def start_recovered_run(
    *,
    root: Path,
    layout: Any,
    ctx: Any,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    checkpoint_record: dict[str, Any],
    actor: str,
    lineage_kind: str,
    execute: bool,
    max_tokens: int,
    temperature: float,
    progress_callback: Any | None = None,
    dispatch_impl: Any | None = None,
    execute_workflow_impl: Any | None = None,
    kernel_loader: Any | None = None,
) -> tuple[DispatchResult, dict[str, Any], WorkflowExecutionResult | None]:
    dispatch_fn = dispatch_impl or dispatch
    execute_fn = execute_workflow_impl or execute_workflow
    kernel_loader_fn = kernel_loader or load_or_init_kernel
    checkpoint_data = checkpoint_record.get("data", {})
    if not isinstance(checkpoint_data, dict):
        checkpoint_data = {}
    checkpoint_id = str(checkpoint_record.get("record_id", "")).strip() or str(checkpoint_data.get("checkpoint_id", "")).strip()
    department, skill_id, objective, source_run_id = checkpoint_dispatch_context(checkpoint_record)
    recovery_company_cfg = company_cfg
    recovery_skills_cfg = skills_cfg
    recovery_ctx = ctx
    checkpoint_org_version_id = str(checkpoint_data.get("org_version_id", "")).strip()
    if getattr(layout, "company_root", None) is not None and checkpoint_org_version_id:
        recovery_company_cfg, recovery_skills_cfg = load_materialized_company_runtime_snapshot(
            layout.company_root,
            org_version_id=checkpoint_org_version_id,
            repo_root=root,
        )
        recovery_ctx = kernel_loader_fn(
            layout,
            recovery_company_cfg,
            org_version_id=checkpoint_org_version_id,
        )
    result = dispatch_fn(
        company_cfg=recovery_company_cfg,
        skills_cfg=recovery_skills_cfg,
        department=department,
        skill_id=skill_id,
        objective=objective,
        root=root,
        runtime_layout=layout,
        kernel_ctx=recovery_ctx,
    )
    if lineage_kind == "replay":
        lineage = create_replay_lineage(
            recovery_ctx,
            source_checkpoint_id=checkpoint_id,
            target_run_id=result.run_id,
            actor=actor,
        )
    else:
        lineage = create_resume_lineage(
            recovery_ctx,
            source_checkpoint_id=checkpoint_id,
            target_run_id=result.run_id,
            actor=actor,
        )
    attach_run_lineage(
        recovery_ctx,
        run_id=result.run_id,
        actor=actor,
        lineage_kind=lineage_kind,
        lineage_id=str(lineage.get("record_id", "")).strip() or str(lineage.get("data", {}).get("lineage_id", "")).strip(),
        source_checkpoint_id=checkpoint_id,
        source_run_id=source_run_id,
    )
    hydrate_run_from_checkpoint(
        recovery_ctx,
        target_run_id=result.run_id,
        source_checkpoint_id=checkpoint_id,
        actor=actor,
        lineage_kind=lineage_kind,
    )
    execution_result = None
    if execute:
        execution_result = execute_fn(
            repo_root=root,
            company_cfg=recovery_company_cfg,
            skill_cfg=skill_config(recovery_skills_cfg, department=department, skill_id=skill_id),
            department=department,
            objective=objective,
            run_id=result.run_id,
            max_tokens=max_tokens,
            temperature=temperature,
            runtime_layout=layout,
            kernel_ctx=recovery_ctx,
            progress_callback=progress_callback,
        )
        annotate_run_incidents_with_resolution(
            recovery_ctx,
            run_id=source_run_id,
            actor=actor,
            resolution_action=f"{lineage_kind}:{str(lineage.get('record_id', '')).strip() or str(lineage.get('data', {}).get('lineage_id', '')).strip()}",
        )
    return result, lineage, execution_result


__all__ = [
    "DispatchExecutionBundle",
    "RuntimeBundle",
    "checkpoint_dispatch_context",
    "dispatch_and_maybe_execute",
    "inspect_tooling_remediation",
    "inspect_tooling",
    "load_dispatch_runtime",
    "load_repo_configs",
    "load_runtime_bundle",
    "skill_config",
    "start_recovered_run",
]
