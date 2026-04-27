from tests.cli_runtime_helpers import *  # noqa: F401,F403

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
    tool_gate_rows = blueprint["tool_gates"]
    assert tool_rows
    assert skill_rows
    assert tool_gate_rows
    assert {row["source_tool_id"] for row in tool_rows} >= {"filesystem", "git"}
    assert {row["id"] for row in tool_rows} == {row["tool_id"] for row in blueprint["tool_bindings"]}
    assert {row["id"] for row in tool_rows} == {row["tool_id"] for row in blueprint["tool_readiness"]}
    assert {row["id"] for row in skill_rows} == {row["skill_id"] for row in tool_gate_rows}
    tool_kind_by_id = {row["id"]: row["kind"] for row in tool_rows}
    assert all(
        tool_kind_by_id[tool_id] in {"workspace_io", "vcs"}
        for gate_row in tool_gate_rows
        if gate_row["execution_mode"] == "required"
        for tool_id in gate_row["required_tool_ids"]
    )
    assert all(row["strategy"] and row["source_type"] and row["source_id"] for row in skill_rows)
    assert all(isinstance(row["provenance"], dict) for row in skill_rows)
    assert all(row["readiness"] == "ready" for row in skill_rows)
    assert all(row["validation_status"] == "validated" for row in skill_rows)
    assert all(row["tool_gate_id"] and isinstance(row["tool_policy"], dict) for row in skill_rows)
    assert all(row["strategy"] and row["source_type"] and row["source_id"] for row in tool_rows)
    assert all(isinstance(row["provenance"], dict) for row in tool_rows)

    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=tmp_path / "companies",
    )
    persisted_tool_catalog = json.loads((instance_root / "org-versions" / "v1" / "tool-catalog.json").read_text(encoding="utf-8"))
    persisted_tool_gates = json.loads((instance_root / "org-versions" / "v1" / "tool-gates.json").read_text(encoding="utf-8"))
    persisted_tool_bindings = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_tool_readiness = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))

    assert persisted_tool_catalog["tools"] != blueprint["tool_catalog"]["tools"]
    assert persisted_tool_gates["tool_gates"] == blueprint["tool_gates"]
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
    assert instance_company["tooling"]["tool_gates"] == persisted_tool_gates["tool_gates"]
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


def test_dispatch_surfaces_generated_tool_gate_context(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Tool Gate Dispatch Forge",
    )
    skill_cfg = instance_skills["skills"][0]
    layout = instance_runtime_layout(instance_root)
    result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Surface generated tool gate context",
        root=root,
        runtime_layout=layout,
    )
    payload = json.loads(result.log_file.read_text(encoding="utf-8"))

    assert payload["tool_context"]["tool_gate_id"] == skill_cfg["tool_gate_id"]
    assert payload["tool_context"]["tool_policy"] == skill_cfg["tool_policy"]
    assert set(payload["tool_context"]["selected_tools"]) == set(skill_cfg["tool_policy"]["allowed_tool_ids"])


def test_dispatch_tool_context_applies_full_tool_policy(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Tool Policy Dispatch Forge",
    )
    filesystem_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "workspace_io"
    )
    vcs_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "vcs"
    )
    base_skill = instance_skills["skills"][0]
    skill_cfg = {
        **base_skill,
        "tool_policy": {
            "execution_mode": "best_effort",
            "allow_degraded_tools": False,
            "allowed_tool_ids": [filesystem_tool_id, vcs_tool_id],
            "required_tool_ids": [],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": ["read_files"],
            "prohibited_tool_capabilities": ["history"],
        },
    }
    layout = instance_runtime_layout(instance_root)
    result = dispatch(
        company_cfg=instance_company,
        skills_cfg={"skills": [skill_cfg]},
        department=skill_cfg["department"],
        skill_id=skill_cfg["id"],
        objective="Surface dispatch tool context after full policy resolution",
        root=root,
        runtime_layout=layout,
    )
    payload = json.loads(result.log_file.read_text(encoding="utf-8"))

    assert payload["tool_context"]["tool_gate_id"] == skill_cfg["tool_gate_id"]
    assert payload["tool_context"]["tool_policy"] == skill_cfg["tool_policy"]
    assert payload["tool_context"]["selected_tools"] == [filesystem_tool_id]
    assert payload["tool_context"]["ready_tools"] == [filesystem_tool_id]
    assert payload["tool_context"]["degraded_tools"] == []
    assert payload["tool_context"]["missing_tools"] == []


def _skill_with_degraded_allowed_tool(instance_company: dict, instance_skills: dict) -> dict:
    readiness_rows = instance_company.get("tooling", {}).get("tool_readiness", [])
    readiness_by_tool: dict[str, str] = {}
    for row in readiness_rows:
        if not isinstance(row, dict):
            continue
        tool_id = str(row.get("tool_id", "")).strip()
        status = str(row.get("status", "")).strip() or str(row.get("readiness", "")).strip()
        if tool_id and status:
            readiness_by_tool[tool_id] = status
    for row in instance_skills.get("skills", []):
        if not isinstance(row, dict):
            continue
        tool_policy = row.get("tool_policy", {}) if isinstance(row.get("tool_policy", {}), dict) else {}
        if bool(tool_policy.get("allow_degraded_tools")):
            continue
        allowed_tool_ids = [str(item).strip() for item in tool_policy.get("allowed_tool_ids", []) if str(item).strip()]
        if any(readiness_by_tool.get(tool_id) == "degraded" for tool_id in allowed_tool_ids):
            return row
    raise AssertionError("Expected a materialized skill whose allowed tools include a degraded runtime binding")


