import os
import re

from tests.cli_runtime_helpers import *  # noqa: F401,F403
from opentower_cli import humanize_runtime as humanize_runtime_mod
from opentower_cli.provider_runtime import provider_status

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
    shutil.copytree(source_root / "agent_runtime", root / "agent_runtime")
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
    assert all(session["live_execution_status"] == "executed" for session in run_record["data"]["tooling_sessions"])
    assert all(session["executed_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(
        any(tool_id.endswith("-filesystem") for tool_id in session["executed_tool_ids"])
        for session in run_record["data"]["tooling_sessions"]
    )
    assert all(
        any(tool_id.endswith("-git") for tool_id in session["executed_tool_ids"])
        for session in run_record["data"]["tooling_sessions"]
    )
    artifact_payload = json.loads(Path(run_record["data"]["tooling_sessions"][0]["artifact_file"]).read_text(encoding="utf-8"))
    assert artifact_payload["live_tool_results"]
    assert "Live tool results:" in artifact_payload["prompt_context"]
    assert "executed live read-only probes" in artifact_payload["prompt_context"]
    assert "\"entries\"" in artifact_payload["prompt_context"]
    assert "\"status_lines\"" in artifact_payload["prompt_context"]

    resolution_records = json.loads(ctx.view_path("tool_resolution_record").read_text(encoding="utf-8"))["records"]
    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert len(resolution_records) == len(skill_cfg["handoff_chain"])
    assert len(output_records) == len(skill_cfg["handoff_chain"])
    assert all(record["data"]["live_execution_status"] == "executed" for record in resolution_records.values())
    assert all(record["data"]["executed_tool_ids"] for record in output_records.values())
    assert all(record["data"]["live_tool_results"] for record in output_records.values())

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

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["live_execution_status"] == "not_applicable" for record in output_records.values())
    assert all(record["data"]["live_tool_results"] == [] for record in output_records.values())
    assert all(record["data"]["executed_tool_ids"] == [] for record in output_records.values())

    log_payload = json.loads((instance_root / "logs" / "session-logs" / f"{dispatch_result.run_id}.json").read_text(encoding="utf-8"))
    assert log_payload["execution"]["blocked_by_tooling"] is True


