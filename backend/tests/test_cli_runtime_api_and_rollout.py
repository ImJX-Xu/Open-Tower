from tests.cli_runtime_helpers import *  # noqa: F401,F403

def test_api_repo_global_follow_up_routes_use_repo_kernel(tmp_path) -> None:
    import shutil

    from opentower_cli.collaboration_kernel import create_approval_request
    from opentower_cli.runtime_layout import repo_runtime_layout

    source_root = repo_root()
    root = tmp_path / "repo-global"
    shutil.copytree(source_root / "agent_runtime", root / "agent_runtime")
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
    shutil.copytree(source_root / "agent_runtime", root / "agent_runtime")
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


def test_api_budget_update_and_reset_company_tokens(tmp_path) -> None:
    from opentower_cli import api_server as api_server_mod
    from opentower_cli.collaboration_kernel import update_budget_usage

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Budget Panel Forge",
    )

    status, update_payload = api_json(
        root,
        "POST",
        "/budget/update",
        {
            "company_root": instance_root.as_posix(),
            "resource_type": "tokens",
            "limit": 123456,
            "reason": "test budget limit update",
        },
    )

    assert status == 200
    assert update_payload["updated"]["resource_type"] == "tokens"
    assert update_payload["updated"]["limit"] == 123456.0
    assert update_payload["updated"]["current_usage"] == 0.0
    assert update_payload["updated"]["provenance"]["source"] == "frontend_budget_panel"

    ctx, _company_cfg, _skills_cfg, _runtime_root = api_server_mod._load_kernel_context(
        root,
        {"company_root": instance_root.as_posix()},
    )
    update_budget_usage(
        ctx,
        {"tokens": 1000.0},
        actor=update_payload["updated"]["owner_role"],
        workflow_id="run-budget-panel",
        agent_id=update_payload["updated"]["owner_role"],
    )

    status, reset_payload = api_json(
        root,
        "POST",
        "/budget/reset",
        {
            "company_root": instance_root.as_posix(),
            "resource_type": "tokens",
            "reset_limit": True,
            "reason": "test budget reset",
        },
    )

    assert status == 200
    assert reset_payload["updated"]["current_usage"] == 0.0
    assert reset_payload["updated"]["limit"] == 40000.0
    assert reset_payload["updated"]["state"] == "healthy"


def test_api_outputs_lists_and_opens_instance_output_folder(tmp_path, monkeypatch) -> None:
    from opentower_cli import api_server as api_server_mod

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Output Panel Forge",
    )
    output_dir = instance_root / "artifacts" / "session-outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / "run-20260427-120000-abc123.md"
    output_file.write_text("Final output", encoding="utf-8")
    tool_file = output_dir / "run-20260427-120000-abc123-tooling-01-agent.json"
    tool_file.write_text("{}", encoding="utf-8")

    status, payload = api_json(root, "GET", f"/outputs?company_root={instance_root.as_posix()}")

    assert status == 200
    assert payload["output_dir"] == output_dir.resolve().as_posix()
    assert payload["total_count"] == 2
    assert {row["kind"] for row in payload["entries"]} == {"final_output", "tool_evidence"}
    assert {row["run_id"] for row in payload["entries"]} == {"run-20260427-120000-abc123"}

    monkeypatch.setattr(
        api_server_mod,
        "list_company_instances",
        lambda _root, include_reference=True: [
            {
                "company_id": "output-panel-forge",
                "company_name": "Output Panel Forge",
                "company_root": instance_root.as_posix(),
                "mode": "instance",
                "lifecycle_state": "active",
                "selected_family": "interactive_product_studio",
            }
        ],
    )
    status, summary_payload = api_json(root, "GET", "/outputs/summary")
    assert status == 200
    assert summary_payload["total_count"] == 2
    assert summary_payload["company_count"] == 1
    assert summary_payload["entries"][0]["company_root"] == instance_root.as_posix()
    assert summary_payload["entries"][0]["latest_output_modified_at_utc"]

    opened: list[Path] = []
    monkeypatch.setattr(api_server_mod, "_open_folder", lambda path: opened.append(path))

    status, opened_payload = api_json(
        root,
        "POST",
        "/outputs/open-folder",
        {"company_root": instance_root.as_posix()},
    )

    assert status == 200
    assert opened == [output_dir.resolve()]
    assert opened_payload["opened"] is True
    assert opened_payload["output_dir"] == output_dir.resolve().as_posix()


