from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .collaboration_kernel import (
    annotate_run_incidents_with_resolution,
    attach_run_lineage,
    create_replay_lineage,
    create_resume_lineage,
    hydrate_run_from_checkpoint,
    load_or_init_kernel,
)
from .config_loader import load_company_config, load_skills_catalog, validate_repository_integrity
from .engine import DispatchResult, dispatch
from .migration_adapter import (
    load_materialized_company_runtime,
    load_materialized_company_runtime_snapshot,
    resolve_materialized_company_root,
)
from .runtime_layout import instance_runtime_layout
from .skill_catalog import require_skill_config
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


def skill_config(skills_cfg: dict[str, Any], *, department: str, skill_id: str) -> dict[str, Any]:
    return require_skill_config(skills_cfg, department=department, skill_id=skill_id)


def load_repo_configs(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    company = load_company_config(root)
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
    "load_dispatch_runtime",
    "load_repo_configs",
    "load_runtime_bundle",
    "skill_config",
    "start_recovered_run",
]