def test_execute_workflow_degrades_when_live_tool_probe_fails(tmp_path, monkeypatch) -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nlive probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    real_execute_live_tool_result = tool_broker_mod._execute_live_tool_result

    def failing_execute_live_tool_result(
        row: dict[str, Any],
        *,
        root: Path | None = None,
        allowed_roots: list[Path] | None = None,
    ) -> dict[str, Any]:
        if str(row.get("kind", "")).strip() == "vcs":
            raise RuntimeError("git executable missing")
        return real_execute_live_tool_result(row, root=root, allowed_roots=allowed_roots)

    monkeypatch.setattr(tool_broker_mod, "_execute_live_tool_result", failing_execute_live_tool_result)

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Live Probe Failure Forge",
    )
    base_skill = instance_skills["skills"][0]
    allowed_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "vcs"
    )
    allowed_tool_capabilities = next(
        [str(item).strip() for item in row.get("capabilities", []) if str(item).strip()]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["id"] == allowed_tool_id
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "preferred",
            "allowed_tool_ids": [allowed_tool_id],
            "preferred_tool_ids": [allowed_tool_id],
            "required_tool_ids": [],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Force a live tooling probe failure",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Force a live tooling probe failure",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["tooling_status"] == "degraded"
    assert any(session["live_execution_status"] == "degraded" for session in run_record["data"]["tooling_sessions"])
    assert any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])
    assert all(allowed_tool_id not in session["allowed_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(allowed_tool_id not in session["ready_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(
        capability not in session["available_capabilities"]
        for session in run_record["data"]["tooling_sessions"]
        for capability in allowed_tool_capabilities
    )

    backlog_records = json.loads(ctx.view_path("backlog_item").read_text(encoding="utf-8"))["records"]
    assert backlog_records
    incidents = list_incidents(ctx, run_id=dispatch_result.run_id)
    assert incidents
    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert all(record["data"]["live_execution_status"] == "degraded" for record in output_records.values())
    assert any(
        any(result["status"] == "error" for result in record["data"]["live_tool_results"])
        for record in output_records.values()
    )


def test_execute_workflow_blocks_when_required_live_tool_probe_fails(tmp_path, monkeypatch) -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-required-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nrequired live probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    real_execute_live_tool_result = tool_broker_mod._execute_live_tool_result

    def failing_execute_live_tool_result(
        row: dict[str, Any],
        *,
        root: Path | None = None,
        allowed_roots: list[Path] | None = None,
    ) -> dict[str, Any]:
        if str(row.get("kind", "")).strip() == "vcs":
            raise RuntimeError("git executable missing")
        return real_execute_live_tool_result(row, root=root, allowed_roots=allowed_roots)

    monkeypatch.setattr(tool_broker_mod, "_execute_live_tool_result", failing_execute_live_tool_result)

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Required Live Probe Failure Forge",
    )
    base_skill = instance_skills["skills"][0]
    required_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "vcs"
    )
    required_tool_capabilities = next(
        [str(item).strip() for item in row.get("capabilities", []) if str(item).strip()]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["id"] == required_tool_id
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "required",
            "allowed_tool_ids": [required_tool_id],
            "preferred_tool_ids": [],
            "required_tool_ids": [required_tool_id],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Require a live vcs probe that fails",
        root=root,
        runtime_layout=layout,
    )

    with pytest.raises(ToolBrokerBlockedError, match="Tooling blocked run"):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="Require a live vcs probe that fails",
            run_id=dispatch_result.run_id,
            client=FakeClient(),
            runtime_layout=layout,
        )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] == "blocked"
    assert run_record["data"]["review_status"] == "blocked"
    assert run_record["data"]["tooling_status"] == "blocked"
    assert run_record["data"]["policy_check_results"]["tooling_blocked"] is True
    assert any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])
    assert all(required_tool_id not in session["allowed_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(required_tool_id not in session["ready_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(
        capability not in session["available_capabilities"]
        for session in run_record["data"]["tooling_sessions"]
        for capability in required_tool_capabilities
    )

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["status"] == "blocked" for record in output_records.values())
    assert any(
        any(result["status"] == "error" for result in record["data"]["live_tool_results"])
        for record in output_records.values()
    )


def test_execute_workflow_blocks_when_live_probe_failure_removes_required_capability(tmp_path, monkeypatch) -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-required-capability-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nrequired capability live probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    real_execute_live_tool_result = tool_broker_mod._execute_live_tool_result

    def failing_execute_live_tool_result(
        row: dict[str, Any],
        *,
        root: Path | None = None,
        allowed_roots: list[Path] | None = None,
    ) -> dict[str, Any]:
        if str(row.get("kind", "")).strip() == "vcs":
            raise RuntimeError("git executable missing")
        return real_execute_live_tool_result(row, root=root, allowed_roots=allowed_roots)

    monkeypatch.setattr(tool_broker_mod, "_execute_live_tool_result", failing_execute_live_tool_result)

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Required Capability Live Probe Failure Forge",
    )
    base_skill = instance_skills["skills"][0]
    required_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "vcs"
    )
    required_tool_capability = next(
        capability
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["id"] == required_tool_id
        for capability in [str(item).strip() for item in row.get("capabilities", []) if str(item).strip()]
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "preferred",
            "allowed_tool_ids": [required_tool_id],
            "preferred_tool_ids": [required_tool_id],
            "required_tool_ids": [],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [required_tool_capability],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Require a tool capability that disappears after a live probe failure",
        root=root,
        runtime_layout=layout,
    )

    with pytest.raises(ToolBrokerBlockedError, match="Tooling blocked run"):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="Require a tool capability that disappears after a live probe failure",
            run_id=dispatch_result.run_id,
            client=FakeClient(),
            runtime_layout=layout,
        )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] == "blocked"
    assert run_record["data"]["review_status"] == "blocked"
    assert run_record["data"]["tooling_status"] == "blocked"
    assert run_record["data"]["policy_check_results"]["tooling_blocked"] is True
    assert any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])
    assert any(
        f"missing_required_capabilities:{required_tool_capability}" == reason
        for reason in run_record["data"]["tooling_blocking_reasons"]
    )
    assert any(
        required_tool_capability in session["missing_required_capabilities"]
        for session in run_record["data"]["tooling_sessions"]
    )
    assert all(required_tool_id not in session["allowed_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(required_tool_id not in session["ready_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(
        required_tool_capability not in session["available_capabilities"]
        for session in run_record["data"]["tooling_sessions"]
    )

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["status"] == "blocked" for record in output_records.values())
    assert any(
        any(result["status"] == "error" for result in record["data"]["live_tool_results"])
        for record in output_records.values()
    )


def test_execute_workflow_blocks_required_vcs_when_git_binary_is_missing(tmp_path, monkeypatch) -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-git-missing-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\ngit missing probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    real_subprocess_run = tool_broker_mod.subprocess.run

    def missing_git_run(args, *pargs, **kwargs):
        if args and args[0] == "git":
            raise FileNotFoundError("git executable missing")
        return real_subprocess_run(args, *pargs, **kwargs)

    monkeypatch.setattr(tool_broker_mod.subprocess, "run", missing_git_run)

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Required Git Missing Probe Forge",
    )
    base_skill = instance_skills["skills"][0]
    required_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "vcs"
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "required",
            "allowed_tool_ids": [required_tool_id],
            "preferred_tool_ids": [],
            "required_tool_ids": [required_tool_id],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Require a vcs tool when git is unavailable",
        root=root,
        runtime_layout=layout,
    )
    with pytest.raises(ToolBrokerBlockedError, match="Tooling blocked run"):
        execute_workflow(
            repo_root=root,
            company_cfg=instance_company,
            skill_cfg=skill_cfg,
            department=skill_cfg["department"],
            objective="Require a vcs tool when git is unavailable",
            run_id=dispatch_result.run_id,
            client=FakeClient(),
            runtime_layout=layout,
        )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] == "blocked"
    assert run_record["data"]["tooling_status"] == "blocked"
    assert any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])
    assert any(session["live_execution_status"] == "skipped" for session in run_record["data"]["tooling_sessions"])

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["status"] == "blocked" for record in output_records.values())
    assert all(
        any(
            result["tool_id"] == required_tool_id
            and result["status"] == "skipped"
            and result["reason"] == "unsupported_live_probe_runtime"
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )


def test_execute_workflow_allows_required_vcs_when_git_status_times_out(tmp_path, monkeypatch) -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-git-timeout-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\ngit timeout probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    real_subprocess_run = tool_broker_mod.subprocess.run

    def timeout_git_status(args, *pargs, **kwargs):
        if args == ["git", "status", "--short", "--branch"]:
            raise subprocess.TimeoutExpired(cmd=args, timeout=kwargs.get("timeout", 0))
        return real_subprocess_run(args, *pargs, **kwargs)

    monkeypatch.setattr(tool_broker_mod.subprocess, "run", timeout_git_status)

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Required Git Timeout Probe Forge",
    )
    base_skill = instance_skills["skills"][0]
    required_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "vcs"
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "required",
            "allowed_tool_ids": [required_tool_id],
            "preferred_tool_ids": [],
            "required_tool_ids": [required_tool_id],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Require a vcs tool when git status exceeds the live probe timeout",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Require a vcs tool when git status exceeds the live probe timeout",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] != "blocked"
    assert run_record["data"]["tooling_status"] == "ready"
    assert all(session["live_execution_status"] == "executed" for session in run_record["data"]["tooling_sessions"])
    assert not any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["status"] == "ready" for record in output_records.values())
    assert all(
        any(
            result["tool_id"] == required_tool_id
            and result["status"] == "executed"
            and result["result"].get("status_timed_out") is True
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )


def test_execute_workflow_allows_required_tools_without_live_probe_adapters(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-unsupported-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nunsupported live probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Required Unsupported Probe Forge",
    )
    base_skill = instance_skills["skills"][0]
    required_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "search"
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "required",
            "allowed_tool_ids": [required_tool_id],
            "preferred_tool_ids": [],
            "required_tool_ids": [required_tool_id],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Require a live search probe without an adapter",
        root=root,
        runtime_layout=layout,
    )

    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Require a live search probe without an adapter",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] != "blocked"
    assert run_record["data"]["tooling_status"] == "ready"
    assert all(session["live_execution_status"] == "skipped" for session in run_record["data"]["tooling_sessions"])
    assert not any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["status"] == "ready" for record in output_records.values())
    assert all(
        any(
            result["tool_id"] == required_tool_id
            and result["status"] == "skipped"
            and result["reason"] == "unsupported_live_probe_kind"
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )


def test_execute_workflow_strict_runs_ignore_unsupported_kinds_when_supported_probes_succeed(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-mixed-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nmixed live probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Strict Mixed Probe Forge",
    )
    base_skill = instance_skills["skills"][0]
    probeable_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "workspace_io"
    )
    unsupported_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] in {"shell", "editor", "search", "analysis", "browser"}
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "required",
            "allowed_tool_ids": [probeable_tool_id, unsupported_tool_id],
            "preferred_tool_ids": [],
            "required_tool_ids": [probeable_tool_id],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Require mixed probeable and unsupported strict tools",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Require mixed probeable and unsupported strict tools",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] != "blocked"
    assert run_record["data"]["tooling_status"] == "ready"
    assert all(session["live_execution_status"] == "executed" for session in run_record["data"]["tooling_sessions"])

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["status"] == "ready" for record in output_records.values())
    assert all(
        any(
            result["tool_id"] == probeable_tool_id
            and result["status"] == "executed"
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )
    assert all(
        any(
            result["tool_id"] == unsupported_tool_id
            and result["status"] == "skipped"
            and result["reason"] == "unsupported_live_probe_kind"
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )


def test_execute_workflow_allows_required_unsupported_tools_on_availability_only_path(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-mixed-required-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nmixed required live probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Strict Required Unsupported Probe Forge",
    )
    base_skill = instance_skills["skills"][0]
    probeable_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "workspace_io"
    )
    unsupported_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] in {"shell", "editor", "search", "analysis", "browser"}
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "required",
            "allowed_tool_ids": [probeable_tool_id, unsupported_tool_id],
            "preferred_tool_ids": [],
            "required_tool_ids": [probeable_tool_id, unsupported_tool_id],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Require an unsupported tool inside a strict mixed policy",
        root=root,
        runtime_layout=layout,
    )

    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Require an unsupported tool inside a strict mixed policy",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] != "blocked"
    assert run_record["data"]["tooling_status"] == "ready"
    assert all(session["live_execution_status"] == "executed" for session in run_record["data"]["tooling_sessions"])
    assert not any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])