def test_api_model_status_and_test_routes_use_llm_gateway(monkeypatch) -> None:
    from opentower_cli import api_server as api_server_mod

    root = repo_root()
    status_payload = {
        "provider": "openai-compatible",
        "configured_model": "deepseek-chat",
        "api_url": "https://api.deepseek.com/v1/chat/completions",
        "api_version": "chat-completions",
        "api_key_present": True,
        "execute_ready": True,
        "model_available": None,
        "available_models": [],
        "status_detail": None,
        "auth_file": "D:/Code/opentower/auth.json",
        "config_source": "root_auth_json",
    }
    monkeypatch.setattr(api_server_mod.llm_gateway_mod, "model_status_payload", lambda: dict(status_payload))

    captured: dict[str, object] = {}

    class FakeResponse:
        model = "deepseek-chat"
        text = "OK"
        usage = {"total_tokens": 2}

    def fake_chat_completion(**kwargs):
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(api_server_mod.llm_gateway_mod, "chat_completion", fake_chat_completion)

    status, payload = api_json(root, "GET", "/model/status")
    assert status == 200
    assert payload["provider"] == "openai-compatible"
    assert payload["config_source"] == "root_auth_json"

    status, payload = api_json(root, "POST", "/model/test", {"prompt": "ping"})
    assert status == 200
    assert payload["status"] == "ok"
    assert payload["provider"] == "openai-compatible"
    assert payload["response_model"] == "deepseek-chat"
    assert captured["user_text"] == "ping"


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
    tool_gate_rows = {row["skill_id"]: row for row in blueprint["tool_gates"]}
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
        assert tool_gate_rows[row["id"]]["loop_id"] == row["loop_id"]
        assert tool_gate_rows[row["id"]]["stage_id"] == row["stage_id"]
        assert tool_gate_rows[row["id"]]["stage_required_artifacts"] == row["stage_required_artifacts"]
        assert tool_gate_rows[row["id"]]["stage_required_reviews"] == row["stage_required_reviews"]
        assert row["tool_gate_id"] == tool_gate_rows[row["id"]]["tool_gate_id"]
        assert row["tool_policy"]["allowed_tool_ids"] == tool_gate_rows[row["id"]]["allowed_tool_ids"]