def _seed_tooling_remediation_instance(root: Path, tmp_path: Path, *, company_name: str) -> tuple[Path, dict, dict, dict]:
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name=company_name,
        business_type="finance",
        delivery_model="analysis",
        regulation_level="high",
        primary_artifacts=["memo", "risk_report"],
    )
    try:
        skill_cfg = _skill_with_degraded_allowed_tool(instance_company, instance_skills)
    except AssertionError:
        degraded_tool_id = next(
            str(row.get("tool_id", "")).strip()
            for row in instance_company.get("tooling", {}).get("tool_readiness", [])
            if isinstance(row, dict)
            and (str(row.get("status", "")).strip() or str(row.get("readiness", "")).strip()) == "degraded"
            and str(row.get("tool_id", "")).strip()
        )
        blueprint_path = instance_root / "org-versions" / "v1" / "blueprint.json"
        skill_catalog_path = instance_root / "org-versions" / "v1" / "skill-catalog.json"
        tool_gates_path = instance_root / "org-versions" / "v1" / "tool-gates.json"
        blueprint_payload = json.loads(blueprint_path.read_text(encoding="utf-8"))
        skill_catalog_payload = json.loads(skill_catalog_path.read_text(encoding="utf-8"))
        tool_gates_payload = json.loads(tool_gates_path.read_text(encoding="utf-8"))
        target_skill = skill_catalog_payload["skills"][0]
        target_gate = next(row for row in tool_gates_payload["tool_gates"] if row["skill_id"] == target_skill["id"])
        custom_policy = {
            "execution_mode": "best_effort",
            "allow_degraded_tools": False,
            "allowed_tool_ids": [degraded_tool_id],
            "required_tool_ids": [],
            "prohibited_tool_ids": [],
            "required_tool_capabilities": [],
            "prohibited_tool_capabilities": [],
        }
        target_skill["tool_policy"] = custom_policy
        target_gate["allowed_tool_ids"] = list(custom_policy["allowed_tool_ids"])
        target_gate["preferred_tool_ids"] = list(custom_policy["allowed_tool_ids"])
        target_gate["required_tool_ids"] = []
        target_gate["prohibited_tool_ids"] = []
        target_gate["required_capabilities"] = []
        target_gate["prohibited_capabilities"] = []
        target_gate["execution_mode"] = custom_policy["execution_mode"]
        target_gate["allow_degraded_tools"] = custom_policy["allow_degraded_tools"]
        blueprint_payload["tool_gates"] = tool_gates_payload["tool_gates"]
        skill_catalog_path.write_text(json.dumps(skill_catalog_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tool_gates_path.write_text(json.dumps(tool_gates_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        blueprint_path.write_text(json.dumps(blueprint_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
        skill_cfg = next(row for row in instance_skills["skills"] if row["id"] == target_skill["id"])
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed governed tooling remediation evidence",
        skill_id=skill_cfg["id"],
    )
    return instance_root, instance_company, instance_skills, skill_cfg


def test_tooling_cli_inspects_skill_scoped_runtime_policy(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, _instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Tooling CLI Forge",
    )
    skill_cfg = instance_skills["skills"][0]

    rc = cli_mod.main(
        [
            "tooling",
            "--company-root",
            str(instance_root),
            "--skill-id",
            skill_cfg["id"],
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert payload["skill"]["id"] == skill_cfg["id"]
    assert payload["tool_gate"]["tool_gate_id"] == skill_cfg["tool_gate_id"]
    assert payload["tool_policy"] == skill_cfg["tool_policy"]
    assert set(payload["resolution_preview"]["allowed_tool_ids"]) == set(skill_cfg["tool_policy"]["allowed_tool_ids"])


def test_tooling_cli_requires_company_locator(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())

    rc = cli_mod.main(["tooling"])
    output = capsys.readouterr().out

    assert rc == 2
    assert "tooling requires --company-id or --company-root" in output


def test_tooling_api_returns_skill_scoped_runtime_policy(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Tooling API Forge",
    )
    skill_cfg = instance_skills["skills"][0]

    status, payload = api_json(
        root,
        "GET",
        f"/tooling?company_root={instance_root.as_posix()}&skill_id={skill_cfg['id']}",
    )

    assert status == 200
    assert payload["skill"]["id"] == skill_cfg["id"]
    assert payload["tool_gate"]["tool_gate_id"] == skill_cfg["tool_gate_id"]
    assert payload["tool_policy"] == skill_cfg["tool_policy"]
    assert set(payload["resolution_preview"]["allowed_tool_ids"]) == set(skill_cfg["tool_policy"]["allowed_tool_ids"])


def test_load_materialized_runtime_backfills_missing_tool_gates_for_legacy_snapshot(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Legacy Tool Gate Forge",
    )
    blueprint_path = instance_root / "org-versions" / "v1" / "blueprint.json"
    skill_catalog_path = instance_root / "org-versions" / "v1" / "skill-catalog.json"
    compatibility_tool_gates_path = instance_root / "compatibility" / "tool-gates.json"
    versioned_tool_gates_path = instance_root / "org-versions" / "v1" / "tool-gates.json"

    blueprint_payload = json.loads(blueprint_path.read_text(encoding="utf-8"))
    blueprint_payload.pop("tool_gates", None)
    blueprint_path.write_text(json.dumps(blueprint_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    skill_catalog_payload = json.loads(skill_catalog_path.read_text(encoding="utf-8"))
    for row in skill_catalog_payload["skills"]:
        row.pop("tool_gate_id", None)
        row.pop("tool_policy", None)
    skill_catalog_path.write_text(json.dumps(skill_catalog_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    versioned_tool_gates_path.unlink()
    compatibility_tool_gates_path.unlink()

    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)

    assert instance_company["tooling"]["tool_gates"]
    assert all(str(row.get("tool_gate_id", "")).strip() for row in instance_skills["skills"])
    assert all(isinstance(row.get("tool_policy"), dict) and row.get("tool_policy") for row in instance_skills["skills"])


def test_instantiate_company_from_legacy_blueprint_backfills_missing_tool_gates(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Legacy Blueprint Instantiate Forge",
    )
    blueprint_payload = json.loads((instance_root / "org-versions" / "v1" / "blueprint.json").read_text(encoding="utf-8"))
    blueprint_payload.pop("tool_gates", None)
    for row in blueprint_payload["skill_catalog"]["skills"]:
        row.pop("tool_gate_id", None)
        row.pop("tool_policy", None)

    recreated_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint_payload,
        output_root=tmp_path / "legacy-blueprint-instances",
    )
    reloaded_company, reloaded_skills = load_materialized_company_runtime(recreated_root, repo_root=root)
    persisted_tool_gates = json.loads((recreated_root / "org-versions" / "v1" / "tool-gates.json").read_text(encoding="utf-8"))
    persisted_skill_catalog = json.loads((recreated_root / "org-versions" / "v1" / "skill-catalog.json").read_text(encoding="utf-8"))

    assert reloaded_company["tooling"]["tool_gates"]
    assert all(str(row.get("tool_gate_id", "")).strip() for row in reloaded_skills["skills"])
    assert all(isinstance(row.get("tool_policy"), dict) and row.get("tool_policy") for row in reloaded_skills["skills"])
    assert persisted_tool_gates["tool_gates"]
    assert all(str(row.get("tool_gate_id", "")).strip() for row in persisted_skill_catalog["skills"])
    assert all(isinstance(row.get("tool_policy"), dict) and row.get("tool_policy") for row in persisted_skill_catalog["skills"])


def test_instantiate_company_from_blueprint_accepts_sparse_tool_policy_payload(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Sparse Tool Policy Forge",
    )
    blueprint_payload = json.loads((instance_root / "org-versions" / "v1" / "blueprint.json").read_text(encoding="utf-8"))
    target_skill = blueprint_payload["skill_catalog"]["skills"][0]
    original_policy = dict(target_skill["tool_policy"])
    sparse_policy = {key: value for key, value in original_policy.items() if value != []}

    assert sparse_policy != original_policy

    target_skill["tool_policy"] = sparse_policy

    recreated_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint_payload,
        output_root=tmp_path / "sparse-tool-policy-instances",
    )
    recreated_blueprint = json.loads((recreated_root / "org-versions" / "v1" / "blueprint.json").read_text(encoding="utf-8"))
    recreated_skill = next(row for row in recreated_blueprint["skill_catalog"]["skills"] if row["id"] == target_skill["id"])

    assert recreated_root.exists()
    assert recreated_skill["tool_policy"] == original_policy


def test_instantiate_company_from_blueprint_inherits_missing_tool_policy_fields_from_gate(tmp_path) -> None:
    from opentower_cli.company_builder import tool_policy_from_gate

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Partial Tool Policy Forge",
    )
    blueprint_payload = json.loads((instance_root / "org-versions" / "v1" / "blueprint.json").read_text(encoding="utf-8"))
    target_skill = blueprint_payload["skill_catalog"]["skills"][0]
    target_gate = next(row for row in blueprint_payload["tool_gates"] if row["skill_id"] == target_skill["id"])
    target_gate["execution_mode"] = "required"
    target_gate["allow_degraded_tools"] = True
    target_gate["required_tool_ids"] = [target_gate["allowed_tool_ids"][0]]

    partial_policy = tool_policy_from_gate(target_gate)
    partial_policy.pop("execution_mode", None)
    partial_policy.pop("allow_degraded_tools", None)
    target_skill["tool_policy"] = partial_policy

    recreated_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint_payload,
        output_root=tmp_path / "partial-tool-policy-instances",
    )
    recreated_blueprint = json.loads((recreated_root / "org-versions" / "v1" / "blueprint.json").read_text(encoding="utf-8"))
    recreated_skill = next(row for row in recreated_blueprint["skill_catalog"]["skills"] if row["id"] == target_skill["id"])

    assert recreated_root.exists()
    assert recreated_skill["tool_policy"] == tool_policy_from_gate(target_gate)


def test_load_materialized_runtime_prefers_runtime_override_files_for_active_version(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Active Runtime Override Forge",
    )
    target_tool_id = instance_company["tooling"]["tool_catalog"]["tools"][0]["id"]
    versioned_binding_payload = json.loads((instance_root / "org-versions" / "v1" / "tool-bindings.json").read_text(encoding="utf-8"))
    versioned_readiness_payload = json.loads((instance_root / "org-versions" / "v1" / "tool-readiness.json").read_text(encoding="utf-8"))
    runtime_binding_payload = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    runtime_readiness_payload = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))

    custom_binding = {
        **next(row for row in runtime_binding_payload["tool_bindings"] if row["tool_id"] == target_tool_id),
        "binding_target": "runtime-override-target",
        "resolution_source": "manual-override",
    }
    custom_readiness = {
        **next(row for row in runtime_readiness_payload["tool_readiness"] if row["tool_id"] == target_tool_id),
        "notes": ["Active runtime override should win on reload."],
    }
    runtime_binding_payload["tool_bindings"] = [
        custom_binding if row["tool_id"] == target_tool_id else row
        for row in runtime_binding_payload["tool_bindings"]
    ]
    runtime_readiness_payload["tool_readiness"] = [
        custom_readiness if row["tool_id"] == target_tool_id else row
        for row in runtime_readiness_payload["tool_readiness"]
    ]
    write_json(instance_root / "runtime" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "runtime" / "tool-readiness.json", runtime_readiness_payload)

    generated_tool_definition = json.loads(
        (instance_root / "generated" / "tools" / f"{target_tool_id}.json").read_text(encoding="utf-8")
    )
    generated_tool_definition["binding"] = custom_binding
    generated_tool_definition["readiness"] = custom_readiness
    write_json(instance_root / "generated" / "tools" / f"{target_tool_id}.json", generated_tool_definition)

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_binding_row = next(
        row for row in reloaded_company["tooling"]["tool_bindings"]
        if row["tool_id"] == target_tool_id
    )
    reloaded_readiness_row = next(
        row for row in reloaded_company["tooling"]["tool_readiness"]
        if row["tool_id"] == target_tool_id
    )
    reloaded_definition = next(
        row for row in reloaded_company["tooling"]["tool_definitions"]
        if row["tool_id"] == target_tool_id
    )

    assert reloaded_binding_row == custom_binding
    assert reloaded_readiness_row == custom_readiness
    assert reloaded_definition["binding"] == custom_binding
    assert reloaded_definition["readiness"] == custom_readiness
    assert next(row for row in versioned_binding_payload["tool_bindings"] if row["tool_id"] == target_tool_id) != custom_binding
    assert next(row for row in versioned_readiness_payload["tool_readiness"] if row["tool_id"] == target_tool_id) != custom_readiness


def test_explicit_active_org_version_prefers_runtime_override_files_for_legacy_tooling(tmp_path) -> None:
    from opentower_cli.migration_adapter import load_materialized_company_runtime_snapshot

    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Explicit Active Runtime Override Forge",
    )
    target_tool_id = instance_company["tooling"]["tool_catalog"]["tools"][0]["id"]
    runtime_binding_payload = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    runtime_readiness_payload = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))

    custom_binding = {
        **next(row for row in runtime_binding_payload["tool_bindings"] if row["tool_id"] == target_tool_id),
        "binding_target": "explicit-active-runtime-override-target",
        "resolution_source": "explicit-active-runtime-override",
    }
    custom_readiness = {
        **next(row for row in runtime_readiness_payload["tool_readiness"] if row["tool_id"] == target_tool_id),
        "notes": ["Explicit active org-version loads should keep legacy runtime tooling overrides."],
    }
    runtime_binding_payload["tool_bindings"] = [
        custom_binding if row["tool_id"] == target_tool_id else row
        for row in runtime_binding_payload["tool_bindings"]
    ]
    runtime_readiness_payload["tool_readiness"] = [
        custom_readiness if row["tool_id"] == target_tool_id else row
        for row in runtime_readiness_payload["tool_readiness"]
    ]
    write_json(instance_root / "runtime" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "runtime" / "tool-readiness.json", runtime_readiness_payload)
    (instance_root / "org-versions" / "v1" / "tool-bindings.json").unlink()
    (instance_root / "org-versions" / "v1" / "tool-readiness.json").unlink()
    for path in (instance_root / "org-versions" / "v1" / "generated" / "tools").glob("*.json"):
        path.unlink()

    reloaded_company, _reloaded_skills = load_materialized_company_runtime_snapshot(
        instance_root,
        repo_root=root,
        org_version_id="v1",
    )
    reloaded_binding_row = next(
        row for row in reloaded_company["tooling"]["tool_bindings"]
        if row["tool_id"] == target_tool_id
    )
    reloaded_readiness_row = next(
        row for row in reloaded_company["tooling"]["tool_readiness"]
        if row["tool_id"] == target_tool_id
    )
    reloaded_definition = next(
        row for row in reloaded_company["tooling"]["tool_definitions"]
        if row["tool_id"] == target_tool_id
    )

    assert reloaded_binding_row == custom_binding
    assert reloaded_readiness_row == custom_readiness
    assert reloaded_definition["binding"] == custom_binding
    assert reloaded_definition["readiness"] == custom_readiness


def test_apply_reorg_backfills_missing_legacy_versioned_tool_runtime_snapshot(tmp_path) -> None:
    from opentower_cli.migration_adapter import load_materialized_company_runtime_snapshot

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Historical Runtime Fallback Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before historical runtime fallback reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    current_org = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    current_org_shape = json.loads(current_org.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    target_tool_id = instance_company["tooling"]["tool_catalog"]["tools"][0]["id"]
    runtime_binding_payload = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    runtime_readiness_payload = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))
    custom_binding = {
        **next(row for row in runtime_binding_payload["tool_bindings"] if row["tool_id"] == target_tool_id),
        "binding_target": "historical-runtime-fallback-target",
        "resolution_source": "historical-runtime-fallback",
    }
    custom_readiness = {
        **next(row for row in runtime_readiness_payload["tool_readiness"] if row["tool_id"] == target_tool_id),
        "notes": ["Historical v1 loads should fall back to the preserved runtime tooling state."],
    }
    runtime_binding_payload["tool_bindings"] = [
        custom_binding if row["tool_id"] == target_tool_id else row
        for row in runtime_binding_payload["tool_bindings"]
    ]
    runtime_readiness_payload["tool_readiness"] = [
        custom_readiness if row["tool_id"] == target_tool_id else row
        for row in runtime_readiness_payload["tool_readiness"]
    ]
    write_json(instance_root / "runtime" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "runtime" / "tool-readiness.json", runtime_readiness_payload)

    generated_tool_definition = json.loads(
        (instance_root / "generated" / "tools" / f"{target_tool_id}.json").read_text(encoding="utf-8")
    )
    generated_tool_definition["binding"] = custom_binding
    generated_tool_definition["readiness"] = custom_readiness
    write_json(instance_root / "generated" / "tools" / f"{target_tool_id}.json", generated_tool_definition)

    (instance_root / "org-versions" / "v1" / "tool-bindings.json").unlink()
    (instance_root / "org-versions" / "v1" / "tool-readiness.json").unlink()
    for path in (instance_root / "org-versions" / "v1" / "generated" / "tools").glob("*.json"):
        path.unlink()

    proposal = propose_reorg(
        current_org,
        actor="historical-runtime-fallback-analyst",
        change_type="noop_reorg",
        rationale="Advance the active org version after backfilling missing legacy runtime tooling snapshots.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.0},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org_shape["data"]["org_graph"],
            "role_charters": current_org_shape["data"]["role_charters"],
            "decision_rights": current_org_shape["data"]["decision_rights"],
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        current_org,
        proposal=proposal,
        reviewer="historical-runtime-fallback-reviewer",
        rationale="Approve historical runtime fallback coverage.",
        approve=True,
    )
    applied = apply_reorg(current_org, proposal_id=proposal["proposal_id"], actor="historical-runtime-fallback-operator")
    assert applied["status"] == "applied"

    persisted_v1_bindings = json.loads((instance_root / "org-versions" / "v1" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_v1_readiness = json.loads((instance_root / "org-versions" / "v1" / "tool-readiness.json").read_text(encoding="utf-8"))
    assert next(row for row in persisted_v1_bindings["tool_bindings"] if row["tool_id"] == target_tool_id) == custom_binding
    assert next(row for row in persisted_v1_readiness["tool_readiness"] if row["tool_id"] == target_tool_id) == custom_readiness

    active_binding = {
        **custom_binding,
        "binding_target": "active-runtime-v2-target",
        "resolution_source": "active-runtime-v2",
    }
    active_readiness = {
        **custom_readiness,
        "notes": ["Active runtime should not replace the backfilled legacy v1 snapshot."],
    }
    runtime_binding_payload["tool_bindings"] = [
        active_binding if row["tool_id"] == target_tool_id else row
        for row in runtime_binding_payload["tool_bindings"]
    ]
    runtime_readiness_payload["tool_readiness"] = [
        active_readiness if row["tool_id"] == target_tool_id else row
        for row in runtime_readiness_payload["tool_readiness"]
    ]
    write_json(instance_root / "runtime" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "runtime" / "tool-readiness.json", runtime_readiness_payload)
    generated_tool_definition["binding"] = active_binding
    generated_tool_definition["readiness"] = active_readiness
    write_json(instance_root / "generated" / "tools" / f"{target_tool_id}.json", generated_tool_definition)

    historical_company, _historical_skills = load_materialized_company_runtime_snapshot(
        instance_root,
        repo_root=root,
        org_version_id="v1",
    )
    historical_binding = next(
        row for row in historical_company["tooling"]["tool_bindings"]
        if row["tool_id"] == target_tool_id
    )
    historical_readiness = next(
        row for row in historical_company["tooling"]["tool_readiness"]
        if row["tool_id"] == target_tool_id
    )
    historical_definition = next(
        row for row in historical_company["tooling"]["tool_definitions"]
        if row["tool_id"] == target_tool_id
    )

    assert historical_binding == custom_binding
    assert historical_readiness == custom_readiness
    assert historical_definition["binding"] == custom_binding
    assert historical_definition["readiness"] == custom_readiness
    assert historical_binding != active_binding
    assert historical_readiness != active_readiness


def test_historical_snapshot_does_not_fall_back_to_active_runtime_tool_state(tmp_path) -> None:
    from opentower_cli.collaboration_kernel import _persist_org_version_snapshot
    from opentower_cli.migration_adapter import load_materialized_company_runtime_snapshot

    root = repo_root()
    instance_root, instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Historical Tool Snapshot Forge",
    )
    target_tool_id = instance_company["tooling"]["tool_catalog"]["tools"][0]["id"]
    v1_binding_payload = json.loads((instance_root / "org-versions" / "v1" / "tool-bindings.json").read_text(encoding="utf-8"))
    v1_readiness_payload = json.loads((instance_root / "org-versions" / "v1" / "tool-readiness.json").read_text(encoding="utf-8"))
    runtime_binding_payload = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    runtime_readiness_payload = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))

    historical_binding = {
        **next(row for row in v1_binding_payload["tool_bindings"] if row["tool_id"] == target_tool_id),
        "binding_target": "historical-v1-target",
        "resolution_source": "historical-v1",
    }
    historical_readiness = {
        **next(row for row in v1_readiness_payload["tool_readiness"] if row["tool_id"] == target_tool_id),
        "notes": ["Historical v1 tooling state should survive snapshot loading."],
    }
    v1_binding_payload["tool_bindings"] = [
        historical_binding if row["tool_id"] == target_tool_id else row
        for row in v1_binding_payload["tool_bindings"]
    ]
    v1_readiness_payload["tool_readiness"] = [
        historical_readiness if row["tool_id"] == target_tool_id else row
        for row in v1_readiness_payload["tool_readiness"]
    ]
    write_json(instance_root / "org-versions" / "v1" / "tool-bindings.json", v1_binding_payload)
    write_json(instance_root / "org-versions" / "v1" / "tool-readiness.json", v1_readiness_payload)

    historical_definition_path = instance_root / "org-versions" / "v1" / "generated" / "tools" / f"{target_tool_id}.json"
    historical_definition = json.loads(historical_definition_path.read_text(encoding="utf-8"))
    historical_definition["binding"] = historical_binding
    historical_definition["readiness"] = historical_readiness
    write_json(historical_definition_path, historical_definition)

    active_binding = {
        **next(row for row in runtime_binding_payload["tool_bindings"] if row["tool_id"] == target_tool_id),
        "binding_target": "active-runtime-v2-target",
        "resolution_source": "active-runtime-v2",
    }
    active_readiness = {
        **next(row for row in runtime_readiness_payload["tool_readiness"] if row["tool_id"] == target_tool_id),
        "notes": ["Active runtime should not leak into historical v1 snapshot loading."],
    }
    runtime_binding_payload["tool_bindings"] = [
        active_binding if row["tool_id"] == target_tool_id else row
        for row in runtime_binding_payload["tool_bindings"]
    ]
    runtime_readiness_payload["tool_readiness"] = [
        active_readiness if row["tool_id"] == target_tool_id else row
        for row in runtime_readiness_payload["tool_readiness"]
    ]
    write_json(instance_root / "runtime" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "runtime" / "tool-readiness.json", runtime_readiness_payload)
    blueprint_payload = json.loads((instance_root / "org-versions" / "v1" / "blueprint.json").read_text(encoding="utf-8"))
    skill_catalog_payload = json.loads((instance_root / "org-versions" / "v1" / "skill-catalog.json").read_text(encoding="utf-8"))
    _persist_org_version_snapshot(
        instance_root,
        org_version_id="v2",
        blueprint=blueprint_payload,
        skill_catalog=skill_catalog_payload,
        tooling_snapshot={
            "tool_catalog": dict(instance_company["tooling"]["tool_catalog"]),
            "tool_bindings": list(runtime_binding_payload["tool_bindings"]),
            "tool_readiness": list(runtime_readiness_payload["tool_readiness"]),
        },
    )
    active_org_version = json.loads((instance_root / "active-org-version.json").read_text(encoding="utf-8"))
    active_org_version["org_version_id"] = "v2"
    active_org_version["blueprint_snapshot"] = "org-versions/v2/blueprint.json"
    write_json(instance_root / "active-org-version.json", active_org_version)

    (instance_root / "org-versions" / "v1" / "tool-bindings.json").unlink()
    (instance_root / "org-versions" / "v1" / "tool-readiness.json").unlink()

    historical_company, _historical_skills = load_materialized_company_runtime_snapshot(
        instance_root,
        repo_root=root,
        org_version_id="v1",
    )
    reloaded_binding = next(
        row for row in historical_company["tooling"]["tool_bindings"]
        if row["tool_id"] == target_tool_id
    )
    reloaded_readiness = next(
        row for row in historical_company["tooling"]["tool_readiness"]
        if row["tool_id"] == target_tool_id
    )
    reloaded_definition = next(
        row for row in historical_company["tooling"]["tool_definitions"]
        if row["tool_id"] == target_tool_id
    )

    assert reloaded_binding == historical_binding
    assert reloaded_readiness == historical_readiness
    assert reloaded_definition["binding"] == historical_binding
    assert reloaded_definition["readiness"] == historical_readiness
    assert reloaded_binding != active_binding
    assert reloaded_readiness != active_readiness


