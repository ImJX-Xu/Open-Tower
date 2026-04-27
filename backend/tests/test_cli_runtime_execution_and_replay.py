from tests.cli_runtime_helpers import *  # noqa: F401,F403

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


def test_replay_checkpoint_cli_uses_historical_tool_snapshot_after_tool_reorg(tmp_path, monkeypatch, capsys) -> None:
    from opentower_cli.migration_adapter import load_materialized_company_runtime_snapshot

    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Replay Tool Snapshot Forge",
    )
    skill_cfg, reviewed_run_id, _evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Create checkpoint before tool-changing reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    execution_checkpoint = next(
        row for row in list_checkpoints(ctx, run_id=reviewed_run_id)
        if row["data"]["checkpoint_kind"] == "execution"
    )
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    blueprint_payload = json.loads((instance_root / "org-versions" / "v1" / "blueprint.json").read_text(encoding="utf-8"))
    old_tool_id = next(
        row["id"]
        for row in blueprint_payload["tool_catalog"]["tools"]
        if row["kind"] == "workspace_io"
    )
    replacement_tool_id = f"{old_tool_id}-replay-replacement"
    replacement_tool_catalog = []
    for row in blueprint_payload["tool_catalog"]["tools"]:
        updated_row = dict(row)
        if row["id"] == old_tool_id:
            updated_row["id"] = replacement_tool_id
        replacement_tool_catalog.append(updated_row)

    proposal = propose_reorg(
        ctx,
        actor="replay-tool-reorg-analyst",
        change_type="tooling_replace",
        rationale="Replace a tool after the checkpoint and verify replay still loads the historical tool snapshot.",
        expected_kpi_impact={"throughput_delta": 0.03},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "blueprint_overrides": {
                "tool_catalog": {"tools": replacement_tool_catalog},
            },
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="replay-tool-reorg-reviewer",
        rationale="Approved for historical tool snapshot replay coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="replay-tool-reorg-operator")

    historical_company, _historical_skills = load_materialized_company_runtime_snapshot(
        instance_root,
        repo_root=root,
        org_version_id="v1",
    )
    assert old_tool_id in {row["id"] for row in historical_company["tooling"]["tool_catalog"]["tools"]}
    assert replacement_tool_id not in {row["id"] for row in historical_company["tooling"]["tool_catalog"]["tools"]}
    assert old_tool_id in {row["tool_id"] for row in historical_company["tooling"]["tool_definitions"]}
    assert replacement_tool_id not in {row["tool_id"] for row in historical_company["tooling"]["tool_definitions"]}

    rc = cli_mod.main(
        [
            "replay-checkpoint",
            "--company-root",
            str(instance_root),
            "--checkpoint-id",
            execution_checkpoint["data"]["checkpoint_id"],
            "--actor",
            "replay-tool-operator",
        ]
    )
    replay_out = capsys.readouterr().out
    assert rc == 0
    replay_run_id = next(line.split(": ", 1)[1].strip() for line in replay_out.splitlines() if line.startswith("new_run_id: "))

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    ctx = load_or_init_kernel(layout, reloaded_company)
    replay_run = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{replay_run_id}"]
    assert replay_run["org_version_id"] == "v1"
    assert replay_run["data"]["skill_id"] == skill_cfg["id"]


def test_replay_checkpoint_execute_uses_checkpoint_snapshot_after_reorg(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("OPENTOWER_CLAUDE_MODEL", "claude-sonnet-4-20250514")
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
    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("OPENTOWER_CLAUDE_MODEL", "claude-sonnet-4-20250514")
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


def test_rollback_reorg_restores_legacy_runtime_tooling_when_restore_version_lacks_snapshot(tmp_path) -> None:
    import shutil

    from opentower_cli.collaboration_kernel import _write_active_runtime_tooling_snapshot
    from opentower_cli.migration_adapter import _tool_runtime_payload

    root = repo_root()
    instance_root, instance_company, _instance_skills, _skill_cfg, run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Legacy Tooling Rollback Forge",
        objective="Create legacy runtime tooling rollback coverage",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    baseline_departments = list(current_org["data"]["org_graph"]["departments"])

    active_tooling = _tool_runtime_payload(instance_root)
    custom_bindings = [dict(row) for row in active_tooling["tool_bindings"]]
    custom_readiness = [dict(row) for row in active_tooling["tool_readiness"]]
    target_tool_id = str(custom_bindings[0]["tool_id"]).strip()
    custom_binding = next(row for row in custom_bindings if str(row.get("tool_id", "")).strip() == target_tool_id)
    custom_readiness_row = next(row for row in custom_readiness if str(row.get("tool_id", "")).strip() == target_tool_id)
    custom_binding["binding_target"] = "legacy://runtime-tooling-preserved"
    custom_binding["binding_state"] = "degraded"
    custom_binding["missing_requirements"] = ["legacy_runtime_preserved"]
    custom_readiness_row["status"] = "degraded"
    custom_readiness_row["validation_status"] = "warning"
    custom_readiness_row["missing_requirements"] = ["legacy_runtime_preserved"]
    _write_active_runtime_tooling_snapshot(
        instance_root,
        tooling_snapshot={
            **active_tooling,
            "tool_bindings": custom_bindings,
            "tool_readiness": custom_readiness,
        },
    )

    legacy_v1_root = instance_root / "org-versions" / "v1"
    (legacy_v1_root / "tool-bindings.json").unlink()
    (legacy_v1_root / "tool-readiness.json").unlink()
    shutil.rmtree(legacy_v1_root / "generated" / "tools")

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
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="reorg-reviewer",
        rationale="Approve the governed org change.",
        approve=True,
    )
    apply_reorg(
        ctx,
        proposal_id=proposal["proposal_id"],
        actor="reorg-operator",
    )

    reloaded_ctx = load_or_init_kernel(layout, instance_company)
    rollback_reorg(
        reloaded_ctx,
        proposal_id=proposal["proposal_id"],
        actor="reorg-operator",
        rationale="Restore the previous org layout.",
    )

    rollback_bindings = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))["tool_bindings"]
    rollback_readiness = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))["tool_readiness"]
    restored_binding = next(row for row in rollback_bindings if str(row.get("tool_id", "")).strip() == target_tool_id)
    restored_readiness = next(row for row in rollback_readiness if str(row.get("tool_id", "")).strip() == target_tool_id)
    assert restored_binding["binding_target"] == "legacy://runtime-tooling-preserved"
    assert restored_binding["binding_state"] == "degraded"
    assert restored_binding["missing_requirements"] == ["legacy_runtime_preserved"]
    assert restored_readiness["status"] == "degraded"
    assert restored_readiness["validation_status"] == "warning"
    assert restored_readiness["missing_requirements"] == ["legacy_runtime_preserved"]

    rollback_version_bindings = json.loads((instance_root / "org-versions" / "v3" / "tool-bindings.json").read_text(encoding="utf-8"))["tool_bindings"]
    rollback_version_readiness = json.loads((instance_root / "org-versions" / "v3" / "tool-readiness.json").read_text(encoding="utf-8"))["tool_readiness"]
    assert rollback_version_bindings == rollback_bindings
    assert rollback_version_readiness == rollback_readiness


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
    generated_frontmatter_payload = yaml.safe_load(generated_frontmatter)
    assert generated_frontmatter_payload["summary"] == renamed_skill["summary"]
    assert generated_frontmatter_payload["tool_gate_id"] == renamed_skill["tool_gate_id"]
    assert generated_frontmatter_payload["tool_policy"] == renamed_skill["tool_policy"]
    assert "Tool Gate:" in generated_text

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
