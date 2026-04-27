from tests.cli_runtime_helpers import *  # noqa: F401,F403

def test_promote_reference_cli_writes_versioned_snapshots_and_indexes(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Signal Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Promotion cycle one",
        skill_id=skill_id_a,
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Promotion cycle two",
        skill_id=skill_id_b,
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Promotion cycle three",
        skill_id=skill_id_a,
    )
    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "signal-forge-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-operator",
            "--signoff-rationale",
            "Three completed cycles across multiple workflow classes.",
            "--reusable-trait",
            "Telemetry-heavy product studio template",
            "--boundary",
            "Use for interactive product studios with rapid shipping loops.",
        ]
    )
    first_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    stored_reference = first_payload["reference"]
    assert stored_reference["reference_level"] == "promoted_reference"
    assert stored_reference["version"] == 1
    assert stored_reference["promotion_decision"]["thresholds"]["completed_cycles"]["actual"] == 3
    assert stored_reference["promotion_decision"]["thresholds"]["distinct_objective_or_scenario_classes"]["actual"] >= 2
    assert Path(stored_reference["snapshot_path"]).exists()

    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Promotion cycle four",
        skill_id=skill_id_b,
    )
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "signal-forge-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-operator",
            "--signoff-rationale",
            "Supersede the earlier exemplar with a newer promotion snapshot.",
        ]
    )
    second_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    second_reference = second_payload["reference"]
    assert second_reference["version"] == 2
    all_index = json.loads((library_root / "indexes" / "all.json").read_text(encoding="utf-8"))
    indexed_versions = [
        row for row in all_index["references"]
        if row["reference_id"] == "signal-forge-reference"
    ]
    assert {row["version"] for row in indexed_versions} == {1, 2}
    version_one = next(row for row in indexed_versions if row["version"] == 1)
    version_two = next(row for row in indexed_versions if row["version"] == 2)
    assert version_one["reference_status"] == "superseded"
    assert version_two["reference_status"] == "active"
    assert Path(version_one["snapshot_path"]).exists()
    assert Path(version_two["snapshot_path"]).exists()

    rc = cli_mod.main(
        [
            "show-reference",
            "--reference-id",
            "signal-forge-reference",
            "--library-root",
            str(library_root),
            "--include-superseded",
            "--version",
            "1",
        ]
    )
    superseded_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert superseded_payload["version"] == 1
    assert superseded_payload["reference_status"] == "superseded"


def test_store_reference_snapshot_rejects_promoted_reference_with_unmet_thresholds(tmp_path) -> None:
    root = repo_root()
    bad_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="invalid-promoted-reference",
        source_department_id="external-invalid-promoted",
        proposed_family="interactive_product_studio",
        applicability_boundaries=["Threshold enforcement test"],
    )
    bad_reference["promotion_decision"] = {
        "target_level": "promoted_reference",
        "status": "approved",
        "evaluated_at_utc": "2026-01-01T00:00:00+00:00",
        "thresholds": {
            "completed_cycles": {"required": 3, "actual": 1, "met": False},
            "distinct_objective_or_scenario_classes": {"required": 2, "actual": 1, "met": False},
        },
        "signoff": {"reviewer": "human-reviewer", "rationale": "This should still be rejected."},
    }

    with pytest.raises(ValueError, match="does not satisfy thresholds"):
        store_reference_snapshot(
            root=root,
            reference_payload=bad_reference,
            library_root=tmp_path / "reference-library",
        )


def test_store_reference_snapshot_rejects_promoted_alias_with_unmet_thresholds(tmp_path) -> None:
    root = repo_root()
    bad_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="invalid-promoted-alias-reference",
        source_department_id="external-invalid-promoted-alias",
        proposed_family="interactive_product_studio",
        applicability_boundaries=["Threshold enforcement alias test"],
    )
    bad_reference["reference_level"] = "promoted"
    bad_reference["promotion_decision"] = {
        "target_level": "promoted_reference",
        "status": "approved",
        "evaluated_at_utc": "2026-01-01T00:00:00+00:00",
        "thresholds": {
            "completed_cycles": {"required": 3, "actual": 1, "met": False},
            "distinct_objective_or_scenario_classes": {"required": 2, "actual": 1, "met": False},
        },
        "signoff": {"reviewer": "human-reviewer", "rationale": "Alias should still be rejected."},
    }

    with pytest.raises(ValueError, match="does not satisfy thresholds"):
        store_reference_snapshot(
            root=root,
            reference_payload=bad_reference,
            library_root=tmp_path / "reference-library",
        )


