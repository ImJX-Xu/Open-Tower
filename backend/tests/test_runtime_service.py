from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from opentower_cli import runtime_service as runtime_service_mod
from opentower_cli.engine import DispatchResult
from opentower_cli.runtime_service import (
    DispatchExecutionBundle,
    RuntimeBundle,
    checkpoint_dispatch_context,
    dispatch_and_maybe_execute,
    inspect_tooling_remediation,
    inspect_tooling,
    load_dispatch_runtime,
    load_repo_configs,
    skill_config,
    start_recovered_run,
)


def _dispatch_result(tmp_path: Path, *, run_id: str, skill_id: str = "game-core-loop-spec") -> DispatchResult:
    return DispatchResult(
        run_id=run_id,
        department="game",
        skill_id=skill_id,
        objective="Ship it",
        phase="design",
        agents=["game-lead"],
        handoff_chain=["game-lead"],
        escalation_path=["ceo"],
        acceptance_checks=["loop_clarity"],
        selected_family="interactive_product_studio",
        operating_loops=["design"],
        loop_id="game:design",
        stage_id="design",
        cycle_id=f"game:design:{run_id}",
        stage_required_artifacts=[],
        stage_required_reviews=[],
        log_file=tmp_path / f"{run_id}.json",
    )


def _skill_entry(*, department: str, skill_id: str) -> dict[str, object]:
    return {
        "id": skill_id,
        "department": department,
        "phase": "design",
        "summary": f"Summary for {skill_id}",
        "command": f"/{skill_id}",
        "default_agents": [f"{department}-lead"],
        "handoff_chain": [f"{department}-lead"],
        "escalation_path": ["ceo"],
        "acceptance_checks": ["check-1"],
        "output": ["artifact-1"],
    }


def test_skill_config_returns_matching_skill_and_rejects_missing() -> None:
    skills_cfg = {
        "skills": [
            _skill_entry(department="game", skill_id="game-core-loop-spec"),
            _skill_entry(department="finance", skill_id="finance-risk-war-room"),
        ]
    }

    matched = skill_config(skills_cfg, department="game", skill_id="game-core-loop-spec")
    assert matched["department"] == "game"

    with pytest.raises(ValueError, match="Unknown skill 'missing-skill' for department 'game'"):
        skill_config(skills_cfg, department="game", skill_id="missing-skill")


def test_load_repo_configs_uses_config_loader_and_integrity_check(monkeypatch, tmp_path) -> None:
    observed: dict[str, object] = {}

    def fake_load_company_config(root: Path):
        observed["company_root"] = root
        return {"company": {"name": "Repo Runtime"}}

    def fake_load_skills_catalog(root: Path):
        observed["skills_root"] = root
        return {"skills": []}

    def fake_validate_repository_integrity(root: Path, company_cfg: dict[str, object], skills_cfg: dict[str, object], **kwargs):
        observed["validated"] = (root, company_cfg, skills_cfg, kwargs)

    monkeypatch.setattr(runtime_service_mod, "load_company_config", fake_load_company_config)
    monkeypatch.setattr(runtime_service_mod, "load_skills_catalog", fake_load_skills_catalog)
    monkeypatch.setattr(runtime_service_mod, "validate_repository_integrity", fake_validate_repository_integrity)

    company_cfg, skills_cfg = load_repo_configs(tmp_path)

    assert company_cfg["company"]["name"] == "Repo Runtime"
    assert skills_cfg == {"skills": []}
    assert observed["company_root"] == tmp_path
    assert observed["skills_root"] == tmp_path
    assert observed["validated"][0] == tmp_path


def test_load_dispatch_runtime_resolves_materialized_root(monkeypatch, tmp_path) -> None:
    observed: dict[str, object] = {}
    resolved_root = tmp_path / "companies" / "demo"

    def fake_resolve_materialized_company_root(*, root: Path, company_id: str | None, company_root: Path | None):
        observed["resolve"] = (root, company_id, company_root)
        return resolved_root

    def fake_load_materialized_company_runtime(runtime_root: Path, *, repo_root: Path):
        observed["load"] = (runtime_root, repo_root)
        return {"company": {"name": "Instance Runtime"}}, {"skills": []}

    def fake_validate_repository_integrity(root: Path, company_cfg: dict[str, object], skills_cfg: dict[str, object], **kwargs):
        observed["validated"] = (root, company_cfg, skills_cfg, kwargs)

    monkeypatch.setattr(runtime_service_mod, "resolve_materialized_company_root", fake_resolve_materialized_company_root)
    monkeypatch.setattr(runtime_service_mod, "load_materialized_company_runtime", fake_load_materialized_company_runtime)
    monkeypatch.setattr(runtime_service_mod, "validate_repository_integrity", fake_validate_repository_integrity)

    company_cfg, skills_cfg, runtime_root = load_dispatch_runtime(
        root=tmp_path,
        company_id="demo-company",
        company_root="production/companies/demo-company",
    )

    assert company_cfg["company"]["name"] == "Instance Runtime"
    assert skills_cfg == {"skills": []}
    assert runtime_root == resolved_root
    assert observed["resolve"] == (tmp_path, "demo-company", Path("production/companies/demo-company"))
    assert observed["load"] == (resolved_root, tmp_path)
    assert observed["validated"][3]["extra_definition_roots"] == [resolved_root / "generated"]
    assert observed["validated"][3]["enforce_department_minimums"] is False