def test_execute_workflow_allows_best_effort_runs_with_required_unsupported_tools(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-best-effort-required-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nbest effort required live probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Best Effort Required Unsupported Probe Forge",
    )
    base_skill = instance_skills["skills"][0]
    required_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] in {"shell", "editor", "search", "analysis", "browser"}
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "best_effort",
            "allowed_tool_ids": [required_tool_id],
            "preferred_tool_ids": [required_tool_id],
            "required_tool_ids": [required_tool_id],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Require an unsupported tool inside a best-effort policy",
        root=root,
        runtime_layout=layout,
    )

    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Require an unsupported tool inside a best-effort policy",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] != "blocked"
    assert run_record["data"]["tooling_status"] == "ready"
    assert all(session["live_execution_status"] == "skipped" for session in run_record["data"]["tooling_sessions"])
    assert not any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])


def test_execute_workflow_degrades_when_allowed_tool_ids_match_no_registered_tools(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-allowlist-mismatch-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nallowlist mismatch turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Allowlist Mismatch Forge",
    )
    base_skill = instance_skills["skills"][0]
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "best_effort",
            "allowed_tool_ids": ["tool-missing-from-catalog"],
            "preferred_tool_ids": [],
            "required_tool_ids": [],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Surface an unmatched allowlist entry instead of silently clearing tooling",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Surface an unmatched allowlist entry instead of silently clearing tooling",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] != "blocked"
    assert run_record["data"]["tooling_status"] == "degraded"
    assert run_record["data"]["tooling_sessions"]
    assert all(session["status"] == "degraded" for session in run_record["data"]["tooling_sessions"])
    assert all(session["allowed_tool_ids"] == [] for session in run_record["data"]["tooling_sessions"])
    assert all(session["resolution"]["candidate_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(session["blocked_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(
        any(row["reasons"] == ["filtered_by_allowed_tool_ids"] for row in session["resolution"]["blocked_tools"])
        for session in run_record["data"]["tooling_sessions"]
    )


def test_execute_workflow_strict_runs_degrade_when_optional_live_probe_fails(tmp_path, monkeypatch) -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-live-probe-strict-optional-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nstrict optional live probe turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    real_execute_live_tool_result = tool_broker_mod._execute_live_tool_result

    def failing_execute_live_tool_result(
        row: dict[str, Any],
        *,
        root: Path | None = None,
        allowed_roots: list[Path] | None = None,
    ) -> dict[str, Any]:
        if str(row.get("kind", "")).strip() == "vcs":
            raise RuntimeError("git executable missing")
        return real_execute_live_tool_result(row, root=root, allowed_roots=allowed_roots)

    monkeypatch.setattr(tool_broker_mod, "_execute_live_tool_result", failing_execute_live_tool_result)

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Strict Optional Live Probe Failure Forge",
    )
    base_skill = instance_skills["skills"][0]
    required_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "workspace_io"
    )
    optional_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "vcs"
    )
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "required",
            "allowed_tool_ids": [required_tool_id, optional_tool_id],
            "preferred_tool_ids": [required_tool_id, optional_tool_id],
            "required_tool_ids": [required_tool_id],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
            "allow_degraded_tools": False,
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Require a workspace probe while letting an optional vcs probe fail",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Require a workspace probe while letting an optional vcs probe fail",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["completion_state"] != "blocked"
    assert run_record["data"]["tooling_status"] == "degraded"
    assert any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])
    assert all(required_tool_id in session["allowed_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(required_tool_id in session["ready_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(optional_tool_id not in session["allowed_tool_ids"] for session in run_record["data"]["tooling_sessions"])
    assert all(optional_tool_id not in session["ready_tool_ids"] for session in run_record["data"]["tooling_sessions"])

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["status"] == "degraded" for record in output_records.values())
    assert all(
        any(
            result["tool_id"] == required_tool_id
            and result["status"] == "executed"
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )
    assert all(
        any(
            result["tool_id"] == optional_tool_id
            and result["status"] == "error"
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )


def test_execute_live_tool_result_errors_for_missing_local_targets(tmp_path) -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    missing_target = (tmp_path / "missing-local-target").as_posix()
    workspace_result = tool_broker_mod._execute_live_tool_result(
        {
            "tool_id": "tool-live-workspace",
            "kind": "workspace_io",
            "binding_target": missing_target,
        }
    )
    vcs_result = tool_broker_mod._execute_live_tool_result(
        {
            "tool_id": "tool-live-vcs",
            "kind": "vcs",
            "binding_target": missing_target,
        }
    )

    assert workspace_result["status"] == "error"
    assert workspace_result["reason"] == "binding_target_missing"
    assert vcs_result["status"] == "error"
    assert vcs_result["reason"] == "binding_target_missing"


def test_execute_live_tool_result_normalizes_windows_binding_targets() -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    root = repo_root().resolve()
    root_posix = root.as_posix()
    if len(root_posix) >= 4 and root_posix.startswith("/mnt/") and root_posix[5].isalpha() and root_posix[6] == "/":
        windows_target = f"{root_posix[5].upper()}:/{root_posix[7:]}"
    else:
        windows_target = root_posix

    workspace_result = tool_broker_mod._execute_live_tool_result(
        {
            "tool_id": "tool-live-workspace",
            "kind": "workspace_io",
            "binding_target": windows_target,
        }
    )
    vcs_result = tool_broker_mod._execute_live_tool_result(
        {
            "tool_id": "tool-live-vcs",
            "kind": "vcs",
            "binding_target": windows_target,
        }
    )

    assert workspace_result["status"] == "executed"
    assert workspace_result["binding_target"] == root_posix
    assert vcs_result["status"] == "executed"
    assert vcs_result["binding_target"] == root_posix


def test_execute_live_tool_result_rejects_targets_outside_runtime_root(tmp_path) -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    runtime_root = tmp_path / "materialized-runtime"
    runtime_root.mkdir()
    outside_root = tmp_path / "outside-runtime"
    outside_root.mkdir()

    workspace_result = tool_broker_mod._execute_live_tool_result(
        {
            "tool_id": "tool-live-workspace",
            "kind": "workspace_io",
            "binding_target": outside_root.as_posix(),
        },
        root=runtime_root,
    )
    vcs_result = tool_broker_mod._execute_live_tool_result(
        {
            "tool_id": "tool-live-vcs",
            "kind": "vcs",
            "binding_target": "../outside-runtime",
        },
        root=runtime_root,
    )

    assert workspace_result["status"] == "error"
    assert workspace_result["reason"] == "binding_target_outside_runtime_root"
    assert workspace_result["allowed_root"] == runtime_root.resolve().as_posix()
    assert vcs_result["status"] == "error"
    assert vcs_result["reason"] == "binding_target_outside_runtime_root"
    assert vcs_result["binding_target"] == outside_root.resolve().as_posix()


def test_execute_live_tool_result_preserves_remote_binding_targets_for_unsupported_kinds() -> None:
    from opentower_cli import tool_broker as tool_broker_mod

    browser_result = tool_broker_mod._execute_live_tool_result(
        {
            "tool_id": "tool-live-browser",
            "kind": "browser",
            "binding_target": "external://browser-docs",
        }
    )
    search_result = tool_broker_mod._execute_live_tool_result(
        {
            "tool_id": "tool-live-search",
            "kind": "search",
            "binding_target": "external://search-index",
        }
    )

    assert browser_result["status"] == "skipped"
    assert browser_result["binding_target"] == "external://browser-docs"
    assert search_result["status"] == "skipped"
    assert search_result["binding_target"] == "external://search-index"


def test_execute_workflow_resolves_relative_live_targets_from_company_root(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-relative-target-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nrelative target turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Relative Live Target Forge",
    )
    workspace_tool = next(
        row for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "workspace_io"
    )
    tool_id = workspace_tool["id"]
    relative_target = Path("relative-live-workspace")
    (instance_root / relative_target).mkdir(parents=True, exist_ok=True)
    definition = next(row for row in instance_company["tooling"]["tool_definitions"] if row["tool_id"] == tool_id)
    binding = next(row for row in instance_company["tooling"]["tool_bindings"] if row["tool_id"] == tool_id)
    binding["binding_target"] = relative_target.as_posix()
    definition["binding"]["binding_target"] = relative_target.as_posix()

    base_skill = instance_skills["skills"][0]
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "best_effort",
            "allow_degraded_tools": False,
            "allowed_tool_ids": [tool_id],
            "required_tool_ids": [],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Resolve relative live targets from the company root",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Resolve relative live targets from the company root",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    expected_target = (instance_root / relative_target).resolve().as_posix()
    assert all(record["data"]["status"] == "ready" for record in output_records.values())
    assert all(
        any(
            result["tool_id"] == tool_id
            and result["status"] == "executed"
            and result["binding_target"] == expected_target
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )


def test_execute_workflow_skips_live_probe_for_allowed_degraded_tool(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-degraded-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\ndegraded tool turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Allowed Degraded Tool Forge",
    )
    degraded_tool = next(
        row for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] in {"workspace_io", "vcs"}
    )
    tool_id = degraded_tool["id"]
    definition = next(row for row in instance_company["tooling"]["tool_definitions"] if row["tool_id"] == tool_id)
    binding = next(row for row in instance_company["tooling"]["tool_bindings"] if row["tool_id"] == tool_id)
    readiness = next(row for row in instance_company["tooling"]["tool_readiness"] if row["tool_id"] == tool_id)
    binding["binding_state"] = "degraded"
    binding["missing_requirements"] = ["binding_stale"]
    readiness["status"] = "degraded"
    readiness["missing_requirements"] = ["binding_stale"]
    definition["binding"]["binding_state"] = "degraded"
    definition["binding"]["missing_requirements"] = ["binding_stale"]
    definition["readiness"]["status"] = "degraded"
    definition["readiness"]["missing_requirements"] = ["binding_stale"]

    base_skill = instance_skills["skills"][0]
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "best_effort",
            "allow_degraded_tools": True,
            "allowed_tool_ids": [tool_id],
            "required_tool_ids": [],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Allow degraded tooling without executing live probes",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Allow degraded tooling without executing live probes",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["tooling_status"] == "degraded"
    assert all(session["live_execution_status"] == "skipped" for session in run_record["data"]["tooling_sessions"])

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["live_execution_status"] == "skipped" for record in output_records.values())
    assert all(
        any(
            result["tool_id"] == tool_id
            and result["status"] == "skipped"
            and result["reason"] == "degraded_tool_not_executed"
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )
    assert all(
        all(
            result["status"] != "executed"
            for result in record["data"]["live_tool_results"]
            if result["tool_id"] == tool_id
        )
        for record in output_records.values()
    )


def test_execute_workflow_degrades_when_live_workspace_target_is_missing(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-tooling-missing-target-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\nmissing target turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 60, "output_tokens": 25},
                raw={},
            )

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Missing Live Target Forge",
    )
    workspace_tool = next(
        row for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "workspace_io"
    )
    tool_id = workspace_tool["id"]
    definition = next(row for row in instance_company["tooling"]["tool_definitions"] if row["tool_id"] == tool_id)
    binding = next(row for row in instance_company["tooling"]["tool_bindings"] if row["tool_id"] == tool_id)
    binding["binding_target"] = "missing-live-workspace"
    definition["binding"]["binding_target"] = binding["binding_target"]

    base_skill = instance_skills["skills"][0]
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "best_effort",
            "allow_degraded_tools": False,
            "allowed_tool_ids": [tool_id],
            "required_tool_ids": [],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
        },
    }
    layout = instance_runtime_layout(instance_root)
    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Degrade when a ready live workspace target is missing",
        root=root,
        runtime_layout=layout,
    )
    execute_workflow(
        repo_root=root,
        company_cfg=instance_company,
        skill_cfg=skill_cfg,
        department=skill_cfg["department"],
        objective="Degrade when a ready live workspace target is missing",
        run_id=dispatch_result.run_id,
        client=FakeClient(),
        runtime_layout=layout,
    )

    ctx = load_or_init_kernel(layout, instance_company)
    run_record = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{dispatch_result.run_id}"]
    assert run_record["data"]["tooling_status"] == "degraded"
    assert all(session["live_execution_status"] == "degraded" for session in run_record["data"]["tooling_sessions"])
    assert any("live_probe_failed:" in reason for reason in run_record["data"]["tooling_blocking_reasons"])

    output_records = json.loads(ctx.view_path("tool_output_record").read_text(encoding="utf-8"))["records"]
    assert output_records
    assert all(record["data"]["live_execution_status"] == "degraded" for record in output_records.values())
    assert all(
        any(
            result["tool_id"] == tool_id
            and result["status"] == "error"
            and result["reason"] == "binding_target_missing"
            for result in record["data"]["live_tool_results"]
        )
        for record in output_records.values()
    )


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