def test_store_reference_snapshot_keeps_active_promoted_reference_when_recording_provisional_version(tmp_path) -> None:
    root = repo_root()
    promoted_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="signal-forge-reference",
        source_department_id="external-signal-forge",
        proposed_family="interactive_product_studio",
        applicability_boundaries=["Promoted exemplar should remain active until a replacement promotion lands."],
    )
    promoted_reference["promotion_decision"] = {
        "target_level": "promoted_reference",
        "status": "approved",
        "evaluated_at_utc": "2026-01-01T00:00:00+00:00",
        "thresholds": {
            "completed_cycles": {"required": 3, "actual": 3, "met": True},
            "distinct_classes": {"required": 2, "actual": 2, "met": True},
            "evidence_completion_rate": {"required": 0.9, "actual": 0.95, "met": True},
        },
        "signoff": {"reviewer": "human-reviewer", "rationale": "Promote the active exemplar."},
    }
    store_reference_snapshot(
        root=root,
        reference_payload=promoted_reference,
        library_root=tmp_path / "reference-library",
    )

    provisional_reference = {
        **promoted_reference,
        "reference_level": "provisional_reference",
        "match_score": 6.5,
        "promotion_decision": {
            "target_level": "provisional_reference",
            "status": "recorded",
            "evaluated_at_utc": "2026-01-02T00:00:00+00:00",
        },
    }
    stored_provisional = store_reference_snapshot(
        root=root,
        reference_payload=provisional_reference,
        library_root=tmp_path / "reference-library",
    )

    all_index = json.loads((tmp_path / "reference-library" / "indexes" / "all.json").read_text(encoding="utf-8"))
    indexed_versions = [
        row for row in all_index["references"]
        if row["reference_id"] == "signal-forge-reference"
    ]
    promoted_version = next(row for row in indexed_versions if row["reference_level"] == "promoted_reference")
    provisional_version = next(row for row in indexed_versions if row["reference_level"] == "provisional_reference")

    assert promoted_version["version"] == 1
    assert promoted_version["reference_status"] == "active"
    assert provisional_version["version"] == stored_provisional["version"] == 2
    assert provisional_version["reference_status"] == "active"


def test_store_reference_snapshot_rejects_unsafe_reference_id(tmp_path) -> None:
    root = repo_root()
    bad_reference = build_external_reference_package(
        root=root,
        base_department_id="game",
        reference_id="../escape-reference",
        source_department_id="external-escape-reference",
        proposed_family="interactive_product_studio",
        applicability_boundaries=["Unsafe reference id should be rejected before snapshot writes."],
    )

    with pytest.raises(ValueError, match="reference_id must be a single relative path component"):
        store_reference_snapshot(
            root=root,
            reference_payload=bad_reference,
            library_root=tmp_path / "reference-library",
        )

    assert not (tmp_path / "escape-reference").exists()


def test_references_and_show_reference_cli_surface_authoritative_entries(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Northbound Pixels",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    for objective, skill_id in [
        ("Northbound promotion one", skill_id_a),
        ("Northbound promotion two", skill_id_b),
        ("Northbound promotion three", skill_id_a),
    ]:
        complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "northbound-pixels-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Meets the promotion bar for a reusable product-studio exemplar.",
        ]
    )
    assert rc == 0
    capsys.readouterr()

    rc = cli_mod.main(["references", "--library-root", str(library_root)])
    references_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert any(row["reference_id"] == "northbound-pixels-reference" for row in references_payload["references"])
    assert any(row["reference_id"] == "game-provisional-seed" for row in references_payload["references"])

    rc = cli_mod.main(
        [
            "show-reference",
            "--reference-id",
            "northbound-pixels-reference",
            "--library-root",
            str(library_root),
            "--authoritative-only",
        ]
    )
    shown_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert shown_payload["reference_id"] == "northbound-pixels-reference"
    assert shown_payload["reference_level"] == "promoted_reference"
    assert shown_payload["promotion_decision"]["signoff"]["reviewer"] == "human-reviewer"