def test_historical_snapshot_rebuilds_tool_catalog_when_versioned_catalog_file_is_missing(tmp_path) -> None:
    from opentower_cli.migration_adapter import load_materialized_company_runtime_snapshot

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Historical Tool Catalog Snapshot Forge",
    )
    versioned_tool_catalog_path = instance_root / "org-versions" / "v1" / "tool-catalog.json"
    compatibility_tool_catalog_path = instance_root / "compatibility" / "tool-catalog.json"
    versioned_tool_catalog = json.loads(versioned_tool_catalog_path.read_text(encoding="utf-8"))
    compatibility_tool_catalog = json.loads(compatibility_tool_catalog_path.read_text(encoding="utf-8"))

    compatibility_tool_catalog["tools"][0]["id"] = "compatibility-only-tool"
    compatibility_tool_catalog["tools"][0]["summary"] = "Compatibility-only tool catalog entry"
    write_json(compatibility_tool_catalog_path, compatibility_tool_catalog)
    versioned_tool_catalog_path.unlink()

    historical_company, _historical_skills = load_materialized_company_runtime_snapshot(
        instance_root,
        repo_root=root,
        org_version_id="v1",
    )

    assert historical_company["tooling"]["tool_catalog"] == versioned_tool_catalog
    assert all(
        str(row.get("id", "")).strip() != "compatibility-only-tool"
        for row in historical_company["tooling"]["tool_catalog"]["tools"]
    )
    assert historical_company["tooling"]["tool_bindings"]
    assert historical_company["tooling"]["tool_readiness"]


def test_historical_snapshot_rebuilds_tool_gates_when_versioned_gate_file_is_missing(tmp_path) -> None:
    from opentower_cli.migration_adapter import load_materialized_company_runtime_snapshot

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Historical Tool Gate Snapshot Forge",
    )
    versioned_tool_gates_path = instance_root / "org-versions" / "v1" / "tool-gates.json"
    compatibility_tool_gates_path = instance_root / "compatibility" / "tool-gates.json"
    versioned_tool_gates = json.loads(versioned_tool_gates_path.read_text(encoding="utf-8"))
    compatibility_tool_gates = json.loads(compatibility_tool_gates_path.read_text(encoding="utf-8"))

    compatibility_tool_gates["tool_gates"][0]["tool_gate_id"] = "compatibility-tool-gate"
    compatibility_tool_gates["tool_gates"][0]["allowed_tool_ids"] = []
    compatibility_tool_gates["tool_gates"][0]["required_tool_ids"] = []
    compatibility_tool_gates["tool_gates"][0]["required_capabilities"] = ["compatibility_only_capability"]
    compatibility_tool_gates["tool_gates"][0]["execution_mode"] = "best_effort"
    write_json(compatibility_tool_gates_path, compatibility_tool_gates)
    versioned_tool_gates_path.unlink()

    historical_company, historical_skills = load_materialized_company_runtime_snapshot(
        instance_root,
        repo_root=root,
        org_version_id="v1",
    )

    assert historical_company["tooling"]["tool_gates"] == versioned_tool_gates["tool_gates"]
    assert all(
        str(row.get("tool_gate_id", "")).strip() != "compatibility-tool-gate"
        for row in historical_skills["skills"]
    )
    assert all(
        "compatibility_only_capability" not in row.get("tool_policy", {}).get("required_tool_capabilities", [])
        for row in historical_skills["skills"]
        if isinstance(row, dict)
    )