def test_openai_compatible_provider_status_from_repo_auth_json(tmp_path, monkeypatch) -> None:
    (tmp_path / "auth.json").write_text(
        json.dumps(
            {
                "OPENTOWER_MODEL_PROVIDER": "openai-compatible",
                "OPENTOWER_OPENAI_MODEL": "deepseek-chat",
                "OPENAI_BASE_URL": "https://api.deepseek.com/v1",
                "OPENAI_API_KEY": "sk-deepseek",
            }
        ),
        encoding="utf-8-sig",
    )
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))
    monkeypatch.delenv("OPENTOWER_MODEL_PROVIDER", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    status = provider_status()

    assert status.provider == "openai-compatible"
    assert status.execute_ready is True
    assert status.api_key_present is True
    assert status.configured_model == "deepseek-chat"
    assert status.api_url == "https://api.deepseek.com/v1/chat/completions"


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


def test_openai_compatible_messages_client_reads_repo_auth_json(tmp_path, monkeypatch) -> None:
    observed: dict[str, Any] = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "id": "chatcmpl-deepseek",
                    "model": "deepseek-chat",
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": "deepseek reply"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 41,
                        "completion_tokens": 9,
                        "total_tokens": 50,
                    },
                }
            ).encode("utf-8")

    def _fake_urlopen(req, timeout=0):
        observed["url"] = req.full_url
        observed["body"] = json.loads(req.data.decode("utf-8"))
        observed["headers"] = dict(req.header_items())
        observed["timeout"] = timeout
        return FakeResponse()

    (tmp_path / "auth.json").write_text(
        json.dumps(
            {
                "OPENTOWER_OPENAI_MODEL": "deepseek-chat",
                "OPENAI_BASE_URL": "https://api.deepseek.com/v1",
                "OPENAI_API_KEY": "sk-deepseek",
            }
        ),
        encoding="utf-8-sig",
    )
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))
    monkeypatch.delenv("OPENTOWER_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("opentower_cli.openai_compatible_client.request.urlopen", _fake_urlopen)

    client = OpenAICompatibleMessagesClient()
    response = client.create_message(
        system="system prompt",
        user_text="user prompt",
        max_tokens=64,
        temperature=0.1,
    )

    assert observed["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert observed["body"]["model"] == "deepseek-chat"
    assert observed["headers"]["Authorization"] == "Bearer sk-deepseek"
    assert response.text == "deepseek reply"
    assert response.usage["input_tokens"] == 41
    assert response.usage["output_tokens"] == 9


def test_anthropic_messages_client_normalizes_base_url() -> None:
    client = AnthropicMessagesClient(
        api_key="sk-ant",
        api_url="https://api.anthropic.com/v1",
    )

    assert client.api_url == "https://api.anthropic.com/v1/messages"


def test_provider_status_cli(capsys, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))
    monkeypatch.delenv("OPENTOWER_MODEL_PROVIDER", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    rc = cli_mod.main(["provider-status"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "provider: anthropic" in captured.out
    assert "execute_ready: false" in captured.out


def test_provider_status_cli_uses_repo_auth_json(capsys, monkeypatch, tmp_path) -> None:
    (tmp_path / "auth.json").write_text(
        json.dumps(
            {
                "OPENTOWER_MODEL_PROVIDER": "openai-compatible",
                "OPENTOWER_OPENAI_MODEL": "deepseek-chat",
                "OPENAI_BASE_URL": "https://api.deepseek.com/v1",
                "OPENAI_API_KEY": "sk-deepseek",
            }
        ),
        encoding="utf-8-sig",
    )
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: tmp_path)
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))
    monkeypatch.delenv("OPENTOWER_MODEL_PROVIDER", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENTOWER_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    rc = cli_mod.main(["provider-status"])
    captured = capsys.readouterr()

    assert rc == 0
    assert "provider: openai-compatible" in captured.out
    assert "configured_model: deepseek-chat" in captured.out
    assert "api_url: https://api.deepseek.com/v1/chat/completions" in captured.out
    assert "execute_ready: true" in captured.out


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
    from types import SimpleNamespace

    class _Execution:
        def __init__(self) -> None:
            self.transcript_file = tmp_path / "transcript.md"
            self.final_output_file = tmp_path / "final.md"
            self.group_chat_file = tmp_path / "group-chat.md"

    observed: dict[str, str] = {}

    def fake_dispatch_and_maybe_execute(
        *,
        root: Path,
        department: str,
        skill_id: str,
        objective: str,
        runtime=None,
        execute: bool = False,
        **_: Any,
    ):
        observed["provider"] = cli_mod.os.environ.get("OPENTOWER_MODEL_PROVIDER", "")
        observed["model"] = cli_mod.os.environ.get("OPENTOWER_OPENAI_MODEL", "")
        observed["api_base_url"] = cli_mod.os.environ.get("OPENTOWER_OPENAI_BASE_URL", "")
        observed["preferred_api_key"] = cli_mod.os.environ.get("OPENTOWER_OPENAI_API_KEY", "")
        observed["api_key"] = cli_mod.os.environ.get("OPENAI_API_KEY", "")
        return SimpleNamespace(
            dispatch_result=SimpleNamespace(
                run_id="run-provider-override",
                department=department,
                skill_id=skill_id,
                phase="design",
                selected_family="interactive_product_studio",
                loop_id="game:design",
                stage_id="design",
                cycle_id="game:design:run-provider-override",
                agents=["game-lead"],
                handoff_chain=["game-lead"],
                escalation_path=["ceo"],
                acceptance_checks=["loop_clarity"],
                log_file=tmp_path / "dispatch.log",
            ),
            execution_result=_Execution() if execute else None,
        )

    monkeypatch.setenv("OPENTOWER_OPENAI_API_KEY", "stale-key")
    monkeypatch.setattr(
        cli_mod,
        "provider_status",
        lambda: SimpleNamespace(provider="openai-compatible", configured_model="qwen3.5:397b-cloud"),
    )
    monkeypatch.setattr(cli_mod, "dispatch_and_maybe_execute", fake_dispatch_and_maybe_execute)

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


def test_shell_command_text_leaves_simple_posix_paths_unquoted() -> None:
    assert _shell_command_text("/c/Users/alice/.codex/skills/humanize/scripts/rlcr-stop-gate.sh") == "/c/Users/alice/.codex/skills/humanize/scripts/rlcr-stop-gate.sh"


def test_shell_command_text_quotes_paths_with_spaces() -> None:
    assert _shell_command_text("/c/Users/Alice/My Skills/setup-rlcr-loop.sh", "--plan", "plans/My Plan.md") == "'/c/Users/Alice/My Skills/setup-rlcr-loop.sh' --plan 'plans/My Plan.md'"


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


def _init_live_humanize_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "humanize-live"
    (repo / "plans").mkdir(parents=True)
    (repo / ".gitignore").write_text(".humanize/\n", encoding="utf-8")
    (repo / "plans" / "plan.md").write_text(
        "# Plan\n\n"
        "## Goal\n"
        "Exercise the Windows humanize setup/gate path.\n\n"
        "## Acceptance Criteria\n"
        "- Command completes.\n"
        "- Loop files are created.\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, text=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True, text=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True, capture_output=True, text=True)
    subprocess.run(["git", "add", ".gitignore", "plans/plan.md"], cwd=repo, check=True, capture_output=True, text=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True, text=True)
    return repo


def _live_cli_env(repo: Path, fake_bin: Path | None = None) -> dict[str, str]:
    env = os.environ.copy()
    runtime_root = repo_root() / "runtime"
    env["PYTHONPATH"] = str(runtime_root)
    env["OPENTOWER_REPO_ROOT"] = str(repo)
    if fake_bin is not None:
        env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    return env


def _write_fake_codex(fake_bin: Path) -> None:
    fake_bin.mkdir(parents=True, exist_ok=True)
    (fake_bin / "codex.cmd").write_text(
        "@echo off\r\n"
        "setlocal enabledelayedexpansion\r\n"
        "set MODE=\r\n"
        ":scan\r\n"
        "if \"%~1\"==\"\" goto done\r\n"
        "if /I \"%~1\"==\"exec\" set MODE=exec\r\n"
        "if /I \"%~1\"==\"review\" set MODE=review\r\n"
        "shift\r\n"
        "goto scan\r\n"
        ":done\r\n"
        "if /I \"%MODE%\"==\"exec\" (\r\n"
        "  echo COMPLETE\r\n"
        "  exit /b 0\r\n"
        ")\r\n"
        "if /I \"%MODE%\"==\"review\" exit /b 0\r\n"
        "exit /b 0\r\n",
        encoding="utf-8",
    )


def _write_slow_fake_codex(fake_bin: Path) -> None:
    fake_bin.mkdir(parents=True, exist_ok=True)
    (fake_bin / "codex.cmd").write_text(
        "@echo off\r\n"
        "setlocal enabledelayedexpansion\r\n"
        "set MODE=\r\n"
        ":scan\r\n"
        "if \"%~1\"==\"\" goto done\r\n"
        "if /I \"%~1\"==\"exec\" set MODE=exec\r\n"
        "if /I \"%~1\"==\"review\" set MODE=review\r\n"
        "shift\r\n"
        "goto scan\r\n"
        ":done\r\n"
        "powershell -NoProfile -Command \"Start-Sleep -Seconds 2\" >nul 2>nul\r\n"
        "if /I \"%MODE%\"==\"exec\" (\r\n"
        "  echo COMPLETE\r\n"
        "  exit /b 0\r\n"
        ")\r\n"
        "if /I \"%MODE%\"==\"review\" exit /b 0\r\n"
        "exit /b 0\r\n",
        encoding="utf-8",
    )


def _replace_state_value(state_path: Path, key: str, value: str) -> None:
    text = state_path.read_text(encoding="utf-8")
    state_path.write_text(re.sub(rf"^{re.escape(key)}: .*$", f"{key}: {value}", text, flags=re.MULTILINE), encoding="utf-8")


def test_windows_humanize_setup_rlcr_runs_via_python_subprocess(tmp_path) -> None:
    if os.name != "nt":
        pytest.skip("Windows-specific RLCR subprocess coverage")

    repo = _init_live_humanize_repo(tmp_path)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "opentower_cli",
            "humanize-setup-rlcr",
            "--plan",
            "plans/plan.md",
            "--track-plan-file",
            "--skip-quiz",
        ],
        cwd=repo,
        env=_live_cli_env(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )

    assert proc.returncode == 0, proc.stderr or proc.stdout
    loop_dirs = sorted((repo / ".humanize" / "rlcr").glob("*"))
    assert len(loop_dirs) == 1
    assert (loop_dirs[0] / "state.md").exists()
    assert (loop_dirs[0] / "round-0-prompt.md").exists()
    assert "start-rlcr-loop activated" in proc.stdout


def test_windows_humanize_gate_completes_via_python_subprocess(tmp_path) -> None:
    if os.name != "nt":
        pytest.skip("Windows-specific RLCR subprocess coverage")

    repo = _init_live_humanize_repo(tmp_path)
    fake_bin = tmp_path / "fake-bin"
    _write_fake_codex(fake_bin)

    setup_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "opentower_cli",
            "humanize-setup-rlcr",
            "--plan",
            "plans/plan.md",
            "--track-plan-file",
            "--skip-quiz",
        ],
        cwd=repo,
        env=_live_cli_env(repo, fake_bin),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert setup_proc.returncode == 0, setup_proc.stderr or setup_proc.stdout

    loop_dir = next((repo / ".humanize" / "rlcr").glob("*"))
    (loop_dir / "round-0-summary.md").write_text(
        "# Round 0 Summary\n\n"
        "## Work Completed\n"
        "- Completed the disposable Windows gate smoke path.\n\n"
        "## Files Changed\n"
        "- none\n\n"
        "## Validation\n"
        "- fake codex review in subprocess\n\n"
        "## Remaining Items\n"
        "- none\n\n"
        "## BitLesson Delta\n"
        "Action: none\n"
        "Lesson ID(s): NONE\n"
        "Notes: no project-specific lesson update was needed\n",
        encoding="utf-8",
    )

    gate_proc = subprocess.run(
        [sys.executable, "-m", "opentower_cli", "humanize-gate"],
        cwd=repo,
        env=_live_cli_env(repo, fake_bin),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )

    assert gate_proc.returncode == 0, gate_proc.stderr or gate_proc.stdout
    assert "ALLOW: stop gate passed." in gate_proc.stdout
    assert (loop_dir / "complete-state.md").exists()


def test_windows_humanize_gate_skip_impl_starts_in_review_phase(tmp_path) -> None:
    if os.name != "nt":
        pytest.skip("Windows-specific RLCR subprocess coverage")

    repo = _init_live_humanize_repo(tmp_path)
    fake_bin = tmp_path / "fake-bin-skip-impl"
    _write_fake_codex(fake_bin)

    setup_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "opentower_cli",
            "humanize-setup-rlcr",
            "--plan",
            "plans/plan.md",
            "--track-plan-file",
            "--skip-impl",
            "--skip-quiz",
        ],
        cwd=repo,
        env=_live_cli_env(repo, fake_bin),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert setup_proc.returncode == 0, setup_proc.stderr or setup_proc.stdout

    loop_dir = next((repo / ".humanize" / "rlcr").glob("*"))
    assert (loop_dir / ".review-phase-started").exists()

    gate_proc = subprocess.run(
        [sys.executable, "-m", "opentower_cli", "humanize-gate"],
        cwd=repo,
        env=_live_cli_env(repo, fake_bin),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )

    assert gate_proc.returncode == 0, gate_proc.stderr or gate_proc.stdout
    assert "ALLOW: stop gate passed." in gate_proc.stdout
    assert (loop_dir / "complete-state.md").exists()


