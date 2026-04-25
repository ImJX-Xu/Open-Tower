from tests.cli_runtime_helpers import *  # noqa: F401,F403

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