def test_dispatch_and_maybe_execute_uses_preloaded_runtime_without_reloading(monkeypatch, tmp_path) -> None:
    observed: dict[str, object] = {}
    runtime = RuntimeBundle(
        company_cfg={"company": {"name": "Preloaded Runtime"}},
        skills_cfg={"skills": [_skill_entry(department="game", skill_id="game-core-loop-spec")]},
        runtime_root=None,
    )

    def fail_load_runtime_bundle(**_: object):
        raise AssertionError("load_runtime_bundle should not run when runtime is preloaded")

    def fake_dispatch(**kwargs):
        observed["dispatch_kwargs"] = kwargs
        return _dispatch_result(tmp_path, run_id="run-123")

    monkeypatch.setattr(runtime_service_mod, "load_runtime_bundle", fail_load_runtime_bundle)

    result = dispatch_and_maybe_execute(
        root=tmp_path,
        department="game",
        skill_id="game-core-loop-spec",
        objective="Ship it",
        runtime=runtime,
        execute=False,
        dispatch_impl=fake_dispatch,
    )

    assert isinstance(result, DispatchExecutionBundle)
    assert result.runtime is runtime
    assert result.execution_result is None
    assert observed["dispatch_kwargs"]["company_cfg"]["company"]["name"] == "Preloaded Runtime"
    assert observed["dispatch_kwargs"]["runtime_layout"] is None
    assert observed["dispatch_kwargs"]["kernel_ctx"] is None


def test_dispatch_and_maybe_execute_executes_with_instance_runtime(monkeypatch, tmp_path) -> None:
    observed: dict[str, object] = {}

    runtime_root = tmp_path / "instance-company"

    def fake_load_runtime_bundle(*, root: Path, company_id: str | None = None, company_root: str | None = None) -> RuntimeBundle:
        assert root == tmp_path
        assert company_root == runtime_root.as_posix()
        return RuntimeBundle(
            company_cfg={"company": {"name": "Instance Runtime"}},
            skills_cfg={
                "skills": [
                    _skill_entry(department="game", skill_id="game-core-loop-spec"),
                ]
            },
            runtime_root=runtime_root,
        )

    def fake_load_or_init_kernel(layout, company_cfg):
        observed["kernel_layout"] = layout
        observed["kernel_company"] = company_cfg
        return SimpleNamespace(org_version_id="v1")

    def fake_dispatch(**kwargs):
        observed["dispatch_kwargs"] = kwargs
        return _dispatch_result(tmp_path, run_id="run-456")

    def fake_execute_workflow(**kwargs):
        observed["execute_kwargs"] = kwargs
        return SimpleNamespace(
            transcript_file=tmp_path / "transcript.md",
            final_output_file=tmp_path / "final.md",
            group_chat_file=tmp_path / "group.md",
        )

    monkeypatch.setattr(runtime_service_mod, "load_runtime_bundle", fake_load_runtime_bundle)

    result = dispatch_and_maybe_execute(
        root=tmp_path,
        department="game",
        skill_id="game-core-loop-spec",
        objective="Execute it",
        company_root=runtime_root.as_posix(),
        execute=True,
        max_tokens=321,
        temperature=0.7,
        progress_callback="progress-hook",
        dispatch_impl=fake_dispatch,
        execute_workflow_impl=fake_execute_workflow,
        kernel_loader=fake_load_or_init_kernel,
    )

    assert result.dispatch_result.run_id == "run-456"
    assert result.execution_result is not None
    assert observed["dispatch_kwargs"]["runtime_layout"].company_root == runtime_root
    assert observed["dispatch_kwargs"]["kernel_ctx"].org_version_id == "v1"
    assert observed["execute_kwargs"]["skill_cfg"]["id"] == "game-core-loop-spec"
    assert observed["execute_kwargs"]["runtime_layout"].company_root == runtime_root
    assert observed["execute_kwargs"]["kernel_ctx"].org_version_id == "v1"
    assert observed["execute_kwargs"]["max_tokens"] == 321
    assert observed["execute_kwargs"]["temperature"] == 0.7
    assert observed["execute_kwargs"]["progress_callback"] == "progress-hook"