def test_reference_cli_resolves_reference_file_relative_to_repo_root(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    reference_dir = root / "_tmp_reference_relative"
    reference_file = reference_dir / "external-reference.json"
    reference_dir.mkdir(parents=True, exist_ok=True)
    write_json(
        reference_file,
        {
            "references": [
                build_external_reference_package(
                    root=root,
                    base_department_id="game",
                    reference_id="external-relative-reference",
                    source_department_id="external-game-studio",
                    proposed_family="interactive_product_studio",
                    applicability_boundaries=["Relative path resolution test"],
                )
            ]
        },
    )

    try:
        monkeypatch.chdir(tmp_path)
        rc = cli_mod.main(["references", "--reference-file", reference_file.relative_to(root).as_posix()])
        payload = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert any(row["reference_id"] == "external-relative-reference" for row in payload["references"])
    finally:
        if reference_file.exists():
            reference_file.unlink()
        if reference_dir.exists():
            reference_dir.rmdir()


def test_show_reference_authoritative_only_ignores_reference_file(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    reference_file = write_json(
        tmp_path / "external-reference.json",
        {
            "references": [
                build_external_reference_package(
                    root=repo_root(),
                    base_department_id="game",
                    reference_id="external-only-reference",
                    source_department_id="external-game-studio",
                    proposed_family="interactive_product_studio",
                    applicability_boundaries=["authoritative-only should ignore reference files"],
                )
            ]
        },
    )

    rc = cli_mod.main(
        [
            "show-reference",
            "--reference-id",
            "external-only-reference",
            "--reference-file",
            str(reference_file),
            "--authoritative-only",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 2
    assert "Reference not found: external-only-reference" in captured.out


def test_discover_architecture_prefers_authoritative_reference_library_root(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Kernel Atlas",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    for objective, skill_id in [
        ("Atlas cycle one", skill_id_a),
        ("Atlas cycle two", skill_id_b),
        ("Atlas cycle three", skill_id_a),
    ]:
        complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "kernel-atlas-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Authoritative promoted exemplar for product companies.",
        ]
    )
    assert rc == 0
    capsys.readouterr()

    brief_path = write_json(
        tmp_path / "authoritative-brief.json",
        {
            "company_name": "Kernel Atlas Labs",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
            "constraints": {"reference_library_root": str(library_root)},
        },
    )
    rc = cli_mod.main(["discover-architecture", "--brief-file", str(brief_path)])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["matched_references"][0]["reference_id"] == "kernel-atlas-reference"
    assert payload["matched_references"][0]["source_kind"] == "authoritative_library"
    assert payload["matched_references"][0]["reference_level"] == "promoted_reference"
    assert any("Kernel Atlas Labs" in line for line in payload["matched_references"][0]["adaptation_rationale"])
    assert payload["matched_references"][1]["reference_level"] == "provisional_reference"


def test_reference_reuse_persists_target_specific_adaptation_rationale(tmp_path, capsys) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Adapt Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    for objective, skill_id in [
        ("Adapt cycle one", skill_id_a),
        ("Adapt cycle two", skill_id_b),
        ("Adapt cycle three", skill_id_a),
    ]:
        complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "adapt-forge-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Reusable exemplar for adaptation-rationale coverage.",
        ]
    )
    assert rc == 0
    capsys.readouterr()

    company = load_company_config(root)
    skills = load_skills_catalog(root)
    brief = {
        "company_name": "Adapt Forge Labs",
        "business_type": "product",
        "delivery_model": "platform",
        "regulation_level": "medium",
        "primary_artifacts": ["spec", "telemetry", "prototype"],
        "constraints": {"reference_library_root": str(library_root)},
    }
    discovery = discover_company_architecture(
        root=root,
        brief=brief,
        company_cfg=company,
        skills_cfg=skills,
    )
    matched = discovery["matched_references"][0]
    assert matched["reference_id"] == "adapt-forge-reference"
    assert matched["adaptation_rationale"] != matched["reusable_traits"]
    assert any("Adapt Forge Labs" in line for line in matched["adaptation_rationale"])
    assert any("spec, telemetry, prototype" in line for line in matched["adaptation_rationale"])

    blueprint = build_company_blueprint(
        root=root,
        brief=brief,
        company_cfg=company,
        skills_cfg=skills,
    )
    assert blueprint["primary_reference"]["reference_id"] == "adapt-forge-reference"
    assert blueprint["primary_reference"]["adaptation_rationale"] == matched["adaptation_rationale"]

    from opentower_cli.company_builder import instantiate_company_from_blueprint

    materialized_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=tmp_path / "materialized",
        company_id="adapt-forge-labs",
    )
    reference_match = json.loads((materialized_root / "compatibility" / "reference-match.json").read_text(encoding="utf-8"))
    assert reference_match["primary_reference"]["adaptation_rationale"] == blueprint["primary_reference"]["adaptation_rationale"]
    assert reference_match["matched_references"][0]["adaptation_rationale"] == matched["adaptation_rationale"]


def test_instantiate_company_rewrites_internal_ids_when_company_id_is_overridden(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "OrigCo",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )

    from opentower_cli.company_builder import instantiate_company_from_blueprint

    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=tmp_path / "materialized",
        company_id="custom-id",
    )
    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    department = instance_company["departments"][0]
    skill_cfg = instance_skills["skills"][0]

    assert json.loads((instance_root / "instance.json").read_text(encoding="utf-8"))["company_id"] == "custom-id"
    assert json.loads((instance_root / "blueprint.json").read_text(encoding="utf-8"))["blueprint_id"] == "blueprint-custom-id-v1"
    assert department["id"].startswith("custom-id-")
    assert skill_cfg["id"].startswith("custom-id-")
    assert skill_cfg["department"] == department["id"]
    assert skill_cfg["loop_id"].startswith("custom-id-")

    dispatch_result = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=department["id"],
        skill_id=skill_cfg["id"],
        objective="Dispatch overridden instance ids",
        root=root,
        runtime_layout=instance_runtime_layout(instance_root),
    )
    assert dispatch_result.department == department["id"]
    assert dispatch_result.skill_id == skill_cfg["id"]


def test_instantiate_company_rejects_generated_blueprint_missing_runtime_definitions(tmp_path) -> None:
    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Broken Runtime Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    blueprint.pop("generated_definitions", None)

    from opentower_cli.company_builder import instantiate_company_from_blueprint

    with pytest.raises(ValueError, match="Invalid blueprint runtime"):
        instantiate_company_from_blueprint(
            root=root,
            blueprint=blueprint,
            output_root=tmp_path / "materialized",
            company_id="broken-runtime",
        )