def test_generated_tool_gates_limit_allowed_tools_to_phase_appropriate_kinds(tmp_path) -> None:
    from opentower_cli.company_builder import (
        TOOL_GATE_PREFERRED_KINDS_BY_PHASE,
        TOOL_GATE_STRICT_PHASES,
    )

    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    delivery_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="phase-appropriate-delivery-reference",
        source_department_id="phase-appropriate-delivery-core",
        proposed_family="project_delivery_firm",
        applicability_boundaries=["Only for project delivery firms."],
    )
    operations_reference = build_external_reference_package(
        root=root,
        base_department_id="finance",
        reference_id="phase-appropriate-operations-reference",
        source_department_id="phase-appropriate-operations-core",
        proposed_family="operations_heavy_operator",
        applicability_boundaries=["Only for operations-heavy operators."],
    )
    cases = [
        (
            "project_delivery_firm",
            {
                "company_name": "Phase Appropriate Delivery",
                "business_type": "delivery",
                "delivery_model": "project",
                "regulation_level": "medium",
                "primary_artifacts": ["proposal", "plan"],
                "reference_payload": delivery_reference,
            },
        ),
        (
            "operations_heavy_operator",
            {
                "company_name": "Phase Appropriate Ops",
                "business_type": "operations",
                "delivery_model": "operations",
                "regulation_level": "medium",
                "primary_artifacts": ["runbook", "dashboard"],
                "reference_payload": operations_reference,
            },
        ),
        (
            "narrative_content_studio",
            {
                "company_name": "Phase Appropriate Narrative",
                "business_type": "content",
                "delivery_model": "studio",
                "regulation_level": "low",
                "primary_artifacts": ["script", "media"],
            },
        ),
    ]

    for family_id, case in cases:
        brief = {
            "company_name": case["company_name"],
            "business_type": case["business_type"],
            "delivery_model": case["delivery_model"],
            "regulation_level": case["regulation_level"],
            "primary_artifacts": case["primary_artifacts"],
        }
        if case.get("reference_payload"):
            reference_file = write_json(
                tmp_path / f"{family_id}-phase-appropriate-references.json",
                {"references": [case["reference_payload"]]},
            )
            brief["constraints"] = {"reference_library_file": str(reference_file)}
        blueprint = build_company_blueprint(
            root=root,
            brief=brief,
            company_cfg=company,
            skills_cfg=skills,
        )

        tool_by_id = {row["id"]: row for row in blueprint["tool_catalog"]["tools"]}
        family_tool_count = len(tool_by_id)
        assert family_tool_count >= 3
        assert any(len(gate["allowed_tool_ids"]) < family_tool_count for gate in blueprint["tool_gates"])

        for gate in blueprint["tool_gates"]:
            expected_kinds = TOOL_GATE_PREFERRED_KINDS_BY_PHASE.get(str(gate["phase"]).strip(), set())
            allowed_kinds = {
                str(tool_by_id[tool_id]["kind"]).strip()
                for tool_id in gate["allowed_tool_ids"]
            }
            assert allowed_kinds <= expected_kinds
            if not (str(gate["phase"]).strip() in TOOL_GATE_STRICT_PHASES and not gate["allowed_tool_ids"]):
                assert allowed_kinds
            if gate["execution_mode"] == "required":
                assert gate["required_tool_ids"]
            if str(gate["phase"]).strip() in TOOL_GATE_STRICT_PHASES:
                assert all(
                    not [str(item).strip() for item in tool_by_id[tool_id].get("required_credentials", []) if str(item).strip()]
                    and "network_access"
                    not in [str(item).strip() for item in tool_by_id[tool_id].get("required_runtime", []) if str(item).strip()]
                    for tool_id in gate["allowed_tool_ids"]
                )
            if str(gate["phase"]).strip() in TOOL_GATE_STRICT_PHASES and gate["required_tool_ids"]:
                assert set(gate["required_tool_ids"]).issubset(set(gate["allowed_tool_ids"]))
            if str(gate["phase"]).strip() in TOOL_GATE_STRICT_PHASES and not gate["required_tool_ids"]:
                assert gate["execution_mode"] == "best_effort"
            if str(gate["phase"]).strip() not in TOOL_GATE_STRICT_PHASES:
                assert gate["required_tool_ids"] == []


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


def test_resolve_model_requires_ollama_model_for_anthropic_alias(monkeypatch) -> None:
    from opentower_cli import workflow_executor as workflow_executor_mod

    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "ollama")
    monkeypatch.delenv("OPENTOWER_OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)

    with pytest.raises(ValueError, match="Ollama model"):
        workflow_executor_mod._resolve_model({"model": "haiku"})


def test_resolve_model_requires_openai_model_for_anthropic_alias(monkeypatch) -> None:
    from opentower_cli import workflow_executor as workflow_executor_mod

    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "openai-compatible")
    monkeypatch.delenv("OPENTOWER_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)

    with pytest.raises(ValueError, match="OpenAI-compatible model"):
        workflow_executor_mod._resolve_model({"model": "haiku"})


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

    missing_tool_gates_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Missing Tool Gates",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    missing_tool_gates_blueprint.pop("tool_gates")
    for row in missing_tool_gates_blueprint["skill_catalog"]["skills"]:
        row.pop("tool_gate_id", None)
        row.pop("tool_policy", None)
    validate_blueprint(root, missing_tool_gates_blueprint)

    misaligned_tool_gates_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Misaligned Tool Gates",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    misaligned_tool_gates_blueprint["tool_gates"] = misaligned_tool_gates_blueprint["tool_gates"][:-1]
    with pytest.raises(ValueError, match="Blueprint tool_gates must align with skill_catalog skill ids"):
        validate_blueprint(root, misaligned_tool_gates_blueprint)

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

    tool_gate_unknown_tool_blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Unknown Tool Gate Tool",
            "business_type": "product",
            "delivery_model": "product",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    tool_gate_unknown_tool_blueprint["tool_gates"][0]["required_tool_ids"] = ["missing-tool-id"]
    tool_gate_unknown_tool_blueprint["skill_catalog"]["skills"][0]["tool_policy"]["required_tool_ids"] = ["missing-tool-id"]
    with pytest.raises(ValueError, match="references unknown tool_id"):
        validate_blueprint(root, tool_gate_unknown_tool_blueprint)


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