def test_inspect_tooling_returns_skill_scoped_gate_and_resolution() -> None:
    runtime = RuntimeBundle(
        company_cfg={
            "company": {
                "name": "Tool Inspect Runtime",
                "company_id": "tool-inspect-runtime",
                "family": "interactive_product_studio",
            },
            "tooling": {
                "tool_catalog": {
                    "tools": [
                        {
                            "id": "tool-inspect-runtime-filesystem",
                            "selected_family": "interactive_product_studio",
                            "source_tool_id": "filesystem",
                            "source_id": "filesystem",
                            "kind": "workspace_io",
                            "summary": "Workspace access",
                            "capabilities": ["read_files", "write_files"],
                            "required_runtime": ["local_workspace"],
                            "required_credentials": [],
                            "strategy": "local_search",
                            "source_type": "platform_seed",
                            "readiness": "ready",
                            "validation_status": "validated",
                            "missing_requirements": [],
                        },
                        {
                            "id": "tool-inspect-runtime-browser-docs",
                            "selected_family": "interactive_product_studio",
                            "source_tool_id": "browser-docs",
                            "source_id": "browser-docs",
                            "kind": "browser",
                            "summary": "Browser docs",
                            "capabilities": ["open_pages"],
                            "required_runtime": ["network_access"],
                            "required_credentials": [],
                            "strategy": "online_search",
                            "source_type": "provider_capability_registry",
                            "readiness": "degraded",
                            "validation_status": "warning",
                            "missing_requirements": ["network_access_disabled"],
                        },
                    ]
                },
                "tool_gates": [
                    {
                        "tool_gate_id": "game-core-loop-spec-tool-gate",
                        "skill_id": "game-core-loop-spec",
                        "phase": "design",
                        "selected_family": "interactive_product_studio",
                        "loop_id": "loop-1",
                        "stage_id": "backlog",
                        "stage_order": 0,
                        "stage_required_artifacts": ["loop_spec"],
                        "stage_required_reviews": ["design_review"],
                        "allowed_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "preferred_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "required_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "prohibited_tool_ids": [],
                        "required_capabilities": [],
                        "prohibited_capabilities": [],
                        "allow_degraded_tools": False,
                        "execution_mode": "required",
                        "rationale": ["Require deterministic local tooling."],
                    }
                ],
                "tool_bindings": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "bound",
                        "binding_target": "/tmp/workspace",
                        "resolution_source": "instance_runtime_probe",
                        "missing_requirements": [],
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser-docs",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "degraded",
                        "binding_target": "external://browser-docs",
                        "resolution_source": "online_registry_probe",
                        "missing_requirements": ["network_access_disabled"],
                    },
                ],
                "tool_readiness": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "status": "ready",
                        "validation_status": "validated",
                        "missing_requirements": [],
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser-docs",
                        "selected_family": "interactive_product_studio",
                        "status": "degraded",
                        "validation_status": "warning",
                        "missing_requirements": ["network_access_disabled"],
                    },
                ],
                "tool_definitions": [],
            },
        },
        skills_cfg={
            "skills": [
                {
                    "id": "game-core-loop-spec",
                    "department": "game",
                    "phase": "design",
                    "selected_family": "interactive_product_studio",
                    "tool_gate_id": "game-core-loop-spec-tool-gate",
                    "tool_policy": {
                        "execution_mode": "required",
                        "allow_degraded_tools": False,
                        "allowed_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "required_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "required_tool_capabilities": [],
                        "prohibited_tool_capabilities": [],
                    },
                }
            ]
        },
    )

    payload = inspect_tooling(
        root=Path("."),
        runtime=runtime,
        skill_id="game-core-loop-spec",
    )

    assert payload["skill"]["id"] == "game-core-loop-spec"
    assert payload["tool_gate"]["tool_gate_id"] == "game-core-loop-spec-tool-gate"
    assert [row["id"] for row in payload["tool_catalog"]["tools"]] == ["tool-inspect-runtime-filesystem"]
    assert payload["resolution_preview"]["allowed_tool_ids"] == ["tool-inspect-runtime-filesystem"]
    assert payload["resolution_preview"]["status"] == "ready"
    assert payload["family_resolution_preview"]["status"] == "degraded"
    assert payload["family_resolution_preview"]["blocked_tool_ids"] == ["tool-inspect-runtime-browser-docs"]
    assert payload["family_resolution_preview"]["blocked_tools"][0]["reasons"] == ["filtered_by_allowed_tool_ids"]


def test_inspect_tooling_skill_scope_keeps_blocked_family_tools_in_family_resolution_preview() -> None:
    runtime = RuntimeBundle(
        company_cfg={
            "company": {"company_id": "demo-company", "name": "Demo Company", "family": "interactive_product_studio"},
            "tooling": {
                "tool_catalog": {
                    "tools": [
                        {
                            "id": "tool-inspect-runtime-filesystem",
                            "selected_family": "interactive_product_studio",
                            "kind": "workspace_io",
                            "summary": "Filesystem",
                            "capabilities": ["read_files"],
                        },
                        {
                            "id": "tool-inspect-runtime-browser",
                            "selected_family": "interactive_product_studio",
                            "kind": "browser",
                            "summary": "Browser",
                            "capabilities": ["open_pages"],
                        },
                    ]
                },
                "tool_bindings": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "bound",
                        "binding_target": "/tmp/workspace",
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "bound",
                        "binding_target": "external://browser-docs",
                    },
                ],
                "tool_readiness": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "status": "ready",
                        "validation_status": "validated",
                        "missing_requirements": [],
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser",
                        "selected_family": "interactive_product_studio",
                        "status": "ready",
                        "validation_status": "validated",
                        "missing_requirements": [],
                    },
                ],
                "tool_gates": [
                    {
                        "tool_gate_id": "game-core-loop-spec-tool-gate",
                        "skill_id": "game-core-loop-spec",
                        "selected_family": "interactive_product_studio",
                        "allowed_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "required_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "prohibited_tool_ids": [],
                        "required_capabilities": [],
                        "prohibited_capabilities": [],
                        "allow_degraded_tools": False,
                        "execution_mode": "required",
                    }
                ],
                "tool_definitions": [],
            },
        },
        skills_cfg={
            "skills": [
                {
                    "id": "game-core-loop-spec",
                    "department": "game",
                    "phase": "design",
                    "selected_family": "interactive_product_studio",
                    "tool_gate_id": "game-core-loop-spec-tool-gate",
                    "tool_policy": {
                        "execution_mode": "required",
                        "allow_degraded_tools": False,
                        "allowed_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "required_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "required_tool_capabilities": [],
                        "prohibited_tool_capabilities": [],
                    },
                }
            ]
        },
    )

    payload = inspect_tooling(
        root=Path("."),
        runtime=runtime,
        skill_id="game-core-loop-spec",
    )

    assert payload["resolution_preview"]["allowed_tool_ids"] == ["tool-inspect-runtime-filesystem"]
    assert payload["resolution_preview"]["status"] == "ready"
    assert payload["family_resolution_preview"]["blocked_tool_ids"] == ["tool-inspect-runtime-browser"]
    assert payload["family_resolution_preview"]["blocked_tools"][0]["reasons"] == ["filtered_by_allowed_tool_ids"]
    assert {row["tool_id"] for row in payload["family_registry_rows"]} == {
        "tool-inspect-runtime-filesystem",
        "tool-inspect-runtime-browser",
    }