def test_instantiate_company_validates_runtime_within_output_root(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_builder as company_builder_mod
    from opentower_cli.company_builder import instantiate_company_from_blueprint

    root = repo_root()
    company = load_company_config(root)
    skills = load_skills_catalog(root)
    blueprint = build_company_blueprint(
        root=root,
        brief={
            "company_name": "Output Root Validation Forge",
            "business_type": "product",
            "delivery_model": "platform",
            "regulation_level": "medium",
            "primary_artifacts": ["spec", "telemetry", "prototype"],
        },
        company_cfg=company,
        skills_cfg=skills,
    )
    output_root = tmp_path / "materialized"
    staged_dirs: list[Path] = []

    def fake_create_validation_staging_root(parent: Path, *, prefix: str) -> Path:
        assert parent.resolve() == output_root.resolve()
        candidate = parent / f"{prefix}fixture-{len(staged_dirs)}"
        candidate.mkdir(parents=True, exist_ok=False)
        staged_dirs.append(candidate)
        return candidate

    monkeypatch.setattr(
        company_builder_mod,
        "_create_validation_staging_root",
        fake_create_validation_staging_root,
    )
    instance_root = instantiate_company_from_blueprint(
        root=root,
        blueprint=blueprint,
        output_root=output_root,
        company_id="output-root-validation",
    )

    assert instance_root.exists()
    assert instance_root.parent == output_root
    assert staged_dirs
    assert all(not path.exists() for path in staged_dirs)
    assert not list(output_root.glob(".opentower-blueprint-validate-*"))


def test_promote_reference_ignores_incomplete_runs_outside_selected_evidence_window(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Windowed Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    selected_run_ids: list[str] = []
    for objective, skill_id in [
        ("Windowed cycle one", skill_id_a),
        ("Windowed cycle two", skill_id_b),
        ("Windowed cycle three", skill_id_a),
    ]:
        _skill_cfg, run_id, _evidence_ids = complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
        selected_run_ids.append(run_id)

    incomplete_skill = next(row for row in instance_skills["skills"] if row["id"] == skill_id_b)
    dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=incomplete_skill["department"],
        skill_id=incomplete_skill["id"],
        objective="Unselected incomplete run should not distort promotion evidence.",
        root=root,
        runtime_layout=instance_runtime_layout(instance_root),
    )

    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "windowed-forge-reference",
            "--library-root",
            str(library_root),
            "--run-id",
            selected_run_ids[0],
            "--run-id",
            selected_run_ids[1],
            "--run-id",
            selected_run_ids[2],
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Only the selected completed runs should define the promotion evidence window.",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["reference"]["promotion_decision"]["thresholds"]["evidence_completion_rate"]["actual"] == 1.0
    assert payload["reference"]["evidence_summary"]["observed_cycle_count"] == 3


def test_promote_reference_rejects_incomplete_selected_evidence_window(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Incomplete Window Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    selected_run_ids: list[str] = []
    for objective, skill_id in [
        ("Incomplete window cycle one", skill_id_a),
        ("Incomplete window cycle two", skill_id_b),
        ("Incomplete window cycle three", skill_id_a),
    ]:
        _skill_cfg, run_id, _evidence_ids = complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
        selected_run_ids.append(run_id)

    incomplete_skill = next(row for row in instance_skills["skills"] if row["id"] == skill_id_b)
    incomplete_dispatch = dispatch(
        company_cfg=instance_company,
        skills_cfg=instance_skills,
        department=incomplete_skill["department"],
        skill_id=incomplete_skill["id"],
        objective="Selected incomplete run must fail promotion evidence threshold.",
        root=root,
        runtime_layout=instance_runtime_layout(instance_root),
    )
    selected_run_ids.append(incomplete_dispatch.run_id)

    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "incomplete-window-reference",
            "--library-root",
            str(library_root),
            "--run-id",
            selected_run_ids[0],
            "--run-id",
            selected_run_ids[1],
            "--run-id",
            selected_run_ids[2],
            "--run-id",
            selected_run_ids[3],
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "The selected evidence window includes an incomplete run and should fail.",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 2
    assert "evidence_completion_rate" in captured.out


def test_promote_reference_ignores_unselected_p1_incident_when_run_scope_is_explicit(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Risky Pixels",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    safe_run_ids: list[str] = []
    for objective, skill_id in [
        ("Risky cycle one", skill_id_a),
        ("Risky cycle two", skill_id_b),
        ("Risky cycle three", skill_id_a),
    ]:
        _skill_cfg, run_id, _evidence_ids = complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
        safe_run_ids.append(run_id)

    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), instance_company)
    incident_artifact_path = tmp_path / "unsupported-claim.md"
    incident_artifact_path.write_text("unsupported claim\n", encoding="utf-8")
    artifact = register_artifact(
        ctx,
        artifact_type="document",
        storage_path=incident_artifact_path,
        lineage={"run_id": "manual-claim-run", "kind": "claim-evidence"},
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
                    "claim_id": "unsupported-promotion-claim",
                    "claim": "A blocked safety claim should stop promotion.",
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

    library_root = tmp_path / "reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "risky-pixels-reference",
            "--library-root",
            str(library_root),
            "--run-id",
            safe_run_ids[0],
            "--run-id",
            safe_run_ids[1],
            "--run-id",
            safe_run_ids[2],
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Should still be rejected because an unselected run has a P1 safety incident.",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert payload["reference"]["promotion_decision"]["thresholds"]["unresolved_p1_governance_or_safety_incident"]["actual"] == 0
    assert payload["reference"]["provenance"]["blocking_incident_ids"] == []


def test_promote_reference_defaults_to_active_org_version_after_reorg(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Scoped Promotion Forge",
    )
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Scoped cycle one",
        skill_id=skill_id_a,
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Scoped cycle two",
        skill_id=skill_id_b,
    )
    complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Scoped cycle three",
        skill_id=skill_id_a,
    )

    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    proposal = propose_reorg(
        ctx,
        actor="scoped-promotion-analyst",
        change_type="boundary_change",
        rationale="Create a post-launch operations pod before another promotion snapshot.",
        expected_kpi_impact={"throughput_delta": 0.1},
        rollback_plan={"steps": ["restore previous org snapshot"]},
        changes={
            "org_graph": {
                **current_org["data"]["org_graph"],
                "departments": [
                    *current_org["data"]["org_graph"]["departments"],
                    {
                        "department_id": "post-launch-ops",
                        "name": "Post Launch Ops",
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
        reviewer="scoped-promotion-reviewer",
        rationale="Approved for org-version scoped promotion coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="scoped-promotion-operator")

    library_root = tmp_path / "scoped-promotion-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "scoped-promotion-reference",
            "--library-root",
            str(library_root),
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Only active-org runs should count by default.",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 2
    assert "Reference promotion requires at least one recorded run in the materialized company" in captured.out


def test_promote_reference_with_run_ids_uses_snapshot_org_version(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Historical Reference Forge",
    )
    original_skill = instance_skills["skills"][0]
    original_summary = original_skill["summary"]
    skill_id_a, skill_id_b = promotion_skill_ids(instance_skills)
    selected_run_ids: list[str] = []
    for objective, skill_id in (
        ("Historical cycle one", skill_id_a),
        ("Historical cycle two", skill_id_b),
        ("Historical cycle three", skill_id_a),
    ):
        _skill_cfg, run_id, _evidence_ids = complete_reviewed_run_in_instance(
            root=root,
            tmp_path=tmp_path,
            instance_root=instance_root,
            instance_company=instance_company,
            instance_skills=instance_skills,
            objective=objective,
            skill_id=skill_id,
        )
        selected_run_ids.append(run_id)

    layout = instance_runtime_layout(instance_root)
    ctx = load_or_init_kernel(layout, instance_company)
    current_org = json.loads(ctx.view_path("org_shape_record").read_text(encoding="utf-8"))["records"]["org-shape-current"]
    updated_skills = [
        {
            **row,
            "summary": "V2-only summary that should not leak into historical promotions",
        }
        if row["id"] == original_skill["id"]
        else row
        for row in instance_skills["skills"]
    ]
    proposal = propose_reorg(
        ctx,
        actor="historical-reference-analyst",
        change_type="workflow_rewire",
        rationale="Update the live skill catalog while preserving historical reference promotion fidelity.",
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
        reviewer="historical-reference-reviewer",
        rationale="Approved for historical reference snapshot coverage.",
        approve=True,
    )
    apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="historical-reference-operator")

    library_root = tmp_path / "historical-reference-library"
    rc = cli_mod.main(
        [
            "promote-reference",
            "--company-root",
            str(instance_root),
            "--level",
            "promoted",
            "--reference-id",
            "historical-reference",
            "--library-root",
            str(library_root),
            "--run-id",
            selected_run_ids[0],
            "--run-id",
            selected_run_ids[1],
            "--run-id",
            selected_run_ids[2],
            "--signoff-by",
            "human-reviewer",
            "--signoff-rationale",
            "Historical runs should snapshot their original org version.",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["reference"]["provenance"]["org_version_id"] == "v1"
    promoted_skill = next(
        row for row in payload["reference"]["skill_catalog"]["skills"]
        if row["id"] == original_skill["id"]
    )
    assert promoted_skill["summary"] == original_summary


def test_inspect_run_and_review_evidence_cli(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Evidence CLI Forge",
    )

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\ncli evidence turn {self.calls}",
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
        objective="Review evidence through the CLI surface",
        client=FakeClient(),
    )

    rc = cli_mod.main(["inspect-run", "--company-root", str(instance_root), "--run-id", dispatch_result.run_id])
    inspect_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert inspect_payload["run_id"] == dispatch_result.run_id
    assert inspect_payload["run_record"]["data"]["review_status"] in {"awaiting_evidence", "pending_review"}
    assert inspect_payload["checkpoints"]

    for review_kind in skill_cfg.get("stage_required_reviews", []):
        argv = [
            "review-evidence",
            "--company-root",
            str(instance_root),
            "--run-id",
            dispatch_result.run_id,
            "--review-kind",
            review_kind,
            "--reviewer",
            f"{review_kind}-reviewer",
            "--rationale",
            f"{review_kind} approved through CLI.",
            "--approve",
        ]
        for artifact_id in evidence_ids:
            argv.extend(["--artifact-id", artifact_id])
        rc = cli_mod.main(argv)
        review_payload = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert review_payload["approval"]["data"]["status"] == "approved"

    rc = cli_mod.main(["inspect-run", "--company-root", str(instance_root), "--run-id", dispatch_result.run_id])
    final_payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert final_payload["run_record"]["data"]["completion_state"] == "completed"
    assert final_payload["run_record"]["data"]["review_status"] == "approved"
    assert len(final_payload["approval_records"]) == len(skill_cfg.get("stage_required_reviews", []))


def test_api_server_exposes_json_control_plane(tmp_path) -> None:
    root = repo_root()
    status, health = api_json(root, "GET", "/health")
    assert status == 200
    assert health["status"] == "ok"

    brief = {
        "company_name": "API Forge",
        "business_type": "product",
        "delivery_model": "platform",
        "regulation_level": "medium",
        "primary_artifacts": ["spec", "telemetry", "prototype"],
    }
    status, discovery = api_json(root, "POST", "/discover-architecture", {"brief": brief})
    assert status == 200
    assert discovery["selected_family"] == "interactive_product_studio"

    status, blueprint = api_json(root, "POST", "/create-company", {"brief": brief})
    assert status == 200
    assert blueprint["selected_family"] == "interactive_product_studio"

    status, instance_payload = api_json(
        root,
        "POST",
        "/instantiate-company",
        {"blueprint": blueprint, "company_id": "api-forge", "output_dir": str(tmp_path / "api-company")},
    )
    assert status == 200
    instance_root = Path(instance_payload["instance_root"])
    instance_company, instance_skills = load_materialized_company_runtime(instance_root, repo_root=root)

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def create_message(self, *, system: str, user_text: str, model: str | None = None, max_tokens: int = 1400, temperature: float = 0.2):
            self.calls += 1
            return AnthropicMessageResponse(
                id=f"msg-{self.calls}",
                model=model or "claude-sonnet-4-20250514",
                text=f"Summary\n\napi evidence turn {self.calls}",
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
        objective="Exercise API control plane",
        client=FakeClient(),
    )

    status, run_payload = api_json(root, "GET", f"/runs/{dispatch_result.run_id}?company_root={instance_root.as_posix()}")
    assert status == 200
    assert run_payload["run_record"]["data"]["review_status"] in {"awaiting_evidence", "pending_review"}

    for review_kind in skill_cfg.get("stage_required_reviews", []):
        status, review_payload = api_json(
            root,
            "POST",
            "/review-evidence",
            {
                "company_root": instance_root.as_posix(),
                "run_id": dispatch_result.run_id,
                "review_kind": review_kind,
                "reviewer": f"api-{review_kind}-reviewer",
                "rationale": f"{review_kind} approved through API.",
                "artifact_ids": evidence_ids,
                "approve": True,
            },
        )
        assert status == 200
        assert review_payload["approval"]["data"]["status"] == "approved"

    status, memory_payload = api_json(root, "GET", f"/memory?company_root={instance_root.as_posix()}&layer=working")
    assert status == 200
    assert memory_payload["entries"]

    status, budget_payload = api_json(root, "GET", f"/budget?company_root={instance_root.as_posix()}")
    assert status == 200
    assert budget_payload["entries"]

    status, artifact_payload = api_json(root, "GET", f"/artifacts?company_root={instance_root.as_posix()}")
    assert status == 200
    assert artifact_payload["entries"]

    status, performance_payload = api_json(root, "GET", f"/performance?company_root={instance_root.as_posix()}")
    assert status == 200
    assert performance_payload["entries"]

    status, governance_proposal = api_json(
        root,
        "POST",
        "/governance/propose-write",
        {
            "company_root": instance_root.as_posix(),
            "subject_type": "policy_record",
            "subject_id": "policy-company-default",
            "actor": "api-governance-operator",
            "rationale": "Route policy changes through the API governance control plane.",
            "state": "active",
            "data": {
                "policy_constraints": {"memory_policy": "API-governed semantic rules."},
                "evidence_contract": {"required_artifacts": ["audit-log"]},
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
            "company_root": instance_root.as_posix(),
            "proposal_id": governance_proposal["proposal_id"],
            "reviewer": "api-governance-reviewer",
            "rationale": "Approve the API-governed policy update.",
            "artifact_ids": [],
            "approve": True,
        },
    )
    assert status == 200
    assert governance_review["status"] == "approved"
    assert governance_review["approval_record_id"]

    status, provisional_payload = api_json(
        root,
        "POST",
        "/promote-reference",
        {
            "company_root": instance_root.as_posix(),
            "level": "provisional",
            "reference_id": "api-forge-reference",
            "library_root": str(tmp_path / "api-library"),
        },
    )
    assert status == 200
    assert provisional_payload["reference"]["reference_level"] == "provisional_reference"

    api_library_root = (tmp_path / "api-library").as_posix()
    status, references_payload = api_json(root, "GET", f"/references?library_root={api_library_root}")
    assert status == 200
    assert any(row["reference_id"] == "api-forge-reference" for row in references_payload["references"])

    status, reference_payload = api_json(
        root,
        "GET",
        f"/references/api-forge-reference?library_root={api_library_root}&authoritative_only=true",
    )
    assert status == 200
    assert reference_payload["reference_id"] == "api-forge-reference"

    api_reference_file = write_json(
        tmp_path / "api-reference-file.json",
        {
            "references": [
                build_external_reference_package(
                    root=root,
                    base_department_id="game",
                    reference_id="api-file-only-reference",
                    source_department_id="api-external-game-studio",
                    proposed_family="interactive_product_studio",
                    applicability_boundaries=["authoritative-only should ignore external reference files"],
                )
            ]
        },
    )
    status, missing_reference_payload = api_json(
        root,
        "GET",
        f"/references/api-file-only-reference?library_root={api_library_root}&reference_file={api_reference_file.as_posix()}&authoritative_only=true",
    )
    assert status == 400
    assert missing_reference_payload["error"] == "Reference not found: api-file-only-reference"

    status, checkpoint_payload = api_json(
        root,
        "GET",
        f"/checkpoints?company_root={instance_root.as_posix()}&run_id={dispatch_result.run_id}",
    )
    assert status == 200
    assert checkpoint_payload["entries"]

    status, incident_payload = api_json(
        root,
        "GET",
        f"/incidents?company_root={instance_root.as_posix()}&run_id={dispatch_result.run_id}",
    )
    assert status == 200
    assert incident_payload["entries"] == []


def test_api_server_exposes_overview_company_workflows_and_agents_for_instance(tmp_path) -> None:
    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Overview API Forge",
    )
    skill_cfg, run_id, evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Populate overview snapshot with reviewed evidence",
    )

    status, company_payload = api_json(root, "GET", f"/company?company_root={instance_root.as_posix()}")
    assert status == 200
    assert company_payload["mode"] == "instance"
    assert company_payload["company_root"] == instance_root.as_posix()
    assert company_payload["company"]["name"] == instance_company["company"]["name"]
    assert any(row["department_id"] == skill_cfg["department"] for row in company_payload["departments"])

    status, workflows_payload = api_json(
        root,
        "GET",
        f"/workflows?company_root={instance_root.as_posix()}&department={skill_cfg['department']}",
    )
    assert status == 200
    assert workflows_payload["entries"]
    assert any(row["skill_id"] == skill_cfg["id"] for row in workflows_payload["entries"])
    assert all(row["department"] == skill_cfg["department"] for row in workflows_payload["entries"])

    status, agents_payload = api_json(
        root,
        "GET",
        f"/agents?company_root={instance_root.as_posix()}&department={skill_cfg['department']}",
    )
    assert status == 200
    assert agents_payload["entries"]
    assert agents_payload["generated_at_utc"] is not None
    assert any(row["agent_id"] in skill_cfg["default_agents"] for row in agents_payload["entries"])
    agent_rows = {row["agent_id"]: row for row in agents_payload["entries"]}
    observed_default_agents = [agent_rows[agent_id] for agent_id in skill_cfg["default_agents"] if agent_id in agent_rows]
    assert observed_default_agents
    for row in observed_default_agents:
        assert row["current_state"] in {"recent", "active"}
        assert row["last_seen_run_id"] == run_id
        assert row["last_seen_department_id"] == skill_cfg["department"]
        assert row["last_seen_skill_id"] == skill_cfg["id"]
        assert row["last_seen_phase"] == skill_cfg["phase"]
        assert row["last_seen_at_utc"] is not None
        assert row["recent_review_status"] == "approved"
        assert row["recent_completion_state"] == "completed"
    department_owner = next(
        row["owner"] for row in company_payload["departments"]
        if row["department_id"] == skill_cfg["department"]
    )
    assert agent_rows[department_owner]["is_department_owner"] is True

    status, overview_payload = api_json(root, "GET", f"/overview?company_root={instance_root.as_posix()}&limit=3")
    assert status == 200
    assert overview_payload["status"] == "ok"
    assert overview_payload["mode"] == "instance"
    assert overview_payload["company_root"] == instance_root.as_posix()
    assert overview_payload["counts"]["runs"] >= 1
    assert overview_payload["counts"]["artifacts"] >= len(evidence_ids)
    assert overview_payload["latest_runs"]
    assert overview_payload["latest_runs"][0]["run_id"] == run_id
    assert overview_payload["latest_runs"][0]["department"] == skill_cfg["department"]
    assert overview_payload["latest_runs"][0]["artifact_count"] >= len(evidence_ids)
    assert any(row["department_id"] == skill_cfg["department"] and row["latest_run_id"] == run_id for row in overview_payload["departments"])
    assert overview_payload["artifacts"]["count"] >= len(evidence_ids)
    assert overview_payload["performance"]["company"] is not None
    assert overview_payload["performance"]["top_agents"]
    assert any(
        row["scope_id"] in skill_cfg["default_agents"]
        and row["current_state"] in {"recent", "active"}
        and row["last_seen_run_id"] == run_id
        and row["recent_review_status"] == "approved"
        for row in overview_payload["performance"]["top_agents"]
    )


def test_cli_serve_api_command_forwards_to_api_server_main(monkeypatch) -> None:
    from opentower_cli import api_server as api_server_mod

    observed: dict[str, Any] = {}

    monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root())

    def fake_api_main(argv=None):
        observed["argv"] = list(argv or [])
        return 0

    monkeypatch.setattr(api_server_mod, "main", fake_api_main)

    rc = cli_mod.main(["serve-api", "--host", "0.0.0.0", "--port", "9001"])

    assert rc == 0
    assert observed["argv"] == [
        "--host",
        "0.0.0.0",
        "--port",
        "9001",
        "--repo-root",
        str(repo_root()),
    ]


def test_api_dispatch_execute_uses_dispatched_org_version_after_reorg(tmp_path, monkeypatch) -> None:
    from opentower_cli import api_server as api_server_mod
    from opentower_cli import runtime_service as runtime_service_mod

    root = repo_root()
    instance_root, instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="API Dispatch Reorg Forge",
    )
    skill_cfg, _reviewed_run_id, _evidence_ids = complete_reviewed_run_in_instance(
        root=root,
        tmp_path=tmp_path,
        instance_root=instance_root,
        instance_company=instance_company,
        instance_skills=instance_skills,
        objective="Seed scorecard evidence before API dispatch reorg",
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
        actor="api-dispatch-reorg-analyst",
        change_type="workflow_rewire",
        rationale="Rename the live skill after API dispatch and verify execute stays pinned to the dispatched snapshot.",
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
        reviewer="api-dispatch-reorg-reviewer",
        rationale="Approved for API dispatch org-version coverage.",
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
                text=f"Summary\n\napi dispatch turn {self.calls}",
                stop_reason="end_turn",
                usage={"input_tokens": 40, "output_tokens": 20},
                raw={},
            )

    observed: dict[str, Any] = {}
    real_execute_workflow = runtime_service_mod.execute_workflow

    def fake_dispatch(**kwargs: Any):
        result = dispatch(**kwargs)
        apply_reorg(ctx, proposal_id=proposal["proposal_id"], actor="api-dispatch-reorg-operator")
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
        observed["provider"] = __import__("os").environ.get("OPENTOWER_MODEL_PROVIDER", "")
        observed["model"] = __import__("os").environ.get("OPENTOWER_OPENAI_MODEL", "")
        observed["api_base_url"] = __import__("os").environ.get("OPENTOWER_OPENAI_BASE_URL", "")
        observed["preferred_api_key"] = __import__("os").environ.get("OPENTOWER_OPENAI_API_KEY", "")
        observed["api_key"] = __import__("os").environ.get("OPENAI_API_KEY", "")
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

    monkeypatch.setattr(runtime_service_mod, "dispatch", fake_dispatch)
    monkeypatch.setattr(runtime_service_mod, "execute_workflow", fake_execute_workflow)
    monkeypatch.setenv("OPENTOWER_OPENAI_API_KEY", "stale-key")

    payload = api_server_mod._prepare_dispatch_result(
        root=root,
        payload={
            "company_root": instance_root.as_posix(),
            "department": skill_cfg["department"],
            "skill_id": skill_cfg["id"],
            "objective": "Pin API dispatch execute to dispatched org version",
            "execute": True,
            "provider": "openai-compatible",
            "model": "qwen3.5:397b-cloud",
            "api_base_url": "https://example.com/v1",
            "api_key": "sk-test",
        },
    )
    assert observed["org_version_id"] == "v1"
    assert observed["provider"] == "openai-compatible"
    assert observed["model"] == "qwen3.5:397b-cloud"
    assert observed["api_base_url"] == "https://example.com/v1"
    assert observed["preferred_api_key"] == "sk-test"
    assert observed["api_key"] == "sk-test"

    reloaded_company, _reloaded_skills = load_materialized_company_runtime(instance_root, repo_root=root)
    reloaded_ctx = load_or_init_kernel(layout, reloaded_company)
    run_record = json.loads(reloaded_ctx.view_path("run_outcome").read_text(encoding="utf-8"))["records"][f"run-{payload['run_id']}"]
    assert run_record["org_version_id"] == "v1"
    assert run_record["data"]["skill_id"] == skill_cfg["id"]