def test_apply_reorg_preserves_active_runtime_tool_overrides(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Active Runtime Reorg Preserve Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before no-op reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    current_org = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    current_org_shape = json.loads(current_org.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    target_tool_id = instance_company["tooling"]["tool_catalog"]["tools"][0]["id"]
    runtime_binding_payload = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    runtime_readiness_payload = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))
    custom_binding = {
        **next(row for row in runtime_binding_payload["tool_bindings"] if row["tool_id"] == target_tool_id),
        "binding_target": "active-runtime-reorg-target",
        "resolution_source": "manual-override",
    }
    custom_readiness = {
        **next(row for row in runtime_readiness_payload["tool_readiness"] if row["tool_id"] == target_tool_id),
        "notes": ["Preserve this active runtime override across a no-op reorg."],
    }
    runtime_binding_payload["tool_bindings"] = [
        custom_binding if row["tool_id"] == target_tool_id else row
        for row in runtime_binding_payload["tool_bindings"]
    ]
    runtime_readiness_payload["tool_readiness"] = [
        custom_readiness if row["tool_id"] == target_tool_id else row
        for row in runtime_readiness_payload["tool_readiness"]
    ]
    write_json(instance_root / "runtime" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "runtime" / "tool-readiness.json", runtime_readiness_payload)

    generated_tool_definition = json.loads(
        (instance_root / "generated" / "tools" / f"{target_tool_id}.json").read_text(encoding="utf-8")
    )
    generated_tool_definition["binding"] = custom_binding
    generated_tool_definition["readiness"] = custom_readiness
    write_json(instance_root / "generated" / "tools" / f"{target_tool_id}.json", generated_tool_definition)

    proposal = propose_reorg(
        current_org,
        actor="active-runtime-reorg-analyst",
        change_type="noop_reorg",
        rationale="Persist the current active runtime tooling overrides into the next org version.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.0},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org_shape["data"]["org_graph"],
            "role_charters": current_org_shape["data"]["role_charters"],
            "decision_rights": current_org_shape["data"]["decision_rights"],
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        current_org,
        proposal=proposal,
        reviewer="active-runtime-reorg-reviewer",
        rationale="Approve active runtime override preservation coverage.",
        approve=True,
    )
    applied = apply_reorg(current_org, proposal_id=proposal["proposal_id"], actor="active-runtime-reorg-operator")
    assert applied["status"] == "applied"

    persisted_tool_bindings = json.loads((instance_root / "org-versions" / "v2" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_tool_readiness = json.loads((instance_root / "org-versions" / "v2" / "tool-readiness.json").read_text(encoding="utf-8"))
    persisted_binding_row = next(row for row in persisted_tool_bindings["tool_bindings"] if row["tool_id"] == target_tool_id)
    persisted_readiness_row = next(row for row in persisted_tool_readiness["tool_readiness"] if row["tool_id"] == target_tool_id)

    assert persisted_binding_row == custom_binding
    assert persisted_readiness_row == custom_readiness

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_binding_row = next(
        row for row in reloaded_company["tooling"]["tool_bindings"]
        if row["tool_id"] == target_tool_id
    )
    reloaded_readiness_row = next(
        row for row in reloaded_company["tooling"]["tool_readiness"]
        if row["tool_id"] == target_tool_id
    )

    assert reloaded_binding_row == custom_binding
    assert reloaded_readiness_row == custom_readiness


def test_tooling_remediation_backfills_legacy_skill_policy_snapshots(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, _instance_skills, skill_cfg = _seed_tooling_remediation_instance(
        root,
        tmp_path,
        company_name="Legacy Tooling Remediation Forge",
    )
    blueprint_path = instance_root / "org-versions" / "v1" / "blueprint.json"
    skill_catalog_path = instance_root / "org-versions" / "v1" / "skill-catalog.json"
    compatibility_tool_gates_path = instance_root / "compatibility" / "tool-gates.json"
    versioned_tool_gates_path = instance_root / "org-versions" / "v1" / "tool-gates.json"

    blueprint_payload = json.loads(blueprint_path.read_text(encoding="utf-8"))
    blueprint_payload.pop("tool_gates", None)
    blueprint_path.write_text(json.dumps(blueprint_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    skill_catalog_payload = json.loads(skill_catalog_path.read_text(encoding="utf-8"))
    for row in skill_catalog_payload["skills"]:
        row.pop("tool_gate_id", None)
        row.pop("tool_policy", None)
    skill_catalog_path.write_text(json.dumps(skill_catalog_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    versioned_tool_gates_path.unlink()
    compatibility_tool_gates_path.unlink()

    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_skill = next(row for row in instance_skills["skills"] if row["id"] == skill_cfg["id"])
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    remediation_records = build_tooling_remediation_candidates(
        ctx,
        actor="legacy-tooling-remediation-analyst",
        scope_type="skill",
        scope_id=skill_cfg["id"],
    )

    assert remediation_records
    assert all(
        any(
            snapshot["skill_id"] == skill_cfg["id"]
            and snapshot["tool_policy"] == reloaded_skill["tool_policy"]
            and snapshot["tool_gate_id"] == reloaded_skill["tool_gate_id"]
            and snapshot["tool_gate"]
            for snapshot in row["data"]["skill_policy_snapshots"]
        )
        for row in remediation_records
    )


def test_tooling_remediation_uses_latest_org_version_policy_after_reorg(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills, skill_cfg = _seed_tooling_remediation_instance(
        root,
        tmp_path,
        company_name="Reorg Tooling Remediation Version Forge",
    )
    target_tool_id = skill_cfg["tool_policy"]["allowed_tool_ids"][0]
    target_capability = next(
        capability
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["id"] == target_tool_id
        for capability in [str(item).strip() for item in row.get("capabilities", []) if str(item).strip()]
    )
    v1_policy = dict(skill_cfg["tool_policy"])
    v2_policy = {
        "execution_mode": "required",
        "allow_degraded_tools": False,
        "allowed_tool_ids": [target_tool_id],
        "required_tool_ids": [target_tool_id],
        "prohibited_tool_ids": [],
        "required_tool_capabilities": [target_capability],
        "prohibited_tool_capabilities": [],
    }

    proposed_skill_catalog = json.loads(json.dumps(instance_skills))
    target_skill = next(row for row in proposed_skill_catalog["skills"] if row["id"] == skill_cfg["id"])
    target_skill["tool_policy"] = v2_policy

    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        ctx,
        actor="tooling-remediation-version-analyst",
        change_type="policy_refresh",
        rationale="Change the active tool policy after a tooling incident to verify remediation snapshot versioning.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.01},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": proposed_skill_catalog,
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="tooling-remediation-version-reviewer",
        rationale="Approve org-version remediation snapshot regression coverage.",
        approve=True,
    )
    applied = apply_reorg(
        ctx,
        proposal_id=proposal["proposal_id"],
        actor="tooling-remediation-version-operator",
    )
    assert applied["status"] == "applied"

    reloaded_company, reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_ctx = load_or_init_kernel(layout, reloaded_company)
    reloaded_skill = next(row for row in reloaded_skills["skills"] if row["id"] == skill_cfg["id"])
    assert reloaded_skill["tool_policy"] == v2_policy
    v2_ready_tool_id = next(
        str(row.get("tool_id", "")).strip()
        for row in reloaded_company["tooling"]["tool_readiness"]
        if isinstance(row, dict)
        and (str(row.get("status", "")).strip() or str(row.get("readiness", "")).strip()) == "ready"
        and str(row.get("tool_id", "")).strip()
    )
    v2_run_skills = json.loads(json.dumps(reloaded_skills))
    v2_run_skill = next(row for row in v2_run_skills["skills"] if row["id"] == skill_cfg["id"])
    v2_run_skill["tool_policy"] = {
        "execution_mode": "best_effort",
        "allow_degraded_tools": False,
        "allowed_tool_ids": [v2_ready_tool_id],
        "required_tool_ids": [],
        "prohibited_tool_ids": [],
        "required_tool_capabilities": [],
        "prohibited_tool_capabilities": [],
    }
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=reloaded_company,
        instance_skills=v2_run_skills,
        objective="Create a v2 tooling run after the policy refresh.",
        skill_id=skill_cfg["id"],
    )
    reloaded_company, reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_ctx = load_or_init_kernel(layout, reloaded_company)
    reloaded_skill = next(row for row in reloaded_skills["skills"] if row["id"] == skill_cfg["id"])

    remediation_records = build_tooling_remediation_candidates(
        reloaded_ctx,
        actor="tooling-remediation-version-analyst",
        scope_type="skill",
        scope_id=skill_cfg["id"],
    )

    assert remediation_records
    assert all(row["data"]["policy_org_version_id"] == "v2" for row in remediation_records)
    assert all(
        any(
            snapshot["skill_id"] == skill_cfg["id"]
            and snapshot["tool_policy"] == v2_policy
            and snapshot["tool_policy"] != v1_policy
            for snapshot in row["data"]["skill_policy_snapshots"]
        )
        for row in remediation_records
    )


def test_tooling_remediation_honors_pinned_org_version_policy_after_reorg(tmp_path) -> None:
    from opentower_cli.collaboration_kernel import PerformanceFilters

    root = repo_root()
    instance_root, instance_company, instance_skills, skill_cfg = _seed_tooling_remediation_instance(
        root,
        tmp_path,
        company_name="Pinned Reorg Tooling Remediation Version Forge",
    )
    target_tool_id = skill_cfg["tool_policy"]["allowed_tool_ids"][0]
    target_capability = next(
        capability
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["id"] == target_tool_id
        for capability in [str(item).strip() for item in row.get("capabilities", []) if str(item).strip()]
    )
    v1_policy = dict(skill_cfg["tool_policy"])
    v2_policy = {
        "execution_mode": "required",
        "allow_degraded_tools": False,
        "allowed_tool_ids": [target_tool_id],
        "required_tool_ids": [target_tool_id],
        "prohibited_tool_ids": [],
        "required_tool_capabilities": [target_capability],
        "prohibited_tool_capabilities": [],
    }

    proposed_skill_catalog = json.loads(json.dumps(instance_skills))
    target_skill = next(row for row in proposed_skill_catalog["skills"] if row["id"] == skill_cfg["id"])
    target_skill["tool_policy"] = v2_policy

    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        ctx,
        actor="tooling-remediation-version-analyst",
        change_type="policy_refresh",
        rationale="Change the active tool policy after a tooling incident to verify pinned remediation snapshots.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.01},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "skill_catalog": proposed_skill_catalog,
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="tooling-remediation-version-reviewer",
        rationale="Approve pinned org-version remediation snapshot regression coverage.",
        approve=True,
    )
    applied = apply_reorg(
        ctx,
        proposal_id=proposal["proposal_id"],
        actor="tooling-remediation-version-operator",
    )
    assert applied["status"] == "applied"

    reloaded_company, reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    v2_ready_tool_id = next(
        str(row.get("tool_id", "")).strip()
        for row in reloaded_company["tooling"]["tool_readiness"]
        if isinstance(row, dict)
        and (str(row.get("status", "")).strip() or str(row.get("readiness", "")).strip()) == "ready"
        and str(row.get("tool_id", "")).strip()
    )
    v2_run_skills = json.loads(json.dumps(reloaded_skills))
    v2_run_skill = next(row for row in v2_run_skills["skills"] if row["id"] == skill_cfg["id"])
    v2_run_skill["tool_policy"] = {
        "execution_mode": "best_effort",
        "allow_degraded_tools": False,
        "allowed_tool_ids": [v2_ready_tool_id],
        "required_tool_ids": [],
        "prohibited_tool_ids": [],
        "required_tool_capabilities": [],
        "prohibited_tool_capabilities": [],
    }
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=reloaded_company,
        instance_skills=v2_run_skills,
        objective="Create a v2 tooling run after the policy refresh.",
        skill_id=skill_cfg["id"],
    )
    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_ctx = load_or_init_kernel(layout, reloaded_company)

    remediation_records = build_tooling_remediation_candidates(
        reloaded_ctx,
        actor="tooling-remediation-version-analyst",
        scope_type="skill",
        scope_id=skill_cfg["id"],
        filters=PerformanceFilters(org_version_id="v1"),
    )

    assert remediation_records
    assert all(row["data"]["policy_org_version_id"] == "v1" for row in remediation_records)
    assert all(
        any(
            snapshot["skill_id"] == skill_cfg["id"]
            and snapshot["tool_policy"] == v1_policy
            and snapshot["tool_policy"] != v2_policy
            for snapshot in row["data"]["skill_policy_snapshots"]
        )
        for row in remediation_records
    )


def test_load_runtime_merges_partial_skill_tool_policy_with_gate_defaults(tmp_path) -> None:
    from opentower_cli.company_builder import tool_policy_from_gate

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Partial Tool Policy Merge Forge",
    )
    skill_catalog_path = instance_root / "org-versions" / "v1" / "skill-catalog.json"
    tool_gates_path = instance_root / "org-versions" / "v1" / "tool-gates.json"
    skill_catalog_payload = json.loads(skill_catalog_path.read_text(encoding="utf-8"))
    tool_gates_payload = json.loads(tool_gates_path.read_text(encoding="utf-8"))
    target_skill = skill_catalog_payload["skills"][0]
    target_gate = next(row for row in tool_gates_payload["tool_gates"] if row["skill_id"] == target_skill["id"])
    partial_policy = {
        "execution_mode": "best_effort" if str(target_gate.get("execution_mode", "")).strip() != "best_effort" else "required",
    }
    target_skill["tool_policy"] = partial_policy
    skill_catalog_path.write_text(json.dumps(skill_catalog_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    reloaded_company, reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_skill = next(row for row in reloaded_skills["skills"] if row["id"] == target_skill["id"])
    expected_policy = tool_policy_from_gate(target_gate)
    expected_policy["execution_mode"] = partial_policy["execution_mode"]

    assert reloaded_company["tooling"]["tool_gates"]
    assert reloaded_skill["tool_policy"] == expected_policy


def test_propose_reorg_preserves_existing_tool_policy_overrides(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Reorg Tool Policy Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before tool policy preservation reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    blueprint_path = instance_root / "org-versions" / "v1" / "blueprint.json"
    skill_catalog_path = instance_root / "org-versions" / "v1" / "skill-catalog.json"
    tool_gates_path = instance_root / "org-versions" / "v1" / "tool-gates.json"
    blueprint_payload = json.loads(blueprint_path.read_text(encoding="utf-8"))
    skill_catalog_payload = json.loads(skill_catalog_path.read_text(encoding="utf-8"))
    tool_gates_payload = json.loads(tool_gates_path.read_text(encoding="utf-8"))
    target_skill = skill_catalog_payload["skills"][0]
    target_gate = next(row for row in tool_gates_payload["tool_gates"] if row["skill_id"] == target_skill["id"])
    allowed_tool_ids = list(target_gate["allowed_tool_ids"])
    assert len(allowed_tool_ids) >= 2
    custom_policy = {
        "execution_mode": "required",
        "allow_degraded_tools": False,
        "allowed_tool_ids": [allowed_tool_ids[0]],
        "required_tool_ids": [allowed_tool_ids[0]],
        "prohibited_tool_ids": [allowed_tool_ids[1]],
        "required_tool_capabilities": ["read_files"],
        "prohibited_tool_capabilities": ["history"],
    }
    target_skill["tool_policy"] = custom_policy
    target_gate["execution_mode"] = custom_policy["execution_mode"]
    target_gate["allow_degraded_tools"] = custom_policy["allow_degraded_tools"]
    target_gate["allowed_tool_ids"] = list(custom_policy["allowed_tool_ids"])
    target_gate["required_tool_ids"] = list(custom_policy["required_tool_ids"])
    target_gate["prohibited_tool_ids"] = list(custom_policy["prohibited_tool_ids"])
    target_gate["required_capabilities"] = list(custom_policy["required_tool_capabilities"])
    target_gate["prohibited_capabilities"] = list(custom_policy["prohibited_tool_capabilities"])
    blueprint_payload["tool_gates"] = tool_gates_payload["tool_gates"]
    skill_catalog_path.write_text(json.dumps(skill_catalog_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tool_gates_path.write_text(json.dumps(tool_gates_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    blueprint_path.write_text(json.dumps(blueprint_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        ctx,
        actor="tool-policy-preserve-analyst",
        change_type="policy_refresh",
        rationale="Refresh a non-tooling blueprint section while preserving the active tool policy baseline.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.01},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "blueprint_overrides": {
                "policy_constraints": {
                    **ctx.blueprint.get("policy_constraints", {}),
                    "memory_policy": "Preserve tool policy while refreshing policy constraints.",
                },
            },
        },
        evidence_scope_type="company",
    )

    proposed_skill = next(row for row in proposal["proposed_skill_catalog"]["skills"] if row["id"] == target_skill["id"])
    proposed_gate = next(row for row in proposal["proposed_blueprint"]["tool_gates"] if row["skill_id"] == target_skill["id"])
    assert proposed_skill["tool_policy"] == custom_policy
    assert proposed_gate["allowed_tool_ids"] == custom_policy["allowed_tool_ids"]
    assert proposed_gate["required_tool_ids"] == custom_policy["required_tool_ids"]
    assert proposed_gate["prohibited_tool_ids"] == custom_policy["prohibited_tool_ids"]
    assert proposed_gate["required_capabilities"] == custom_policy["required_tool_capabilities"]
    assert proposed_gate["prohibited_capabilities"] == custom_policy["prohibited_tool_capabilities"]


def test_apply_reorg_persists_updated_tool_gate_snapshot(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Reorg Tool Gate Persistence Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before persisted tool gate reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    blueprint_path = instance_root / "org-versions" / "v1" / "blueprint.json"
    skill_catalog_path = instance_root / "org-versions" / "v1" / "skill-catalog.json"
    tool_gates_path = instance_root / "org-versions" / "v1" / "tool-gates.json"
    blueprint_payload = json.loads(blueprint_path.read_text(encoding="utf-8"))
    skill_catalog_payload = json.loads(skill_catalog_path.read_text(encoding="utf-8"))
    tool_gates_payload = json.loads(tool_gates_path.read_text(encoding="utf-8"))
    target_skill = skill_catalog_payload["skills"][0]
    target_gate = next(row for row in tool_gates_payload["tool_gates"] if row["skill_id"] == target_skill["id"])
    allowed_tool_ids = list(target_gate["allowed_tool_ids"])
    assert len(allowed_tool_ids) >= 2
    custom_policy = {
        "execution_mode": "required",
        "allow_degraded_tools": False,
        "allowed_tool_ids": [allowed_tool_ids[0]],
        "required_tool_ids": [allowed_tool_ids[0]],
        "prohibited_tool_ids": [allowed_tool_ids[1]],
        "required_tool_capabilities": ["read_files"],
        "prohibited_tool_capabilities": ["history"],
    }
    target_skill["tool_policy"] = custom_policy
    target_gate["execution_mode"] = custom_policy["execution_mode"]
    target_gate["allow_degraded_tools"] = custom_policy["allow_degraded_tools"]
    target_gate["allowed_tool_ids"] = list(custom_policy["allowed_tool_ids"])
    target_gate["required_tool_ids"] = list(custom_policy["required_tool_ids"])
    target_gate["prohibited_tool_ids"] = list(custom_policy["prohibited_tool_ids"])
    target_gate["required_capabilities"] = list(custom_policy["required_tool_capabilities"])
    target_gate["prohibited_capabilities"] = list(custom_policy["prohibited_tool_capabilities"])
    blueprint_payload["tool_gates"] = tool_gates_payload["tool_gates"]
    skill_catalog_path.write_text(json.dumps(skill_catalog_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tool_gates_path.write_text(json.dumps(tool_gates_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    blueprint_path.write_text(json.dumps(blueprint_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        ctx,
        actor="tool-gate-persist-analyst",
        change_type="policy_refresh",
        rationale="Refresh a non-tooling blueprint section while persisting the active tool gate baseline.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.01},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "blueprint_overrides": {
                "policy_constraints": {
                    **ctx.blueprint.get("policy_constraints", {}),
                    "memory_policy": "Persist tool gates while refreshing policy constraints.",
                },
            },
        },
        evidence_scope_type="company",
    )
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="tool-gate-persist-reviewer",
        rationale="Approve persisted tool gate regression coverage.",
        approve=True,
    )

    applied = apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="tool-gate-persist-operator")
    assert applied["status"] == "applied"

    persisted_tool_gates = json.loads((instance_root / "org-versions" / "v2" / "tool-gates.json").read_text(encoding="utf-8"))
    persisted_gate = next(row for row in persisted_tool_gates["tool_gates"] if row["skill_id"] == target_skill["id"])
    assert persisted_gate["allowed_tool_ids"] == custom_policy["allowed_tool_ids"]
    assert persisted_gate["required_tool_ids"] == custom_policy["required_tool_ids"]
    assert persisted_gate["prohibited_tool_ids"] == custom_policy["prohibited_tool_ids"]
    assert persisted_gate["required_capabilities"] == custom_policy["required_tool_capabilities"]
    assert persisted_gate["prohibited_capabilities"] == custom_policy["prohibited_tool_capabilities"]

    reloaded_company, reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_gate = next(row for row in reloaded_company["tooling"]["tool_gates"] if row["skill_id"] == target_skill["id"])
    reloaded_skill = next(row for row in reloaded_skills["skills"] if row["id"] == target_skill["id"])
    assert reloaded_skill["tool_policy"] == custom_policy
    assert reloaded_gate["allowed_tool_ids"] == custom_policy["allowed_tool_ids"]
    assert reloaded_gate["required_tool_ids"] == custom_policy["required_tool_ids"]
    assert reloaded_gate["prohibited_tool_ids"] == custom_policy["prohibited_tool_ids"]
    assert reloaded_gate["required_capabilities"] == custom_policy["required_tool_capabilities"]
    assert reloaded_gate["prohibited_capabilities"] == custom_policy["prohibited_tool_capabilities"]


def test_apply_reorg_preserves_explicit_empty_tool_policy_overrides(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Reorg Explicit Empty Tool Policy Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before explicit empty tool policy reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    blueprint_path = instance_root / "org-versions" / "v1" / "blueprint.json"
    skill_catalog_path = instance_root / "org-versions" / "v1" / "skill-catalog.json"
    tool_gates_path = instance_root / "org-versions" / "v1" / "tool-gates.json"
    blueprint_payload = json.loads(blueprint_path.read_text(encoding="utf-8"))
    skill_catalog_payload = json.loads(skill_catalog_path.read_text(encoding="utf-8"))
    tool_gates_payload = json.loads(tool_gates_path.read_text(encoding="utf-8"))
    target_skill = skill_catalog_payload["skills"][0]
    target_gate = next(row for row in tool_gates_payload["tool_gates"] if row["skill_id"] == target_skill["id"])
    custom_policy = {
        "execution_mode": "best_effort",
        "allow_degraded_tools": False,
        "allowed_tool_ids": [],
        "required_tool_ids": [],
        "prohibited_tool_ids": [],
        "required_tool_capabilities": [],
        "prohibited_tool_capabilities": [],
    }
    target_skill["tool_policy"] = custom_policy
    target_gate["execution_mode"] = custom_policy["execution_mode"]
    target_gate["allow_degraded_tools"] = custom_policy["allow_degraded_tools"]
    target_gate["allowed_tool_ids"] = []
    target_gate["required_tool_ids"] = []
    target_gate["prohibited_tool_ids"] = []
    target_gate["required_capabilities"] = []
    target_gate["prohibited_capabilities"] = []
    target_gate["preferred_tool_ids"] = []
    blueprint_payload["tool_gates"] = tool_gates_payload["tool_gates"]
    skill_catalog_path.write_text(json.dumps(skill_catalog_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tool_gates_path.write_text(json.dumps(tool_gates_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    blueprint_path.write_text(json.dumps(blueprint_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        ctx,
        actor="tool-policy-empty-preserve-analyst",
        change_type="policy_refresh",
        rationale="Refresh a non-tooling blueprint section while preserving explicit deny-all overrides.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.01},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "blueprint_overrides": {
                "policy_constraints": {
                    **ctx.blueprint.get("policy_constraints", {}),
                    "memory_policy": "Preserve explicit empty tool policy overrides.",
                },
            },
        },
        evidence_scope_type="company",
    )

    proposed_skill = next(row for row in proposal["proposed_skill_catalog"]["skills"] if row["id"] == target_skill["id"])
    proposed_gate = next(row for row in proposal["proposed_blueprint"]["tool_gates"] if row["skill_id"] == target_skill["id"])
    assert proposed_skill["tool_policy"] == custom_policy
    assert proposed_gate["allowed_tool_ids"] == []
    assert proposed_gate["required_tool_ids"] == []
    assert proposed_gate["prohibited_tool_ids"] == []
    assert proposed_gate["required_capabilities"] == []
    assert proposed_gate["prohibited_capabilities"] == []
    assert proposed_gate["preferred_tool_ids"] == []

    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="tool-policy-empty-preserve-reviewer",
        rationale="Approve explicit empty tool policy preservation regression coverage.",
        approve=True,
    )
    applied = apply_reorg(
        ctx,
        proposal_id=proposal["proposal_id"],
        actor="tool-policy-empty-preserve-operator",
    )
    assert applied["status"] == "applied"

    persisted_tool_gates = json.loads((instance_root / "org-versions" / "v2" / "tool-gates.json").read_text(encoding="utf-8"))
    persisted_gate = next(row for row in persisted_tool_gates["tool_gates"] if row["skill_id"] == target_skill["id"])
    assert persisted_gate["allowed_tool_ids"] == []
    assert persisted_gate["required_tool_ids"] == []
    assert persisted_gate["prohibited_tool_ids"] == []
    assert persisted_gate["required_capabilities"] == []
    assert persisted_gate["prohibited_capabilities"] == []
    assert persisted_gate["preferred_tool_ids"] == []

    reloaded_company, reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_gate = next(row for row in reloaded_company["tooling"]["tool_gates"] if row["skill_id"] == target_skill["id"])
    reloaded_skill = next(row for row in reloaded_skills["skills"] if row["id"] == target_skill["id"])
    assert reloaded_skill["tool_policy"] == custom_policy
    assert reloaded_gate["allowed_tool_ids"] == []
    assert reloaded_gate["required_tool_ids"] == []
    assert reloaded_gate["prohibited_tool_ids"] == []
    assert reloaded_gate["required_capabilities"] == []
    assert reloaded_gate["prohibited_capabilities"] == []
    assert reloaded_gate["preferred_tool_ids"] == []


def test_propose_reorg_drops_stale_capability_constraints_from_preserved_tool_policy(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Reorg Capability Filter Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before stale capability reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    blueprint_path = instance_root / "org-versions" / "v1" / "blueprint.json"
    skill_catalog_path = instance_root / "org-versions" / "v1" / "skill-catalog.json"
    tool_gates_path = instance_root / "org-versions" / "v1" / "tool-gates.json"
    blueprint_payload = json.loads(blueprint_path.read_text(encoding="utf-8"))
    skill_catalog_payload = json.loads(skill_catalog_path.read_text(encoding="utf-8"))
    tool_gates_payload = json.loads(tool_gates_path.read_text(encoding="utf-8"))
    target_skill = skill_catalog_payload["skills"][0]
    target_gate = next(row for row in tool_gates_payload["tool_gates"] if row["skill_id"] == target_skill["id"])
    old_tool_id = target_gate["allowed_tool_ids"][0]
    runtime_binding = next(row for row in instance_company["tooling"]["tool_bindings"] if row["tool_id"] == old_tool_id)
    runtime_readiness = next(row for row in instance_company["tooling"]["tool_readiness"] if row["tool_id"] == old_tool_id)
    custom_policy = {
        "execution_mode": "required",
        "allow_degraded_tools": False,
        "allowed_tool_ids": [old_tool_id],
        "required_tool_ids": [old_tool_id],
        "required_tool_capabilities": ["legacy_only_capability"],
        "prohibited_tool_capabilities": ["legacy_forbidden_capability"],
    }
    target_skill["tool_policy"] = custom_policy
    target_gate["execution_mode"] = custom_policy["execution_mode"]
    target_gate["allow_degraded_tools"] = custom_policy["allow_degraded_tools"]
    target_gate["allowed_tool_ids"] = list(custom_policy["allowed_tool_ids"])
    target_gate["required_tool_ids"] = list(custom_policy["required_tool_ids"])
    target_gate["required_capabilities"] = list(custom_policy["required_tool_capabilities"])
    target_gate["prohibited_capabilities"] = list(custom_policy["prohibited_tool_capabilities"])
    blueprint_payload["tool_gates"] = tool_gates_payload["tool_gates"]
    skill_catalog_path.write_text(json.dumps(skill_catalog_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tool_gates_path.write_text(json.dumps(tool_gates_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    blueprint_path.write_text(json.dumps(blueprint_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    replacement_tool_id = f"{old_tool_id}-replacement"
    replacement_tool_catalog = []
    for row in blueprint_payload["tool_catalog"]["tools"]:
        updated_row = dict(row)
        if row["id"] == old_tool_id:
            updated_row["id"] = replacement_tool_id
            updated_row["capabilities"] = ["replacement_capability"]
        replacement_tool_catalog.append(updated_row)
    replacement_tool_bindings = []
    for row in blueprint_payload["tool_bindings"]:
        if row["tool_id"] == old_tool_id:
            replacement_tool_bindings.append(
                {
                    **runtime_binding,
                    "tool_id": replacement_tool_id,
                    "binding_id": f"{replacement_tool_id}-binding",
                }
            )
        else:
            replacement_tool_bindings.append(dict(row))
    replacement_tool_readiness = []
    for row in blueprint_payload["tool_readiness"]:
        if row["tool_id"] == old_tool_id:
            replacement_tool_readiness.append(
                {
                    **runtime_readiness,
                    "tool_id": replacement_tool_id,
                }
            )
        else:
            replacement_tool_readiness.append(dict(row))

    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    current_org = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    current_org_shape = json.loads(current_org.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        current_org,
        actor="tool-capability-filter-analyst",
        change_type="tooling_replace",
        rationale="Replace a governed tool and drop capability constraints that the new catalog no longer exposes.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.02},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org_shape["data"]["org_graph"],
            "role_charters": current_org_shape["data"]["role_charters"],
            "decision_rights": current_org_shape["data"]["decision_rights"],
            "blueprint_overrides": {
                "tool_catalog": {"tools": replacement_tool_catalog},
                "tool_bindings": replacement_tool_bindings,
                "tool_readiness": replacement_tool_readiness,
            },
        },
        evidence_scope_type="company",
    )

    proposed_skill = next(row for row in proposal["proposed_skill_catalog"]["skills"] if row["id"] == target_skill["id"])
    proposed_gate = next(row for row in proposal["proposed_blueprint"]["tool_gates"] if row["skill_id"] == target_skill["id"])
    assert old_tool_id not in proposed_skill["tool_policy"].get("allowed_tool_ids", [])
    assert old_tool_id not in proposed_skill["tool_policy"].get("required_tool_ids", [])
    assert proposed_skill["tool_policy"].get("required_tool_capabilities") in (None, [])
    assert proposed_skill["tool_policy"].get("prohibited_tool_capabilities") in (None, [])
    assert proposed_gate["required_capabilities"] == []
    assert proposed_gate["prohibited_capabilities"] == []


def test_reorg_tool_replacement_drops_stale_policy_ids_and_persists_runtime_tooling(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Reorg Tool Replacement Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before tool replacement reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    blueprint_path = instance_root / "org-versions" / "v1" / "blueprint.json"
    blueprint_payload = json.loads(blueprint_path.read_text(encoding="utf-8"))
    current_org = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    current_org_shape = json.loads(current_org.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    old_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "workspace_io"
    )
    replacement_tool_id = f"{old_tool_id}-replacement"
    runtime_binding = next(row for row in instance_company["tooling"]["tool_bindings"] if row["tool_id"] == old_tool_id)
    runtime_readiness = next(row for row in instance_company["tooling"]["tool_readiness"] if row["tool_id"] == old_tool_id)

    replacement_tool_catalog = []
    for row in blueprint_payload["tool_catalog"]["tools"]:
        updated_row = dict(row)
        if row["id"] == old_tool_id:
            updated_row["id"] = replacement_tool_id
        replacement_tool_catalog.append(updated_row)
    replacement_tool_bindings = []
    for row in blueprint_payload["tool_bindings"]:
        if row["tool_id"] == old_tool_id:
            replacement_tool_bindings.append(
                {
                    **runtime_binding,
                    "tool_id": replacement_tool_id,
                    "binding_id": f"{replacement_tool_id}-binding",
                }
            )
        else:
            replacement_tool_bindings.append(dict(row))
    replacement_tool_readiness = []
    for row in blueprint_payload["tool_readiness"]:
        if row["tool_id"] == old_tool_id:
            replacement_tool_readiness.append(
                {
                    **runtime_readiness,
                    "tool_id": replacement_tool_id,
                }
            )
        else:
            replacement_tool_readiness.append(dict(row))

    proposal = propose_reorg(
        current_org,
        actor="tool-replacement-analyst",
        change_type="tooling_replace",
        rationale="Replace a governed tool id and persist the updated tooling runtime snapshot.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.02},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org_shape["data"]["org_graph"],
            "role_charters": current_org_shape["data"]["role_charters"],
            "decision_rights": current_org_shape["data"]["decision_rights"],
            "blueprint_overrides": {
                "tool_catalog": {"tools": replacement_tool_catalog},
                "tool_bindings": replacement_tool_bindings,
                "tool_readiness": replacement_tool_readiness,
            },
        },
        evidence_scope_type="company",
    )

    assert all(
        old_tool_id not in row["allowed_tool_ids"]
        and old_tool_id not in row["required_tool_ids"]
        and old_tool_id not in row["prohibited_tool_ids"]
        for row in proposal["proposed_blueprint"]["tool_gates"]
    )
    assert all(
        old_tool_id not in row["tool_policy"].get("allowed_tool_ids", [])
        and old_tool_id not in row["tool_policy"].get("required_tool_ids", [])
        and old_tool_id not in row["tool_policy"].get("prohibited_tool_ids", [])
        for row in proposal["proposed_skill_catalog"]["skills"]
        if isinstance(row.get("tool_policy"), dict)
    )

    review_reorg_with_evidence(
        current_org,
        proposal=proposal,
        reviewer="tool-replacement-reviewer",
        rationale="Approve tool replacement runtime persistence coverage.",
        approve=True,
    )
    applied = apply_reorg(current_org, proposal_id=proposal["proposal_id"], actor="tool-replacement-operator")
    assert applied["status"] == "applied"

    persisted_tool_catalog = json.loads((instance_root / "org-versions" / "v2" / "tool-catalog.json").read_text(encoding="utf-8"))
    persisted_tool_bindings = json.loads((instance_root / "org-versions" / "v2" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_tool_readiness = json.loads((instance_root / "org-versions" / "v2" / "tool-readiness.json").read_text(encoding="utf-8"))
    active_tool_bindings = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    active_tool_readiness = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))

    assert replacement_tool_id in {row["id"] for row in persisted_tool_catalog["tools"]}
    assert old_tool_id not in {row["id"] for row in persisted_tool_catalog["tools"]}
    assert replacement_tool_id in {row["tool_id"] for row in persisted_tool_bindings["tool_bindings"]}
    assert old_tool_id not in {row["tool_id"] for row in persisted_tool_bindings["tool_bindings"]}
    assert replacement_tool_id in {row["tool_id"] for row in persisted_tool_readiness["tool_readiness"]}
    assert old_tool_id not in {row["tool_id"] for row in persisted_tool_readiness["tool_readiness"]}
    assert replacement_tool_id in {row["tool_id"] for row in active_tool_bindings["tool_bindings"]}
    assert replacement_tool_id in {row["tool_id"] for row in active_tool_readiness["tool_readiness"]}
    assert (instance_root / "generated" / "tools" / f"{replacement_tool_id}.json").exists()

    reloaded_company, reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    assert replacement_tool_id in {row["id"] for row in reloaded_company["tooling"]["tool_catalog"]["tools"]}
    assert old_tool_id not in {row["id"] for row in reloaded_company["tooling"]["tool_catalog"]["tools"]}
    assert replacement_tool_id in {row["tool_id"] for row in reloaded_company["tooling"]["tool_bindings"]}
    assert replacement_tool_id in {row["tool_id"] for row in reloaded_company["tooling"]["tool_readiness"]}
    assert replacement_tool_id in {row["tool_id"] for row in reloaded_company["tooling"]["tool_definitions"]}
    assert all(
        old_tool_id not in row["tool_policy"].get("allowed_tool_ids", [])
        and old_tool_id not in row["tool_policy"].get("required_tool_ids", [])
        and old_tool_id not in row["tool_policy"].get("prohibited_tool_ids", [])
        for row in reloaded_skills["skills"]
        if isinstance(row.get("tool_policy"), dict)
    )


def test_reorg_tool_free_catalog_persists_empty_runtime_snapshot(tmp_path) -> None:
    from opentower_cli.collaboration_kernel import _persist_org_version_snapshot

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Tool Free Reorg Forge",
    )
    blueprint_payload = json.loads((instance_root / "org-versions" / "v1" / "blueprint.json").read_text(encoding="utf-8"))
    skill_catalog_payload = json.loads((instance_root / "org-versions" / "v1" / "skill-catalog.json").read_text(encoding="utf-8"))
    stale_tool_bindings = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    stale_tool_readiness = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))
    initial_tool_ids = [
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
    ]

    _persist_org_version_snapshot(
        instance_root,
        org_version_id="v2",
        blueprint=blueprint_payload,
        skill_catalog=skill_catalog_payload,
        tooling_snapshot={
            "tool_catalog": {"tools": []},
            "tool_bindings": [],
            "tool_readiness": [],
        },
    )
    assert json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8")) == stale_tool_bindings
    assert json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8")) == stale_tool_readiness
    active_org_version = json.loads((instance_root / "active-org-version.json").read_text(encoding="utf-8"))
    active_org_version["org_version_id"] = "v2"
    active_org_version["blueprint_snapshot"] = "org-versions/v2/blueprint.json"
    write_json(instance_root / "active-org-version.json", active_org_version)

    persisted_tool_catalog = json.loads((instance_root / "org-versions" / "v2" / "tool-catalog.json").read_text(encoding="utf-8"))
    persisted_tool_bindings = json.loads((instance_root / "org-versions" / "v2" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_tool_readiness = json.loads((instance_root / "org-versions" / "v2" / "tool-readiness.json").read_text(encoding="utf-8"))
    active_tool_bindings = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    active_tool_readiness = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))

    assert initial_tool_ids
    assert persisted_tool_catalog["tools"] == []
    assert persisted_tool_bindings["tool_bindings"] == []
    assert persisted_tool_readiness["tool_readiness"] == []
    assert active_tool_bindings == stale_tool_bindings
    assert active_tool_readiness == stale_tool_readiness
    assert (instance_root / "generated" / "tools" / f"{initial_tool_ids[0]}.json").exists()

    reloaded_company, reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    assert reloaded_company["tooling"]["tool_catalog"]["tools"] == []
    assert reloaded_company["tooling"]["tool_bindings"] == []
    assert reloaded_company["tooling"]["tool_readiness"] == []
    assert reloaded_company["tooling"]["tool_definitions"] == []
    assert reloaded_skills["skills"]


def test_apply_reorg_allows_tool_free_catalog_blueprints(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills, _skill_cfg, _run_id, _evidence_ids = complete_reviewed_run(
        root=root,
        tmp_path=tmp_path,
        company_name="Tool Free Reorg Apply Forge",
        objective="Create governed evidence before applying a tool-free reorg",
    )
    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    proposal = propose_reorg(
        ctx,
        actor="tool-free-reorg-analyst",
        change_type="boundary_change",
        rationale="Temporarily clear the tool catalog while validating empty tooling snapshot support.",
        expected_kpi_impact={"throughput_delta": -0.1},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org["data"]["org_graph"],
            "role_charters": current_org["data"]["role_charters"],
            "decision_rights": current_org["data"]["decision_rights"],
            "blueprint_overrides": {
                "tool_catalog": {"tools": []},
            },
        },
        evidence_scope_type="company",
    )

    assert all(not row["allowed_tool_ids"] for row in proposal["proposed_blueprint"]["tool_gates"])
    assert all(not row["preferred_tool_ids"] for row in proposal["proposed_blueprint"]["tool_gates"])
    review_reorg_with_evidence(
        ctx,
        proposal=proposal,
        reviewer="tool-free-reorg-reviewer",
        rationale="Approve tool-free reorg regression coverage.",
        approve=True,
    )
    applied = apply_reorg(
        ctx,
        proposal_id=proposal["proposal_id"],
        actor="tool-free-reorg-operator",
    )
    assert applied["status"] == "applied"

    persisted_tool_catalog = json.loads((instance_root / "org-versions" / "v2" / "tool-catalog.json").read_text(encoding="utf-8"))
    persisted_tool_bindings = json.loads((instance_root / "org-versions" / "v2" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_tool_readiness = json.loads((instance_root / "org-versions" / "v2" / "tool-readiness.json").read_text(encoding="utf-8"))
    persisted_tool_gates = json.loads((instance_root / "org-versions" / "v2" / "tool-gates.json").read_text(encoding="utf-8"))
    assert persisted_tool_catalog["tools"] == []
    assert persisted_tool_bindings["tool_bindings"] == []
    assert persisted_tool_readiness["tool_readiness"] == []
    assert all(not row["allowed_tool_ids"] for row in persisted_tool_gates["tool_gates"])
    assert all(not row["preferred_tool_ids"] for row in persisted_tool_gates["tool_gates"])


def test_reorg_tool_catalog_change_preserves_unchanged_runtime_state(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Tool State Preservation Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before partial tooling reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    blueprint_path = instance_root / "org-versions" / "v1" / "blueprint.json"
    blueprint_payload = json.loads(blueprint_path.read_text(encoding="utf-8"))
    current_org = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    current_org_shape = json.loads(current_org.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    old_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["kind"] == "workspace_io"
    )
    preserved_tool_id = next(
        row["id"]
        for row in instance_company["tooling"]["tool_catalog"]["tools"]
        if row["id"] != old_tool_id
    )
    replacement_tool_id = f"{old_tool_id}-replacement"

    runtime_binding_payload = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    runtime_readiness_payload = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))
    preserved_binding = next(
        row for row in runtime_binding_payload["tool_bindings"]
        if row["tool_id"] == preserved_tool_id
    )
    preserved_readiness = next(
        row for row in runtime_readiness_payload["tool_readiness"]
        if row["tool_id"] == preserved_tool_id
    )
    custom_binding = {
        **preserved_binding,
        "binding_target": "preserved-operator-target",
        "resolution_source": "manual-override",
    }
    custom_readiness = {
        **preserved_readiness,
        "notes": ["Preserve this operator note across reorgs."],
    }
    runtime_binding_payload["tool_bindings"] = [
        custom_binding if row["tool_id"] == preserved_tool_id else row
        for row in runtime_binding_payload["tool_bindings"]
    ]
    runtime_readiness_payload["tool_readiness"] = [
        custom_readiness if row["tool_id"] == preserved_tool_id else row
        for row in runtime_readiness_payload["tool_readiness"]
    ]
    write_json(instance_root / "runtime" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "runtime" / "tool-readiness.json", runtime_readiness_payload)
    write_json(instance_root / "org-versions" / "v1" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "org-versions" / "v1" / "tool-readiness.json", runtime_readiness_payload)

    generated_tool_definition = json.loads(
        (instance_root / "generated" / "tools" / f"{preserved_tool_id}.json").read_text(encoding="utf-8")
    )
    generated_tool_definition["binding"] = custom_binding
    generated_tool_definition["readiness"] = custom_readiness
    write_json(instance_root / "generated" / "tools" / f"{preserved_tool_id}.json", generated_tool_definition)
    write_json(instance_root / "org-versions" / "v1" / "generated" / "tools" / f"{preserved_tool_id}.json", generated_tool_definition)

    replacement_tool_catalog = []
    for row in blueprint_payload["tool_catalog"]["tools"]:
        updated_row = dict(row)
        if row["id"] == old_tool_id:
            updated_row["id"] = replacement_tool_id
        replacement_tool_catalog.append(updated_row)

    proposal = propose_reorg(
        current_org,
        actor="tool-state-analyst",
        change_type="tooling_replace_partial",
        rationale="Replace one tool while preserving runtime state for untouched tools.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.02},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org_shape["data"]["org_graph"],
            "role_charters": current_org_shape["data"]["role_charters"],
            "decision_rights": current_org_shape["data"]["decision_rights"],
            "blueprint_overrides": {
                "tool_catalog": {"tools": replacement_tool_catalog},
            },
        },
        evidence_scope_type="company",
    )

    review_reorg_with_evidence(
        current_org,
        proposal=proposal,
        reviewer="tool-state-reviewer",
        rationale="Approve untouched tooling runtime preservation coverage.",
        approve=True,
    )
    applied = apply_reorg(current_org, proposal_id=proposal["proposal_id"], actor="tool-state-operator")
    assert applied["status"] == "applied"

    persisted_tool_catalog = json.loads((instance_root / "org-versions" / "v2" / "tool-catalog.json").read_text(encoding="utf-8"))
    persisted_tool_bindings = json.loads((instance_root / "org-versions" / "v2" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_tool_readiness = json.loads((instance_root / "org-versions" / "v2" / "tool-readiness.json").read_text(encoding="utf-8"))

    preserved_catalog_row = next(row for row in persisted_tool_catalog["tools"] if row["id"] == preserved_tool_id)
    preserved_binding_row = next(row for row in persisted_tool_bindings["tool_bindings"] if row["tool_id"] == preserved_tool_id)
    preserved_readiness_row = next(row for row in persisted_tool_readiness["tool_readiness"] if row["tool_id"] == preserved_tool_id)

    assert replacement_tool_id in {row["id"] for row in persisted_tool_catalog["tools"]}
    assert preserved_binding_row == custom_binding
    assert preserved_readiness_row == custom_readiness
    assert preserved_catalog_row["provenance"]["binding_target"] == custom_binding["binding_target"]
    assert preserved_catalog_row["provenance"]["binding_state"] == custom_binding["binding_state"]
    assert preserved_catalog_row["readiness"] == custom_readiness["status"]
    assert preserved_catalog_row["validation_status"] == custom_readiness["validation_status"]

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_binding_row = next(
        row for row in reloaded_company["tooling"]["tool_bindings"]
        if row["tool_id"] == preserved_tool_id
    )
    reloaded_readiness_row = next(
        row for row in reloaded_company["tooling"]["tool_readiness"]
        if row["tool_id"] == preserved_tool_id
    )
    reloaded_definition = next(
        row for row in reloaded_company["tooling"]["tool_definitions"]
        if row["tool_id"] == preserved_tool_id
    )

    assert reloaded_binding_row == custom_binding
    assert reloaded_readiness_row == custom_readiness
    assert reloaded_definition["binding"] == custom_binding
    assert reloaded_definition["readiness"] == custom_readiness


def test_reorg_tool_runtime_defaults_explicitly_reset_custom_state(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Tool Runtime Reset Forge",
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before explicit tooling reset reorg",
        skill_id=instance_skills["skills"][0]["id"],
    )
    blueprint_payload = json.loads((instance_root / "org-versions" / "v1" / "blueprint.json").read_text(encoding="utf-8"))
    current_org = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    current_org_shape = json.loads(current_org.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]

    target_tool_id = instance_company["tooling"]["tool_catalog"]["tools"][0]["id"]
    default_binding = next(row for row in blueprint_payload["tool_bindings"] if row["tool_id"] == target_tool_id)
    default_readiness = next(row for row in blueprint_payload["tool_readiness"] if row["tool_id"] == target_tool_id)

    runtime_binding_payload = json.loads((instance_root / "runtime" / "tool-bindings.json").read_text(encoding="utf-8"))
    runtime_readiness_payload = json.loads((instance_root / "runtime" / "tool-readiness.json").read_text(encoding="utf-8"))
    custom_binding = {
        **next(row for row in runtime_binding_payload["tool_bindings"] if row["tool_id"] == target_tool_id),
        "binding_target": "custom-reset-target",
        "resolution_source": "manual-override",
    }
    custom_readiness = {
        **next(row for row in runtime_readiness_payload["tool_readiness"] if row["tool_id"] == target_tool_id),
        "notes": ["Custom runtime note that should be cleared by explicit defaults."],
    }
    runtime_binding_payload["tool_bindings"] = [
        custom_binding if row["tool_id"] == target_tool_id else row
        for row in runtime_binding_payload["tool_bindings"]
    ]
    runtime_readiness_payload["tool_readiness"] = [
        custom_readiness if row["tool_id"] == target_tool_id else row
        for row in runtime_readiness_payload["tool_readiness"]
    ]
    write_json(instance_root / "runtime" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "runtime" / "tool-readiness.json", runtime_readiness_payload)
    write_json(instance_root / "org-versions" / "v1" / "tool-bindings.json", runtime_binding_payload)
    write_json(instance_root / "org-versions" / "v1" / "tool-readiness.json", runtime_readiness_payload)

    generated_tool_definition = json.loads(
        (instance_root / "generated" / "tools" / f"{target_tool_id}.json").read_text(encoding="utf-8")
    )
    generated_tool_definition["binding"] = custom_binding
    generated_tool_definition["readiness"] = custom_readiness
    write_json(instance_root / "generated" / "tools" / f"{target_tool_id}.json", generated_tool_definition)
    write_json(instance_root / "org-versions" / "v1" / "generated" / "tools" / f"{target_tool_id}.json", generated_tool_definition)

    proposal = propose_reorg(
        current_org,
        actor="tool-reset-analyst",
        change_type="tooling_reset_defaults",
        rationale="Explicitly reset a custom tool runtime state back to the blueprint defaults.",
        expected_kpi_impact={"quality_pass_rate_delta": 0.01},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": current_org_shape["data"]["org_graph"],
            "role_charters": current_org_shape["data"]["role_charters"],
            "decision_rights": current_org_shape["data"]["decision_rights"],
            "blueprint_overrides": {
                "tool_bindings": blueprint_payload["tool_bindings"],
                "tool_readiness": blueprint_payload["tool_readiness"],
            },
        },
        evidence_scope_type="company",
    )

    review_reorg_with_evidence(
        current_org,
        proposal=proposal,
        reviewer="tool-reset-reviewer",
        rationale="Approve explicit default tooling reset coverage.",
        approve=True,
    )
    applied = apply_reorg(current_org, proposal_id=proposal["proposal_id"], actor="tool-reset-operator")
    assert applied["status"] == "applied"

    persisted_tool_bindings = json.loads((instance_root / "org-versions" / "v2" / "tool-bindings.json").read_text(encoding="utf-8"))
    persisted_tool_readiness = json.loads((instance_root / "org-versions" / "v2" / "tool-readiness.json").read_text(encoding="utf-8"))
    persisted_binding_row = next(row for row in persisted_tool_bindings["tool_bindings"] if row["tool_id"] == target_tool_id)
    persisted_readiness_row = next(row for row in persisted_tool_readiness["tool_readiness"] if row["tool_id"] == target_tool_id)

    for key, value in default_binding.items():
        assert persisted_binding_row[key] == value
    for key, value in default_readiness.items():
        assert persisted_readiness_row[key] == value
    assert persisted_binding_row["binding_target"] != custom_binding["binding_target"]
    assert persisted_readiness_row["notes"] != custom_readiness["notes"]

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_binding_row = next(
        row for row in reloaded_company["tooling"]["tool_bindings"]
        if row["tool_id"] == target_tool_id
    )
    reloaded_readiness_row = next(
        row for row in reloaded_company["tooling"]["tool_readiness"]
        if row["tool_id"] == target_tool_id
    )
    reloaded_definition = next(
        row for row in reloaded_company["tooling"]["tool_definitions"]
        if row["tool_id"] == target_tool_id
    )

    for key, value in default_binding.items():
        assert reloaded_binding_row[key] == value
        assert reloaded_definition["binding"][key] == value
    for key, value in default_readiness.items():
        assert reloaded_readiness_row[key] == value
        assert reloaded_definition["readiness"][key] == value


def test_tooling_remediation_cli_refreshes_candidates_with_policy_snapshots(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, _instance_company, _instance_skills, skill_cfg = _seed_tooling_remediation_instance(
        root,
        tmp_path,
        company_name="Tooling Remediation CLI Forge",
    )

    rc = cli_mod.main(
        [
            "tooling-remediation",
            "--company-root",
            str(instance_root),
            "--actor",
            "tooling-remediation-operator",
            "--scope-type",
            "skill",
            "--skill-id",
            skill_cfg["id"],
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert payload["scope_type"] == "skill"
    assert payload["scope_id"] == skill_cfg["id"]
    assert payload["tooling"]["skill"]["id"] == skill_cfg["id"]
    assert payload["remediation_candidates"]
    assert any(
        str(row.get("data", {}).get("candidate_type", "")).strip() == "rebind"
        for row in payload["remediation_candidates"]
    )
    assert all(
        any(
            snapshot["skill_id"] == skill_cfg["id"] and snapshot["tool_policy"] == skill_cfg["tool_policy"]
            for snapshot in row["data"]["skill_policy_snapshots"]
        )
        for row in payload["remediation_candidates"]
    )


def test_tooling_remediation_cli_requires_company_locator(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())

    rc = cli_mod.main(
        [
            "tooling-remediation",
            "--actor",
            "tooling-remediation-operator",
        ]
    )
    output = capsys.readouterr().out

    assert rc == 2
    assert "tooling-remediation requires --company-id or --company-root" in output


def test_tooling_remediation_api_returns_policy_snapshots(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, _instance_skills, skill_cfg = _seed_tooling_remediation_instance(
        root,
        tmp_path,
        company_name="Tooling Remediation API Forge",
    )

    status, payload = api_json(
        root,
        "POST",
        "/tooling/remediation",
        {
            "company_root": instance_root.as_posix(),
            "actor": "tooling-remediation-api-operator",
            "scope_type": "skill",
            "skill_id": skill_cfg["id"],
        },
    )

    assert status == 200
    assert payload["scope_type"] == "skill"
    assert payload["scope_id"] == skill_cfg["id"]
    assert payload["tooling"]["skill"]["id"] == skill_cfg["id"]
    assert payload["remediation_candidates"]
    assert all(
        any(
            snapshot["skill_id"] == skill_cfg["id"] and snapshot["tool_policy"] == skill_cfg["tool_policy"]
            for snapshot in row["data"]["skill_policy_snapshots"]
        )
        for row in payload["remediation_candidates"]
    )


def test_tooling_remediation_api_requires_company_locator() -> None:
    status, payload = api_json(
        repo_root(),
        "POST",
        "/tooling/remediation",
        {
            "actor": "tooling-remediation-api-operator",
        },
    )

    assert status == 400
    assert payload["error"] == "/tooling/remediation requires company_id or company_root"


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


def test_materialize_legacy_department_instance_supports_custom_family_fallback_tooling(tmp_path) -> None:
    root = repo_root()
    company = json.loads(json.dumps(load_company_config(root)))
    skills = json.loads(json.dumps(load_skills_catalog(root)))
    game_department = next(row for row in company["departments"] if row["id"] == "game")
    game_skill = next(row for row in skills["skills"] if row["department"] == "game")
    company["departments"].append(
        {
            **game_department,
            "id": "custom-lab",
            "name": "Custom Lab",
        }
    )
    skills["skills"].append(
        {
            **game_skill,
            "id": "custom-lab-build",
            "department": "custom-lab",
            "phase": "build",
        }
    )

    company_root = materialize_legacy_department_instance(
        root=root,
        company_cfg=company,
        skills_cfg=skills,
        department_id="custom-lab",
        company_id="custom-family-seed",
        output_root=tmp_path / "companies",
    )

    blueprint = json.loads((company_root / "blueprint.json").read_text(encoding="utf-8"))
    validate_payload(root, "blueprint", blueprint)
    assert blueprint["selected_family"] == "custom_family"
    assert blueprint["tool_catalog"]["tools"]
    assert all(row["selected_family"] == "custom_family" for row in blueprint["tool_catalog"]["tools"])
    assert all(gate["allowed_tool_ids"] for gate in blueprint["tool_gates"])
    assert all(gate["preferred_tool_ids"] for gate in blueprint["tool_gates"])

    instance_company, instance_skills = load_materialized_company_runtime(company_root, repo_root=root)
    assert instance_company["tooling"]["tool_catalog"]["tools"]
    assert any(row["department"] == "custom-lab" for row in instance_skills["skills"])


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
    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("OPENTOWER_CLAUDE_MODEL", "claude-sonnet-4-20250514")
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
    from types import SimpleNamespace

    class _Execution:
        def __init__(self) -> None:
            self.transcript_file = tmp_path / "transcript.md"
            self.final_output_file = tmp_path / "final.md"
            self.group_chat_file = tmp_path / "group-chat.md"

    def fake_dispatch_and_maybe_execute(
        *,
        root: Path,
        department: str,
        skill_id: str,
        objective: str,
        runtime=None,
        execute: bool = False,
        progress_callback=None,
        **_: Any,
    ):
        if progress_callback is not None:
            progress_callback(
                {
                    "event": "workflow_started",
                    "phase": "design",
                    "stage_id": "design",
                    "provider": "anthropic",
                    "turn_count": 3,
                }
            )
            progress_callback(
                {
                    "event": "turn_started",
                    "phase": "design",
                    "stage_id": "design",
                    "turn_index": 1,
                    "turn_count": 3,
                    "agent_id": "game-systems-architect",
                }
            )
            progress_callback(
                {
                    "event": "turn_completed",
                    "phase": "design",
                    "stage_id": "design",
                    "turn_index": 1,
                    "turn_count": 3,
                    "agent_id": "game-systems-architect",
                }
            )
            progress_callback(
                {
                    "event": "turn_completed",
                    "phase": "design",
                    "stage_id": "design",
                    "turn_index": 3,
                    "turn_count": 3,
                    "agent_id": "game-qa-lead",
                }
            )
        return SimpleNamespace(
            dispatch_result=SimpleNamespace(
                run_id="run-progress",
                department=department,
                skill_id=skill_id,
                phase="design",
                selected_family="interactive_product_studio",
                loop_id="game:design",
                stage_id="design",
                cycle_id="game:design:run-progress",
                agents=["game-systems-architect", "game-producer", "game-qa-lead"],
                handoff_chain=["game-systems-architect", "game-producer", "game-qa-lead"],
                escalation_path=["ceo"],
                acceptance_checks=["loop_clarity"],
                log_file=tmp_path / "dispatch.log",
            ),
            execution_result=_Execution() if execute else None,
        )

    monkeypatch.setattr(
        cli_mod,
        "provider_status",
        lambda: SimpleNamespace(provider="anthropic", configured_model="claude-sonnet-4-20250514"),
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
        assert (root / "agent_runtime" / "skills" / skill["id"] / "SKILL.md").exists()
    for rel_path in (
        "agent_runtime/docs/agent-coordination-map.md",
        "agent_runtime/docs/agent-upgrade-path.md",
        "agent_runtime/docs/agentic-workflow-playbook.md",
        "agent_runtime/docs/skills-reference.md",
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