def test_inspect_tooling_treats_explicit_empty_allowlist_as_deny_all() -> None:
    runtime = RuntimeBundle(
        company_cfg={
            "company": {"company_id": "demo-company", "name": "Demo Company", "family": "interactive_product_studio"},
            "tooling": {
                "tool_catalog": {
                    "tools": [
                        {
                            "id": "tool-inspect-runtime-filesystem",
                            "selected_family": "interactive_product_studio",
                            "kind": "workspace_io",
                            "summary": "Filesystem",
                            "capabilities": ["read_files"],
                        },
                        {
                            "id": "tool-inspect-runtime-browser",
                            "selected_family": "interactive_product_studio",
                            "kind": "browser",
                            "summary": "Browser",
                            "capabilities": ["open_pages"],
                        },
                    ]
                },
                "tool_bindings": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "bound",
                        "binding_target": "/tmp/workspace",
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "bound",
                        "binding_target": "external://browser-docs",
                    },
                ],
                "tool_readiness": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "status": "ready",
                        "validation_status": "validated",
                        "missing_requirements": [],
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser",
                        "selected_family": "interactive_product_studio",
                        "status": "ready",
                        "validation_status": "validated",
                        "missing_requirements": [],
                    },
                ],
                "tool_gates": [
                    {
                        "tool_gate_id": "game-core-loop-spec-tool-gate",
                        "skill_id": "game-core-loop-spec",
                        "selected_family": "interactive_product_studio",
                        "allowed_tool_ids": [],
                        "required_tool_ids": [],
                        "prohibited_tool_ids": [],
                        "required_capabilities": [],
                        "prohibited_capabilities": [],
                        "allow_degraded_tools": False,
                        "execution_mode": "best_effort",
                    }
                ],
                "tool_definitions": [],
            },
        },
        skills_cfg={
            "skills": [
                {
                    "id": "game-core-loop-spec",
                    "department": "game",
                    "phase": "operate",
                    "selected_family": "interactive_product_studio",
                    "tool_gate_id": "game-core-loop-spec-tool-gate",
                    "tool_policy": {
                        "execution_mode": "best_effort",
                        "allow_degraded_tools": False,
                        "allowed_tool_ids": [],
                        "required_tool_ids": [],
                        "required_tool_capabilities": [],
                        "prohibited_tool_capabilities": [],
                    },
                }
            ]
        },
    )

    payload = inspect_tooling(
        root=Path("."),
        runtime=runtime,
        skill_id="game-core-loop-spec",
    )

    assert payload["registry_rows"] == []
    assert payload["tool_catalog"]["tools"] == []
    assert payload["tool_bindings"] == []
    assert payload["tool_readiness"] == []
    assert payload["tool_definitions"] == []
    assert payload["resolution_preview"]["status"] == "degraded"
    assert set(payload["resolution_preview"]["candidate_tool_ids"]) == {
        "tool-inspect-runtime-filesystem",
        "tool-inspect-runtime-browser",
    }
    assert payload["resolution_preview"]["allowed_tool_ids"] == []
    assert set(payload["resolution_preview"]["blocked_tool_ids"]) == {
        "tool-inspect-runtime-filesystem",
        "tool-inspect-runtime-browser",
    }
    assert payload["family_resolution_preview"]["allowed_tool_ids"] == []
    assert set(payload["family_resolution_preview"]["blocked_tool_ids"]) == {
        "tool-inspect-runtime-filesystem",
        "tool-inspect-runtime-browser",
    }


def test_inspect_tooling_surfaces_unmatched_allowlist_mismatch() -> None:
    runtime = RuntimeBundle(
        company_cfg={
            "company": {"company_id": "demo-company", "name": "Demo Company", "family": "interactive_product_studio"},
            "tooling": {
                "tool_catalog": {
                    "tools": [
                        {
                            "id": "tool-inspect-runtime-filesystem",
                            "selected_family": "interactive_product_studio",
                            "kind": "workspace_io",
                            "summary": "Filesystem",
                            "capabilities": ["read_files"],
                        },
                        {
                            "id": "tool-inspect-runtime-browser",
                            "selected_family": "interactive_product_studio",
                            "kind": "browser",
                            "summary": "Browser",
                            "capabilities": ["open_pages"],
                        },
                    ]
                },
                "tool_bindings": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "bound",
                        "binding_target": "/tmp/workspace",
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "bound",
                        "binding_target": "external://browser-docs",
                    },
                ],
                "tool_readiness": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "status": "ready",
                        "validation_status": "validated",
                        "missing_requirements": [],
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser",
                        "selected_family": "interactive_product_studio",
                        "status": "ready",
                        "validation_status": "validated",
                        "missing_requirements": [],
                    },
                ],
                "tool_gates": [
                    {
                        "tool_gate_id": "game-core-loop-spec-tool-gate",
                        "skill_id": "game-core-loop-spec",
                        "selected_family": "interactive_product_studio",
                        "allowed_tool_ids": ["tool-missing-from-catalog"],
                        "required_tool_ids": [],
                        "prohibited_tool_ids": [],
                        "required_capabilities": [],
                        "prohibited_capabilities": [],
                        "allow_degraded_tools": False,
                        "execution_mode": "best_effort",
                    }
                ],
                "tool_definitions": [],
            },
        },
        skills_cfg={
            "skills": [
                {
                    "id": "game-core-loop-spec",
                    "department": "game",
                    "phase": "operate",
                    "selected_family": "interactive_product_studio",
                    "tool_gate_id": "game-core-loop-spec-tool-gate",
                    "tool_policy": {
                        "execution_mode": "best_effort",
                        "allow_degraded_tools": False,
                        "allowed_tool_ids": ["tool-missing-from-catalog"],
                        "required_tool_ids": [],
                        "required_tool_capabilities": [],
                        "prohibited_tool_capabilities": [],
                    },
                }
            ]
        },
    )

    payload = inspect_tooling(
        root=Path("."),
        runtime=runtime,
        skill_id="game-core-loop-spec",
    )

    expected_tool_ids = {
        "tool-inspect-runtime-filesystem",
        "tool-inspect-runtime-browser",
    }
    assert {row["tool_id"] for row in payload["registry_rows"]} == expected_tool_ids
    assert {row["id"] for row in payload["tool_catalog"]["tools"]} == expected_tool_ids
    assert payload["resolution_preview"]["status"] == "degraded"
    assert set(payload["resolution_preview"]["candidate_tool_ids"]) == expected_tool_ids
    assert payload["resolution_preview"]["allowed_tool_ids"] == []
    assert set(payload["resolution_preview"]["blocked_tool_ids"]) == expected_tool_ids
    assert all(row["reasons"] == ["filtered_by_allowed_tool_ids"] for row in payload["resolution_preview"]["blocked_tools"])