def test_windows_humanize_gate_reports_codex_timeout(tmp_path) -> None:
    if os.name != "nt":
        pytest.skip("Windows-specific RLCR subprocess coverage")

    repo = _init_live_humanize_repo(tmp_path)
    fake_bin = tmp_path / "fake-bin-timeout"
    _write_slow_fake_codex(fake_bin)

    setup_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "opentower_cli",
            "humanize-setup-rlcr",
            "--plan",
            "plans/plan.md",
            "--track-plan-file",
            "--skip-quiz",
        ],
        cwd=repo,
        env=_live_cli_env(repo, fake_bin),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert setup_proc.returncode == 0, setup_proc.stderr or setup_proc.stdout

    loop_dir = next((repo / ".humanize" / "rlcr").glob("*"))
    state_path = loop_dir / "state.md"
    _replace_state_value(state_path, "codex_timeout", "1")
    (loop_dir / "round-0-summary.md").write_text(
        "# Round 0 Summary\n\n"
        "## Work Completed\n"
        "- Trigger the timeout path.\n\n"
        "## Files Changed\n"
        "- none\n\n"
        "## Validation\n"
        "- timeout smoke\n\n"
        "## Remaining Items\n"
        "- none\n\n"
        "## BitLesson Delta\n"
        "Action: none\n"
        "Lesson ID(s): NONE\n"
        "Notes: no project-specific lesson update was needed\n",
        encoding="utf-8",
    )

    gate_proc = subprocess.run(
        [sys.executable, "-m", "opentower_cli", "humanize-gate"],
        cwd=repo,
        env=_live_cli_env(repo, fake_bin),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )

    assert gate_proc.returncode == 10, gate_proc.stderr or gate_proc.stdout
    assert "Codex summary review failed" in gate_proc.stdout


def test_review_result_terminal_marker_accepts_explicit_last_line() -> None:
    review = "Everything checks out.\n\nCOMPLETE\n"
    assert humanize_runtime_mod._review_result_terminal_marker(review) == "COMPLETE"


def test_review_result_terminal_marker_accepts_complete_prose_fallback() -> None:
    review = (
        "No findings. I wrote the review to round-2-review-result.md.\n\n"
        "The review result ends with `COMPLETE`.\n"
    )
    assert humanize_runtime_mod._review_result_terminal_marker(review) == "COMPLETE"


def test_review_result_terminal_marker_accepts_stop_prose_fallback() -> None:
    review = (
        "Wrote the review to round-3-review-result.md.\n\n"
        "Main result: round 3 appears to be a no-op.\n"
        "I marked the review with `STOP`.\n"
    )
    assert humanize_runtime_mod._review_result_terminal_marker(review) == "STOP"