def test_inspect_tooling_with_explicit_blocked_tool_id_preserves_block_reason() -> None:
    runtime = RuntimeBundle(
        company_cfg={
            "company": {"company_id": "demo-company", "name": "Demo Company", "family": "interactive_product_studio"},
            "tooling": {
                "tool_catalog": {
                    "tools": [
                        {
                            "id": "tool-inspect-runtime-filesystem",
                            "selected_family": "interactive_product_studio",
                            "kind": "workspace_io",
                            "summary": "Filesystem",
                            "capabilities": ["read_files"],
                        },
                        {
                            "id": "tool-inspect-runtime-browser",
                            "selected_family": "interactive_product_studio",
                            "kind": "browser",
                            "summary": "Browser",
                            "capabilities": ["open_pages"],
                        },
                    ]
                },
                "tool_bindings": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "bound",
                        "binding_target": "D:/Code/opentower/backend",
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser",
                        "selected_family": "interactive_product_studio",
                        "binding_state": "bound",
                        "binding_target": "https://example.test/browser",
                    },
                ],
                "tool_readiness": [
                    {
                        "tool_id": "tool-inspect-runtime-filesystem",
                        "selected_family": "interactive_product_studio",
                        "status": "ready",
                        "validation_status": "validated",
                        "missing_requirements": [],
                    },
                    {
                        "tool_id": "tool-inspect-runtime-browser",
                        "selected_family": "interactive_product_studio",
                        "status": "ready",
                        "validation_status": "validated",
                        "missing_requirements": [],
                    },
                ],
                "tool_gates": [
                    {
                        "tool_gate_id": "game-core-loop-spec-tool-gate",
                        "skill_id": "game-core-loop-spec",
                        "selected_family": "interactive_product_studio",
                        "allowed_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "required_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "prohibited_tool_ids": [],
                        "required_capabilities": [],
                        "prohibited_capabilities": [],
                        "allow_degraded_tools": False,
                        "execution_mode": "required",
                    }
                ],
                "tool_definitions": [],
            },
        },
        skills_cfg={
            "skills": [
                {
                    "id": "game-core-loop-spec",
                    "department": "game",
                    "phase": "design",
                    "selected_family": "interactive_product_studio",
                    "tool_gate_id": "game-core-loop-spec-tool-gate",
                    "tool_policy": {
                        "execution_mode": "required",
                        "allow_degraded_tools": False,
                        "allowed_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "required_tool_ids": ["tool-inspect-runtime-filesystem"],
                        "required_tool_capabilities": [],
                        "prohibited_tool_capabilities": [],
                    },
                }
            ]
        },
    )

    payload = inspect_tooling(
        root=Path("."),
        runtime=runtime,
        skill_id="game-core-loop-spec",
        tool_id="tool-inspect-runtime-browser",
    )

    assert payload["registry_rows"][0]["tool_id"] == "tool-inspect-runtime-browser"
    assert payload["resolution_preview"]["status"] == "blocked"
    assert payload["resolution_preview"]["blocked_tool_ids"] == ["tool-inspect-runtime-browser"]
    assert payload["resolution_preview"]["blocked_tools"][0]["reasons"] == ["filtered_by_allowed_tool_ids"]
    assert payload["family_resolution_preview"]["status"] == "degraded"
    assert payload["family_resolution_preview"]["allowed_tool_ids"] == ["tool-inspect-runtime-filesystem"]
    assert payload["family_resolution_preview"]["blocked_tool_ids"] == ["tool-inspect-runtime-browser"]
    assert payload["family_resolution_preview"]["blocked_tools"][0]["reasons"] == ["filtered_by_allowed_tool_ids"]
    assert {row["tool_id"] for row in payload["family_registry_rows"]} == {
        "tool-inspect-runtime-filesystem",
        "tool-inspect-runtime-browser",
    }


def test_inspect_tooling_remediation_filters_candidates_and_related_reorgs(monkeypatch, tmp_path) -> None:
    runtime = RuntimeBundle(
        company_cfg={"company": {"company_id": "tooling-remediation-demo", "name": "Tooling Remediation Demo"}},
        skills_cfg={"skills": [_skill_entry(department="game", skill_id="game-core-loop-spec")]},
        runtime_root=tmp_path / "instance",
    )
    observed: dict[str, object] = {}

    monkeypatch.setattr(
        runtime_service_mod,
        "inspect_tooling",
        lambda **kwargs: {
            "skill": {"id": kwargs.get("skill_id")},
            "tool_policy": {"allowed_tool_ids": ["tool-inspect-runtime-filesystem"]},
            "tool_gate": {"tool_gate_id": "game-core-loop-spec-tool-gate"},
            "resolution_preview": {"status": "degraded"},
        },
    )
    monkeypatch.setattr(runtime_service_mod, "instance_runtime_layout", lambda runtime_root: SimpleNamespace(company_root=runtime_root))
    monkeypatch.setattr(runtime_service_mod, "load_or_init_kernel", lambda layout, company_cfg: SimpleNamespace(layout=layout, company_cfg=company_cfg))

    def fake_build_tooling_remediation_candidates(ctx, *, actor: str, scope_type: str, scope_id: str | None, filters):
        observed["build"] = {
            "actor": actor,
            "scope_type": scope_type,
            "scope_id": scope_id,
            "skill_id": filters.skill_id,
        }
        return [
            {
                "record_id": "tooling-remediation-skill-game-core-loop-spec-rebind",
                "data": {
                    "scope_id": "game-core-loop-spec",
                    "candidate_type": "rebind",
                    "skill_policy_snapshots": [{"skill_id": "game-core-loop-spec"}],
                },
            },
            {
                "record_id": "tooling-remediation-skill-game-core-loop-spec-reorg",
                "data": {
                    "scope_id": "game-core-loop-spec",
                    "candidate_type": "reorg",
                    "skill_policy_snapshots": [{"skill_id": "game-core-loop-spec"}],
                },
            },
        ]

    monkeypatch.setattr(runtime_service_mod, "build_tooling_remediation_candidates", fake_build_tooling_remediation_candidates)
    monkeypatch.setattr(
        runtime_service_mod,
        "list_reorg_proposals",
        lambda ctx: [
            {
                "proposal_id": "reorg-linked",
                "ledger_evidence": {
                    "tooling_recommendation_ids": ["tooling-remediation-skill-game-core-loop-spec-rebind"],
                },
            },
            {
                "proposal_id": "reorg-unrelated",
                "ledger_evidence": {
                    "tooling_recommendation_ids": ["tooling-remediation-company-demo-rebind"],
                },
            },
        ],
    )

    payload = inspect_tooling_remediation(
        root=tmp_path,
        actor="tooling-remediation-operator",
        runtime=runtime,
        scope_type="skill",
        skill_id="game-core-loop-spec",
        candidate_type="rebind",
        include_proposals=True,
    )

    assert observed["build"] == {
        "actor": "tooling-remediation-operator",
        "scope_type": "skill",
        "scope_id": "game-core-loop-spec",
        "skill_id": "game-core-loop-spec",
    }
    assert payload["scope_type"] == "skill"
    assert payload["scope_id"] == "game-core-loop-spec"
    assert payload["tooling"]["skill"]["id"] == "game-core-loop-spec"
    assert [row["record_id"] for row in payload["remediation_candidates"]] == [
        "tooling-remediation-skill-game-core-loop-spec-rebind"
    ]
    assert [row["proposal_id"] for row in payload["related_reorg_proposals"]] == ["reorg-linked"]


def test_inspect_tooling_remediation_rejects_conflicting_skill_scope_identifiers(tmp_path) -> None:
    runtime = RuntimeBundle(
        company_cfg={"company": {"company_id": "tooling-remediation-demo", "name": "Tooling Remediation Demo"}},
        skills_cfg={"skills": [_skill_entry(department="game", skill_id="game-core-loop-spec")]},
        runtime_root=tmp_path / "instance",
    )

    with pytest.raises(ValueError, match="matching scope_id and skill_id"):
        inspect_tooling_remediation(
            root=tmp_path,
            actor="tooling-remediation-operator",
            runtime=runtime,
            scope_type="skill",
            scope_id="game-core-loop-spec",
            skill_id="game-ui-polish",
        )


def test_checkpoint_dispatch_context_requires_complete_dispatch_metadata() -> None:
    checkpoint_record = {
        "data": {
            "run_id": "source-run",
            "dispatch_context": {
                "department": "game",
                "skill_id": "game-core-loop-spec",
            },
        }
    }

    with pytest.raises(ValueError, match="Checkpoint is missing replay/resume dispatch context."):
        checkpoint_dispatch_context(checkpoint_record)


def test_start_recovered_run_reloads_checkpoint_snapshot_and_executes(monkeypatch, tmp_path) -> None:
    observed: dict[str, object] = {}
    events: list[str] = []
    layout = SimpleNamespace(company_root=tmp_path / "company-root", root=tmp_path)
    ctx = SimpleNamespace(org_version_id="current")
    checkpoint_record = {
        "record_id": "checkpoint-run-1-execution",
        "data": {
            "checkpoint_id": "checkpoint-run-1-execution",
            "run_id": "source-run-1",
            "org_version_id": "v1",
            "dispatch_context": {
                "department": "game",
                "skill_id": "game-core-loop-spec",
                "objective": "Recover from checkpoint",
            },
        },
    }
    snapshot_company = {"company": {"name": "Snapshot Runtime"}}
    snapshot_skills = {"skills": [_skill_entry(department="game", skill_id="game-core-loop-spec")]}

    def fake_load_snapshot(company_root: Path, *, org_version_id: str, repo_root: Path):
        observed["snapshot"] = (company_root, org_version_id, repo_root)
        return snapshot_company, snapshot_skills

    def fake_kernel_loader(layout_arg, company_cfg_arg, *, org_version_id: str | None = None):
        observed["kernel"] = (layout_arg, company_cfg_arg, org_version_id)
        return SimpleNamespace(org_version_id=org_version_id or "current")

    def fake_dispatch(**kwargs):
        observed["dispatch_kwargs"] = kwargs
        return _dispatch_result(tmp_path, run_id="run-789")

    def fake_create_replay_lineage(kernel_ctx, *, source_checkpoint_id: str, target_run_id: str, actor: str):
        observed["lineage_create"] = (kernel_ctx, source_checkpoint_id, target_run_id, actor)
        return {"record_id": "lineage-1", "data": {"lineage_id": "lineage-1"}}

    def fake_attach_run_lineage(kernel_ctx, **kwargs):
        observed["attach"] = (kernel_ctx, kwargs)

    def fake_hydrate_run_from_checkpoint(kernel_ctx, **kwargs):
        observed["hydrate"] = (kernel_ctx, kwargs)

    def fake_annotate_run_incidents_with_resolution(kernel_ctx, **kwargs):
        events.append("annotate")
        observed["annotate"] = (kernel_ctx, kwargs)

    def fake_execute_workflow(**kwargs):
        events.append("execute")
        observed["execute_kwargs"] = kwargs
        return SimpleNamespace(
            transcript_file=tmp_path / "replay-transcript.md",
            final_output_file=tmp_path / "replay-output.md",
            group_chat_file=tmp_path / "replay-group.md",
        )

    monkeypatch.setattr(runtime_service_mod, "load_materialized_company_runtime_snapshot", fake_load_snapshot)
    monkeypatch.setattr(runtime_service_mod, "create_replay_lineage", fake_create_replay_lineage)
    monkeypatch.setattr(runtime_service_mod, "attach_run_lineage", fake_attach_run_lineage)
    monkeypatch.setattr(runtime_service_mod, "hydrate_run_from_checkpoint", fake_hydrate_run_from_checkpoint)
    monkeypatch.setattr(runtime_service_mod, "annotate_run_incidents_with_resolution", fake_annotate_run_incidents_with_resolution)

    result, lineage, execution = start_recovered_run(
        root=tmp_path,
        layout=layout,
        ctx=ctx,
        company_cfg={"company": {"name": "Current Runtime"}},
        skills_cfg={"skills": []},
        checkpoint_record=checkpoint_record,
        actor="replay-operator",
        lineage_kind="replay",
        execute=True,
        max_tokens=222,
        temperature=0.1,
        dispatch_impl=fake_dispatch,
        execute_workflow_impl=fake_execute_workflow,
        kernel_loader=fake_kernel_loader,
    )

    assert result.run_id == "run-789"
    assert lineage["record_id"] == "lineage-1"
    assert execution is not None
    assert observed["snapshot"] == (layout.company_root, "v1", tmp_path)
    assert observed["dispatch_kwargs"]["company_cfg"] == snapshot_company
    assert observed["dispatch_kwargs"]["skills_cfg"] == snapshot_skills
    assert observed["dispatch_kwargs"]["kernel_ctx"].org_version_id == "v1"
    assert observed["execute_kwargs"]["company_cfg"] == snapshot_company
    assert observed["execute_kwargs"]["skill_cfg"]["id"] == "game-core-loop-spec"
    assert observed["execute_kwargs"]["kernel_ctx"].org_version_id == "v1"
    assert observed["execute_kwargs"]["max_tokens"] == 222
    assert observed["execute_kwargs"]["temperature"] == 0.1
    assert observed["attach"][1]["source_run_id"] == "source-run-1"
    assert observed["hydrate"][1]["source_checkpoint_id"] == "checkpoint-run-1-execution"
    assert observed["annotate"][1]["run_id"] == "source-run-1"
    assert events == ["execute", "annotate"]


def test_start_recovered_run_skips_incident_annotation_when_not_executing(monkeypatch, tmp_path) -> None:
    observed: dict[str, object] = {}
    layout = SimpleNamespace(company_root=tmp_path / "company-root", root=tmp_path)
    ctx = SimpleNamespace(org_version_id="current")
    checkpoint_record = {
        "record_id": "checkpoint-run-1-execution",
        "data": {
            "checkpoint_id": "checkpoint-run-1-execution",
            "run_id": "source-run-1",
            "org_version_id": "v1",
            "dispatch_context": {
                "department": "game",
                "skill_id": "game-core-loop-spec",
                "objective": "Recover from checkpoint",
            },
        },
    }
    snapshot_company = {"company": {"name": "Snapshot Runtime"}}
    snapshot_skills = {"skills": [_skill_entry(department="game", skill_id="game-core-loop-spec")]}

    def fake_load_snapshot(company_root: Path, *, org_version_id: str, repo_root: Path):
        observed["snapshot"] = (company_root, org_version_id, repo_root)
        return snapshot_company, snapshot_skills

    def fake_kernel_loader(layout_arg, company_cfg_arg, *, org_version_id: str | None = None):
        observed["kernel"] = (layout_arg, company_cfg_arg, org_version_id)
        return SimpleNamespace(org_version_id=org_version_id or "current")

    def fake_dispatch(**kwargs):
        observed["dispatch_kwargs"] = kwargs
        return _dispatch_result(tmp_path, run_id="run-790")

    def fake_create_resume_lineage(kernel_ctx, *, source_checkpoint_id: str, target_run_id: str, actor: str):
        observed["lineage_create"] = (kernel_ctx, source_checkpoint_id, target_run_id, actor)
        return {"record_id": "lineage-2", "data": {"lineage_id": "lineage-2"}}

    def fake_attach_run_lineage(kernel_ctx, **kwargs):
        observed["attach"] = (kernel_ctx, kwargs)

    def fake_hydrate_run_from_checkpoint(kernel_ctx, **kwargs):
        observed["hydrate"] = (kernel_ctx, kwargs)

    def fake_annotate_run_incidents_with_resolution(kernel_ctx, **kwargs):
        observed["annotate"] = (kernel_ctx, kwargs)

    def fake_execute_workflow(**kwargs):
        observed["execute_kwargs"] = kwargs
        raise AssertionError("execute_workflow should not run when execute=False")

    monkeypatch.setattr(runtime_service_mod, "load_materialized_company_runtime_snapshot", fake_load_snapshot)
    monkeypatch.setattr(runtime_service_mod, "create_resume_lineage", fake_create_resume_lineage)
    monkeypatch.setattr(runtime_service_mod, "attach_run_lineage", fake_attach_run_lineage)
    monkeypatch.setattr(runtime_service_mod, "hydrate_run_from_checkpoint", fake_hydrate_run_from_checkpoint)
    monkeypatch.setattr(runtime_service_mod, "annotate_run_incidents_with_resolution", fake_annotate_run_incidents_with_resolution)

    result, lineage, execution = start_recovered_run(
        root=tmp_path,
        layout=layout,
        ctx=ctx,
        company_cfg={"company": {"name": "Current Runtime"}},
        skills_cfg={"skills": []},
        checkpoint_record=checkpoint_record,
        actor="resume-operator",
        lineage_kind="resume",
        execute=False,
        max_tokens=222,
        temperature=0.1,
        dispatch_impl=fake_dispatch,
        execute_workflow_impl=fake_execute_workflow,
        kernel_loader=fake_kernel_loader,
    )

    assert result.run_id == "run-790"
    assert lineage["record_id"] == "lineage-2"
    assert execution is None
    assert observed["attach"][1]["source_run_id"] == "source-run-1"
    assert observed["hydrate"][1]["source_checkpoint_id"] == "checkpoint-run-1-execution"
    assert "execute_kwargs" not in observed
    assert "annotate" not in observed


def test_start_recovered_run_skips_incident_annotation_when_execution_fails(monkeypatch, tmp_path) -> None:
    observed: dict[str, object] = {}
    layout = SimpleNamespace(company_root=tmp_path / "company-root", root=tmp_path)
    ctx = SimpleNamespace(org_version_id="current")
    checkpoint_record = {
        "record_id": "checkpoint-run-1-execution",
        "data": {
            "checkpoint_id": "checkpoint-run-1-execution",
            "run_id": "source-run-1",
            "org_version_id": "v1",
            "dispatch_context": {
                "department": "game",
                "skill_id": "game-core-loop-spec",
                "objective": "Recover from checkpoint",
            },
        },
    }
    snapshot_company = {"company": {"name": "Snapshot Runtime"}}
    snapshot_skills = {"skills": [_skill_entry(department="game", skill_id="game-core-loop-spec")]}

    def fake_load_snapshot(company_root: Path, *, org_version_id: str, repo_root: Path):
        observed["snapshot"] = (company_root, org_version_id, repo_root)
        return snapshot_company, snapshot_skills

    def fake_kernel_loader(layout_arg, company_cfg_arg, *, org_version_id: str | None = None):
        observed["kernel"] = (layout_arg, company_cfg_arg, org_version_id)
        return SimpleNamespace(org_version_id=org_version_id or "current")

    def fake_dispatch(**kwargs):
        observed["dispatch_kwargs"] = kwargs
        return _dispatch_result(tmp_path, run_id="run-791")

    def fake_create_replay_lineage(kernel_ctx, *, source_checkpoint_id: str, target_run_id: str, actor: str):
        observed["lineage_create"] = (kernel_ctx, source_checkpoint_id, target_run_id, actor)
        return {"record_id": "lineage-3", "data": {"lineage_id": "lineage-3"}}

    def fake_attach_run_lineage(kernel_ctx, **kwargs):
        observed["attach"] = (kernel_ctx, kwargs)

    def fake_hydrate_run_from_checkpoint(kernel_ctx, **kwargs):
        observed["hydrate"] = (kernel_ctx, kwargs)

    def fake_annotate_run_incidents_with_resolution(kernel_ctx, **kwargs):
        observed["annotate"] = (kernel_ctx, kwargs)

    def fake_execute_workflow(**kwargs):
        observed["execute_kwargs"] = kwargs
        raise RuntimeError("execution failed")

    monkeypatch.setattr(runtime_service_mod, "load_materialized_company_runtime_snapshot", fake_load_snapshot)
    monkeypatch.setattr(runtime_service_mod, "create_replay_lineage", fake_create_replay_lineage)
    monkeypatch.setattr(runtime_service_mod, "attach_run_lineage", fake_attach_run_lineage)
    monkeypatch.setattr(runtime_service_mod, "hydrate_run_from_checkpoint", fake_hydrate_run_from_checkpoint)
    monkeypatch.setattr(runtime_service_mod, "annotate_run_incidents_with_resolution", fake_annotate_run_incidents_with_resolution)

    with pytest.raises(RuntimeError, match="execution failed"):
        start_recovered_run(
            root=tmp_path,
            layout=layout,
            ctx=ctx,
            company_cfg={"company": {"name": "Current Runtime"}},
            skills_cfg={"skills": []},
            checkpoint_record=checkpoint_record,
            actor="replay-operator",
            lineage_kind="replay",
            execute=True,
            max_tokens=222,
            temperature=0.1,
            dispatch_impl=fake_dispatch,
            execute_workflow_impl=fake_execute_workflow,
            kernel_loader=fake_kernel_loader,
        )

    assert observed["attach"][1]["source_run_id"] == "source-run-1"
    assert observed["hydrate"][1]["source_checkpoint_id"] == "checkpoint-run-1-execution"
    assert observed["execute_kwargs"]["run_id"] == "run-791"
    assert "annotate" not in observed
