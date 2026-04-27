from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .collaboration_kernel import PerformanceFilters, list_incidents, load_or_init_kernel, materialize_performance_ledger
from .migration_adapter import load_materialized_company_runtime, load_materialized_company_runtime_snapshot
from .path_compat import ensure_safe_path_component, path_from_user_input
from .platform_bootstrap import build_reference_seed_packages
from .runtime_layout import instance_runtime_layout


DEFAULT_REFERENCE_LIBRARY_ROOT = Path("production") / "reference-library"
REFERENCE_INDEX_DIR = "indexes"
REFERENCE_SNAPSHOT_DIR = "snapshots"
REFERENCE_LEVEL_PRIORITY = {
    "promoted_reference": 2,
    "provisional_reference": 1,
}
PROMOTION_THRESHOLD = {
    "completed_cycles": 3,
    "distinct_classes": 2,
    "evidence_completion_rate": 0.9,
}
FAMILY_DEFAULT_BOUNDARIES = {
    "interactive_product_studio": [
        "Use for interactive product, game, or studio companies with rapid shipping and telemetry loops.",
        "Do not reuse as-is for regulated analysis, delivery-heavy services, or operations command centers.",
    ],
    "regulated_analysis_risk": [
        "Use for regulated analysis, finance, or risk-focused companies that require review and compliance controls.",
        "Do not reuse as-is for entertainment studios, project delivery firms, or operational dispatch organizations.",
    ],
    "narrative_content_studio": [
        "Use for narrative, content, or scripted-media studios with editorial and release workflows.",
        "Do not reuse as-is for finance, logistics, or enterprise delivery companies.",
    ],
    "project_delivery_firm": [
        "Use for client-delivery, proposal-driven, or project execution firms.",
        "Do not reuse as-is for regulated risk analysis, always-on operators, or content studios.",
    ],
    "operations_heavy_operator": [
        "Use for operations-heavy, incident-driven, or runbook-centric operators.",
        "Do not reuse as-is for interactive product studios, narrative media teams, or compliance-first analysis firms.",
    ],
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _stable_unique(values: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value in seen:
            continue
        ordered.append(value)
        seen.add(value)
    return ordered


def normalize_reference_level(level: str) -> str:
    normalized = str(level).strip().lower()
    aliases = {
        "promoted": "promoted_reference",
        "promoted_reference": "promoted_reference",
        "provisional": "provisional_reference",
        "provisional_reference": "provisional_reference",
    }
    resolved = aliases.get(normalized)
    if resolved is None:
        raise ValueError(f"Unsupported reference level: {level}")
    return resolved


def reference_library_root(root: Path, library_root: str | Path | None = None) -> Path:
    if library_root is None:
        return (root / DEFAULT_REFERENCE_LIBRARY_ROOT).resolve()
    return path_from_user_input(library_root, root=root).resolve()


def _index_path(library_root: Path, name: str) -> Path:
    return library_root / REFERENCE_INDEX_DIR / f"{name}.json"


def _snapshot_path(library_root: Path, *, level: str, reference_id: str, version: int) -> Path:
    safe_reference_id = ensure_safe_path_component(reference_id, label="reference_id")
    return library_root / REFERENCE_SNAPSHOT_DIR / level / safe_reference_id / f"v{version:04d}.json"


def _should_supersede_existing_reference(*, existing_level: str, new_level: str) -> bool:
    return new_level == "promoted_reference" or existing_level == new_level


def _default_boundaries(source_family: str) -> list[str]:
    return list(
        FAMILY_DEFAULT_BOUNDARIES.get(
            source_family,
            [
                f"Use for companies that match the {source_family or 'custom_family'} operating model.",
                "Reuse requires an explicit adaptation rationale when the target brief differs materially from the source company.",
            ],
        )
    )


def _coerce_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _reference_sort_key(entry: dict[str, Any]) -> tuple[int, int, float, str, int]:
    status = str(entry.get("reference_status", "active")).strip()
    status_priority = 1 if status == "active" else 0
    return (
        status_priority,
        REFERENCE_LEVEL_PRIORITY.get(str(entry.get("reference_level", "")).strip(), 0),
        _coerce_float(entry.get("match_score"), 0.0),
        str(entry.get("reference_id", "")).strip(),
        _coerce_int(entry.get("version"), 0),
    )


def _sorted_reference_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(entries, key=_reference_sort_key, reverse=True)


def _default_reusable_traits(
    *,
    source_family: str,
    source_department_name: str,
    skill_count: int,
) -> list[str]:
    return [
        f"Family operating model: {source_family}",
        f"Primary department scaffold: {source_department_name}",
        f"Self-contained skill catalog with {skill_count} skills",
    ]


def _fallback_evidence_summary(
    *,
    source_kind: str,
    reference_level: str,
    source_family: str,
) -> dict[str, Any]:
    return {
        "reference_level": reference_level,
        "source_kind": source_kind,
        "source_family": source_family,
        "completed_cycle_count": 0,
        "observed_cycle_count": 0,
        "distinct_objective_or_scenario_classes": [],
        "evidence_completion_rate": 0.0,
        "quality_pass_rate": 0.0,
        "open_blocking_incident_ids": [],
        "summary": "Reference imported without structured runtime promotion evidence.",
    }


def _fallback_promotion_decision(
    *,
    source_kind: str,
    reference_level: str,
) -> dict[str, Any]:
    return {
        "target_level": reference_level,
        "status": "legacy_import" if source_kind == "external_file" else "draft",
        "evaluated_at_utc": _utc_now_iso(),
        "thresholds": {},
        "signoff": None,
    }


def _default_match_score(reference_level: str) -> float:
    return 9.0 if reference_level == "promoted_reference" else 1.0


def _entry_department_snapshot(
    *,
    source_department_id: str,
    source_department_name: str,
    owner: str | None,
    agents: list[str],
) -> dict[str, Any]:
    return {
        "id": source_department_id,
        "name": source_department_name,
        "owner": owner,
        "agents": agents,
    }


def normalize_reference_entry(
    row: dict[str, Any],
    *,
    source_kind: str,
    strict: bool = False,
    library_root: Path | None = None,
) -> dict[str, Any]:
    if not isinstance(row, dict):
        raise ValueError("Reference entry must be a mapping")
    reference_id = str(row.get("reference_id", "")).strip()
    if not reference_id:
        raise ValueError("Reference entry is missing reference_id")
    reference_level = normalize_reference_level(str(row.get("reference_level", "provisional_reference")))
    source_family = str(row.get("source_family", row.get("proposed_family", ""))).strip()
    proposed_family = str(row.get("proposed_family", source_family)).strip() or source_family
    if not proposed_family:
        raise ValueError(f"Reference '{reference_id}' is missing proposed_family/source_family")
    source_family = source_family or proposed_family
    version = max(_coerce_int(row.get("version"), 1), 1)
    reference_status = str(row.get("reference_status", "active")).strip() or "active"
    source_department_id = str(row.get("source_department_id", "")).strip()
    department_snapshot = row.get("department_snapshot")
    if isinstance(department_snapshot, dict) and not source_department_id:
        source_department_id = str(department_snapshot.get("id", "")).strip()
    if not source_department_id:
        raise ValueError(f"Reference '{reference_id}' is missing source_department_id")
    source_department_name = str(
        row.get(
            "source_department_name",
            department_snapshot.get("name") if isinstance(department_snapshot, dict) else source_department_id,
        )
    ).strip() or source_department_id
    owner = str(
        row.get(
            "owner",
            department_snapshot.get("owner") if isinstance(department_snapshot, dict) else "",
        )
    ).strip() or None
    agents = _stable_unique(
        _string_list(row.get("agents"))
        + (
            _string_list(department_snapshot.get("agents"))
            if isinstance(department_snapshot, dict)
            else []
        )
    )
    if not isinstance(department_snapshot, dict):
        department_snapshot = _entry_department_snapshot(
            source_department_id=source_department_id,
            source_department_name=source_department_name,
            owner=owner,
            agents=agents,
        )
    skill_catalog = row.get("skill_catalog", row.get("skills"))
    if isinstance(skill_catalog, list):
        skill_catalog = {"skills": skill_catalog}
    if not isinstance(skill_catalog, dict):
        skill_catalog = {"skills": []}
    skill_rows = skill_catalog.get("skills", [])
    if not isinstance(skill_rows, list):
        skill_catalog = {"skills": []}
        skill_rows = []
    source_company_id = str(row.get("source_company_id", row.get("company_id", ""))).strip()
    source_company_id = source_company_id or f"{source_department_id}-reference-source"
    evidence_summary = row.get("evidence_summary", {})
    if not isinstance(evidence_summary, dict):
        evidence_summary = {}
    if not evidence_summary:
        evidence_summary = _fallback_evidence_summary(
            source_kind=source_kind,
            reference_level=reference_level,
            source_family=source_family,
        )
    kpi_outcomes = row.get("kpi_outcomes", {})
    if not isinstance(kpi_outcomes, dict):
        kpi_outcomes = {}
    reusable_traits = _stable_unique(
        _string_list(row.get("reusable_traits"))
        or _string_list(row.get("adaptation_rationale"))
        or _default_reusable_traits(
            source_family=source_family,
            source_department_name=source_department_name,
            skill_count=len(skill_rows),
        )
    )
    applicability_boundaries = _stable_unique(
        _string_list(row.get("applicability_boundaries")) or _default_boundaries(source_family)
    )
    promotion_decision = row.get("promotion_decision", {})
    if not isinstance(promotion_decision, dict):
        promotion_decision = {}
    if not promotion_decision:
        promotion_decision = _fallback_promotion_decision(
            source_kind=source_kind,
            reference_level=reference_level,
        )
    provenance = row.get("provenance", {})
    if not isinstance(provenance, dict):
        provenance = {}
    match_score = _coerce_float(
        row.get(
            "match_score",
            kpi_outcomes.get("confidence", _default_match_score(reference_level)),
        ),
        _default_match_score(reference_level),
    )
    snapshot_id = str(row.get("snapshot_id", f"{reference_id}-v{version:04d}")).strip() or f"{reference_id}-v{version:04d}"
    snapshot_path = str(row.get("snapshot_path", "")).strip()
    normalized = {
        "reference_id": reference_id,
        "snapshot_id": snapshot_id,
        "version": version,
        "reference_level": reference_level,
        "reference_status": reference_status,
        "source_kind": source_kind,
        "source_family": source_family,
        "source_company_id": source_company_id,
        "source_department_id": source_department_id,
        "source_department_name": source_department_name,
        "proposed_family": proposed_family,
        "match_score": round(match_score, 4),
        "evidence_summary": evidence_summary,
        "kpi_outcomes": kpi_outcomes,
        "reusable_traits": reusable_traits,
        "adaptation_rationale": list(reusable_traits),
        "applicability_boundaries": applicability_boundaries,
        "promotion_decision": promotion_decision,
        "provenance": provenance,
        "department_snapshot": department_snapshot,
        "skill_catalog": skill_catalog,
        "owner": owner,
        "agents": agents,
        "snapshot_path": snapshot_path,
    }
    if library_root is not None:
        normalized["library_root"] = library_root.as_posix()
    if strict and reference_level == "promoted_reference":
        thresholds = promotion_decision.get("thresholds", {})
        signoff = promotion_decision.get("signoff")
        if not isinstance(thresholds, dict) or not thresholds:
            raise ValueError(f"Promoted reference '{reference_id}' is missing threshold evidence")
        unmet_thresholds = [
            name
            for name, value in thresholds.items()
            if not isinstance(value, dict) or not bool(value.get("met"))
        ]
        if unmet_thresholds:
            raise ValueError(
                f"Promoted reference '{reference_id}' does not satisfy thresholds: {', '.join(sorted(unmet_thresholds))}"
            )
        if not isinstance(signoff, dict) or not str(signoff.get("rationale", "")).strip():
            raise ValueError(f"Promoted reference '{reference_id}' is missing signoff rationale")
    return normalized


def _load_reference_file(path: Path) -> list[dict[str, Any]]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rows = payload.get("references", payload) if isinstance(payload, dict) else payload
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        raise ValueError("reference library file must contain a 'references' list or a list payload")
    entries: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        entry = normalize_reference_entry(
            {
                **row,
                "provenance": {
                    **(row.get("provenance", {}) if isinstance(row.get("provenance"), dict) else {}),
                    "source": "external_reference_file",
                    "source_file": path.as_posix(),
                },
            },
            source_kind="external_file",
            strict=False,
        )
        entries.append(entry)
    return entries


def load_reference_file_entries(reference_file: str | Path | None, *, root: Path | None = None) -> list[dict[str, Any]]:
    if not reference_file:
        return []
    path = path_from_user_input(reference_file, root=root)
    return _sorted_reference_entries(_load_reference_file(path.resolve()))


def build_bootstrap_reference_entries(
    *,
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for package in build_reference_seed_packages(root=root, company_cfg=company_cfg, skills_cfg=skills_cfg):
        department_id = str(package.get("source_department_id", "")).strip()
        skill_catalog = package.get("skill_catalog", {"skills": []})
        if not isinstance(skill_catalog, dict):
            skill_catalog = {"skills": []}
        skill_rows = skill_catalog.get("skills", [])
        if not isinstance(skill_rows, list):
            skill_catalog = {"skills": []}
            skill_rows = []
        owner = str(package.get("owner", "")).strip() or None
        agents = _string_list(package.get("agents"))
        department_snapshot = package.get("department_snapshot")
        if not isinstance(department_snapshot, dict):
            department_snapshot = _entry_department_snapshot(
                source_department_id=department_id,
                source_department_name=str(package.get("source_department_name", department_id)),
                owner=owner,
                agents=agents,
            )
        evidence_status = package.get("evidence_status", {})
        if not isinstance(evidence_status, dict):
            evidence_status = {}
        entry = normalize_reference_entry(
            {
                "reference_id": package["reference_id"],
                "reference_level": package["reference_level"],
                "source_family": package["proposed_family"],
                "source_company_id": f"{department_id}-bootstrap-seed",
                "source_department_id": department_id,
                "source_department_name": package.get("source_department_name", department_id),
                "proposed_family": package["proposed_family"],
                "match_score": 1.0,
                "evidence_summary": {
                    "reference_level": package["reference_level"],
                    "source_kind": "bootstrap_seed",
                    "source_family": package["proposed_family"],
                    "completed_cycle_count": _coerce_int(evidence_status.get("completed_cycles"), 0),
                    "observed_cycle_count": _coerce_int(evidence_status.get("completed_cycles"), 0),
                    "distinct_objective_or_scenario_classes": [],
                    "evidence_completion_rate": _coerce_float(evidence_status.get("evidence_completion_rate"), 0.0),
                    "quality_pass_rate": 0.0,
                    "open_blocking_incident_ids": [],
                    "summary": str(evidence_status.get("note", "Bootstrap seed extracted from repo-global demo config.")).strip(),
                },
                "kpi_outcomes": {
                    "confidence": 0.0,
                    "throughput": 0.0,
                    "quality_pass_rate": 0.0,
                    "handoff_quality": 0.0,
                    "source_run_ids": [],
                },
                "reusable_traits": [
                    f"Repo bootstrap seed for {department_id}",
                    f"Family operating model: {package['proposed_family']}",
                    f"Seed package exposes {len(skill_rows)} skills from the current demo repo",
                ],
                "applicability_boundaries": package.get("applicability_boundaries", []),
                "promotion_decision": {
                    "target_level": "provisional_reference",
                    "status": "provisional_seed",
                    "evaluated_at_utc": str(package.get("source_snapshot", {}).get("generated_at_utc", "2026-01-01T00:00:00+00:00")),
                    "thresholds": {},
                    "signoff": None,
                },
                "provenance": {
                    "source": "bootstrap_seed",
                    "source_snapshot": package.get("source_snapshot", {}),
                    "repo_root": root.as_posix(),
                },
                "department_snapshot": department_snapshot,
                "skill_catalog": skill_catalog,
                "owner": owner,
                "agents": agents,
            },
            source_kind="bootstrap_seed",
            strict=False,
        )
        entries.append(entry)
    return _sorted_reference_entries(entries)


def load_authoritative_reference_entries(
    *,
    root: Path,
    library_root: str | Path | None = None,
    include_superseded: bool = False,
) -> list[dict[str, Any]]:
    resolved_root = reference_library_root(root, library_root)
    index_file = _index_path(resolved_root, "all")
    if not index_file.exists():
        return []
    payload = _read_json(index_file)
    rows = payload.get("references", [])
    if not isinstance(rows, list):
        return []
    entries: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        entry = normalize_reference_entry(
            row,
            source_kind="authoritative_library",
            strict=True,
            library_root=resolved_root,
        )
        if not include_superseded and str(entry.get("reference_status", "active")).strip() != "active":
            continue
        entries.append(entry)
    return _sorted_reference_entries(entries)


def combined_reference_entries(
    *,
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    library_root: str | Path | None = None,
    reference_file: str | Path | None = None,
    include_superseded: bool = False,
) -> list[dict[str, Any]]:
    entries = build_bootstrap_reference_entries(root=root, company_cfg=company_cfg, skills_cfg=skills_cfg)
    entries.extend(
        load_authoritative_reference_entries(
            root=root,
            library_root=library_root,
            include_superseded=include_superseded,
        )
    )
    entries.extend(load_reference_file_entries(reference_file, root=root))
    return _sorted_reference_entries(entries)


def _incident_is_blocking(incident: dict[str, Any]) -> bool:
    category = str(incident.get("category", "")).strip()
    severity = str(incident.get("severity", "")).strip()
    status = str(incident.get("status", "")).strip()
    return severity == "P1" and category in {"governance", "safety"} and status != "resolved"


def _incident_matches_run_scope(incident: dict[str, Any], scoped_run_ids: list[str]) -> bool:
    if not scoped_run_ids:
        return True
    run_id = str(incident.get("run_id", "")).strip()
    return bool(run_id) and run_id in scoped_run_ids


def _classify_reference_run(entry: dict[str, Any]) -> str:
    return (
        str(entry.get("objective_class", "")).strip()
        or str(entry.get("scenario_class", "")).strip()
        or str(entry.get("workflow_type", "")).strip()
        or str(entry.get("skill_id", "")).strip()
        or str(entry.get("stage_id", "")).strip()
        or "unclassified"
    )


def _score_confidence(entries: list[dict[str, Any]], *, evidence_completion_rate: float, quality_pass_rate: float) -> float:
    if not entries:
        return 0.0
    handoff_quality = sum(_coerce_float(entry.get("handoff_quality"), 0.0) for entry in entries) / len(entries)
    run_factor = min(len(entries) / 3.0, 1.0)
    return round(
        max(min((evidence_completion_rate * 0.35) + (quality_pass_rate * 0.35) + (handoff_quality * 0.2) + (run_factor * 0.1), 1.0), 0.0),
        4,
    )


def build_reference_package_from_company(
    *,
    root: Path,
    company_root: Path,
    reference_id: str | None = None,
    level: str,
    signoff_by: str | None = None,
    signoff_rationale: str | None = None,
    reusable_traits: list[str] | None = None,
    applicability_boundaries: list[str] | None = None,
    run_ids: list[str] | None = None,
) -> dict[str, Any]:
    reference_level = normalize_reference_level(level)
    active_blueprint_path = company_root / "blueprint.json"
    instance_company, instance_skills = load_materialized_company_runtime(company_root, repo_root=root)
    blueprint = _read_json(active_blueprint_path)
    instance_payload = _read_json(company_root / "instance.json")
    active_org_version = _read_json(company_root / "active-org-version.json") if (company_root / "active-org-version.json").exists() else {}
    active_org_version_id = str(active_org_version.get("org_version_id", "")).strip() or "v1"
    company_id = str(instance_payload.get("company_id", blueprint.get("company_id", company_root.name))).strip() or company_root.name
    ctx = load_or_init_kernel(instance_runtime_layout(company_root), instance_company)
    selected_run_ids = _stable_unique(_string_list(run_ids))
    performance_payload = materialize_performance_ledger(
        ctx,
        filters=PerformanceFilters(org_version_id=None if selected_run_ids else active_org_version_id),
    )
    ledger_entries = performance_payload.get("entries", [])
    if not isinstance(ledger_entries, list):
        ledger_entries = []
    if selected_run_ids:
        ledger_entries = [
            entry for entry in ledger_entries
            if isinstance(entry, dict) and str(entry.get("run_id", "")).strip() in selected_run_ids
        ]
    else:
        ledger_entries = [entry for entry in ledger_entries if isinstance(entry, dict)]
        selected_run_ids = _stable_unique([str(entry.get("run_id", "")).strip() for entry in ledger_entries if str(entry.get("run_id", "")).strip()])
    if not ledger_entries:
        raise ValueError("Reference promotion requires at least one recorded run in the materialized company")
    selected_org_versions = _stable_unique(
        [
            str(entry.get("org_version_id", "")).strip() or active_org_version_id
            for entry in ledger_entries
            if isinstance(entry, dict)
        ]
    )
    if len(selected_org_versions) > 1:
        raise ValueError("Reference promotion requires run_ids from a single org version")
    reference_org_version_id = selected_org_versions[0] if selected_org_versions else active_org_version_id
    blueprint_path = company_root / "org-versions" / reference_org_version_id / "blueprint.json"
    if not blueprint_path.exists():
        blueprint_path = active_blueprint_path
    blueprint = _read_json(blueprint_path)
    instance_company, instance_skills = load_materialized_company_runtime_snapshot(
        company_root,
        org_version_id=reference_org_version_id,
        repo_root=root,
    )
    selected_family = str(
        blueprint.get("selected_family", blueprint.get("proposed_family", instance_company.get("company", {}).get("family", "custom_family")))
    ).strip() or "custom_family"
    source_department_id = str(blueprint.get("source_department_id", "")).strip()
    department = next(
        (
            row for row in instance_company.get("departments", [])
            if isinstance(row, dict) and str(row.get("id", "")).strip() == source_department_id
        ),
        None,
    )
    if department is None:
        raise ValueError(f"Materialized company is missing source department '{source_department_id}'")
    skill_rows = [
        row for row in instance_skills.get("skills", [])
        if isinstance(row, dict) and str(row.get("department", "")).strip() == source_department_id
    ]

    qualifying_entries = list(ledger_entries) if selected_run_ids else []
    completed_entries = [
        entry for entry in ledger_entries
        if str(entry.get("completion_state", "")).strip() == "completed"
    ]
    if not qualifying_entries:
        qualifying_entries = list(completed_entries)
    if not qualifying_entries:
        raise ValueError("Reference promotion requires at least one qualifying run after evidence scoping")

    qualifying_completed_entries = [
        entry for entry in qualifying_entries
        if str(entry.get("completion_state", "")).strip() == "completed"
    ]
    qualifying_run_ids = _stable_unique(
        [str(entry.get("run_id", "")).strip() for entry in qualifying_entries if str(entry.get("run_id", "")).strip()]
    )
    completed_cycle_ids = _stable_unique(
        [
            str(entry.get("cycle_id", "")).strip() or str(entry.get("run_id", "")).strip()
            for entry in qualifying_completed_entries
            if str(entry.get("cycle_id", "")).strip() or str(entry.get("run_id", "")).strip()
        ]
    )
    objective_classes = _stable_unique([_classify_reference_run(entry) for entry in qualifying_completed_entries])
    evidence_completion_rate = round(
        sum(1.0 for entry in qualifying_entries if bool(entry.get("evidence_complete"))) / len(qualifying_entries),
        4,
    )
    quality_pass_rate = round(
        sum(1.0 for entry in qualifying_entries if bool(entry.get("quality_pass"))) / len(qualifying_entries),
        4,
    )
    handoff_quality = round(
        sum(_coerce_float(entry.get("handoff_quality"), 0.0) for entry in qualifying_entries) / len(qualifying_entries),
        4,
    )
    blocking_incidents = []
    for incident_record in list_incidents(ctx):
        incident = incident_record.get("data", {})
        if not isinstance(incident, dict):
            continue
        if not _incident_matches_run_scope(incident, qualifying_run_ids):
            continue
        if _incident_is_blocking(incident):
            blocking_incidents.append(incident)
    signoff = {
        "reviewer": str(signoff_by or "").strip(),
        "rationale": str(signoff_rationale or "").strip(),
    }
    thresholds = {
        "completed_cycles": {
            "required": PROMOTION_THRESHOLD["completed_cycles"],
            "actual": len(completed_cycle_ids),
            "met": len(completed_cycle_ids) >= PROMOTION_THRESHOLD["completed_cycles"],
        },
        "distinct_objective_or_scenario_classes": {
            "required": PROMOTION_THRESHOLD["distinct_classes"],
            "actual": len(objective_classes),
            "classes": objective_classes,
            "met": len(objective_classes) >= PROMOTION_THRESHOLD["distinct_classes"],
        },
        "evidence_completion_rate": {
            "required": PROMOTION_THRESHOLD["evidence_completion_rate"],
            "actual": evidence_completion_rate,
            "met": evidence_completion_rate >= PROMOTION_THRESHOLD["evidence_completion_rate"],
        },
        "unresolved_p1_governance_or_safety_incident": {
            "required": 0,
            "actual": len(blocking_incidents),
            "incident_ids": [str(incident.get("incident_id", "")).strip() for incident in blocking_incidents if str(incident.get("incident_id", "")).strip()],
            "met": len(blocking_incidents) == 0,
        },
        "human_signoff": {
            "required": True,
            "actual": bool(signoff["reviewer"] and signoff["rationale"]),
            "met": bool(signoff["reviewer"] and signoff["rationale"]),
        },
    }
    if reference_level == "promoted_reference":
        failed = [
            name for name, value in thresholds.items()
            if isinstance(value, dict) and not bool(value.get("met"))
        ]
        if failed:
            raise ValueError(f"Reference promotion threshold not met for '{company_id}': {', '.join(failed)}")

    evidence_summary = {
        "reference_level": reference_level,
        "source_kind": "company_instance",
        "source_family": selected_family,
        "completed_cycle_count": len(completed_cycle_ids),
        "observed_cycle_count": len(qualifying_entries),
        "selected_run_ids": qualifying_run_ids,
        "distinct_objective_or_scenario_classes": objective_classes,
        "evidence_completion_rate": evidence_completion_rate,
        "quality_pass_rate": quality_pass_rate,
        "handoff_quality": handoff_quality,
        "open_blocking_incident_ids": thresholds["unresolved_p1_governance_or_safety_incident"]["incident_ids"],
        "summary": (
            f"Observed {len(qualifying_entries)} qualifying runs for {company_id}; "
            f"{len(completed_cycle_ids)} completed cycles across {len(objective_classes)} objective/scenario classes."
        ),
    }
    confidence = _score_confidence(
        qualifying_entries,
        evidence_completion_rate=evidence_completion_rate,
        quality_pass_rate=quality_pass_rate,
    )
    kpi_outcomes = {
        "confidence": confidence,
        "throughput": float(len(completed_cycle_ids)),
        "evidence_completion_rate": evidence_completion_rate,
        "quality_pass_rate": quality_pass_rate,
        "handoff_quality": handoff_quality,
        "matched_run_count": len(qualifying_entries),
        "source_run_ids": qualifying_run_ids,
    }
    normalized_traits = _stable_unique(
        _string_list(reusable_traits)
        + _default_reusable_traits(
            source_family=selected_family,
            source_department_name=str(department.get("name", source_department_id)).strip() or source_department_id,
            skill_count=len(skill_rows),
        )
    )
    normalized_boundaries = _stable_unique(_string_list(applicability_boundaries) or _default_boundaries(selected_family))
    normalized_reference_id = str(reference_id or f"{company_id}-reference").strip() or f"{company_id}-reference"
    promotion_decision = {
        "target_level": reference_level,
        "status": "approved" if reference_level == "promoted_reference" else "recorded",
        "evaluated_at_utc": _utc_now_iso(),
        "thresholds": thresholds,
        "signoff": signoff if signoff["reviewer"] or signoff["rationale"] else None,
    }
    return normalize_reference_entry(
        {
            "reference_id": normalized_reference_id,
            "reference_level": reference_level,
            "source_family": selected_family,
            "source_company_id": company_id,
            "source_department_id": source_department_id,
            "source_department_name": str(department.get("name", source_department_id)).strip() or source_department_id,
            "proposed_family": selected_family,
            "match_score": round((9.0 if reference_level == "promoted_reference" else 5.0) + confidence, 4),
            "evidence_summary": evidence_summary,
            "kpi_outcomes": kpi_outcomes,
            "reusable_traits": normalized_traits,
            "applicability_boundaries": normalized_boundaries,
            "promotion_decision": promotion_decision,
            "provenance": {
                "source": "company_instance",
                "repo_root": root.as_posix(),
                "company_root": company_root.as_posix(),
                "blueprint_path": blueprint_path.as_posix(),
                "instance_path": (company_root / "instance.json").as_posix(),
                "active_org_version_path": (company_root / "active-org-version.json").as_posix(),
                "performance_ledger_path": (company_root / "collaboration-kernel" / "views" / "performance-ledger.json").as_posix(),
                "org_version_id": reference_org_version_id,
                "source_run_ids": qualifying_run_ids,
                "blocking_incident_ids": thresholds["unresolved_p1_governance_or_safety_incident"]["incident_ids"],
            },
            "department_snapshot": _entry_department_snapshot(
                source_department_id=source_department_id,
                source_department_name=str(department.get("name", source_department_id)).strip() or source_department_id,
                owner=str(department.get("owner", "")).strip() or None,
                agents=_string_list(department.get("agents")),
            ),
            "skill_catalog": {"skills": skill_rows},
            "owner": department.get("owner"),
            "agents": department.get("agents", []),
        },
        source_kind="company_instance",
        strict=reference_level == "promoted_reference",
    )


def store_reference_snapshot(
    *,
    root: Path,
    reference_payload: dict[str, Any],
    library_root: str | Path | None = None,
) -> dict[str, Any]:
    resolved_root = reference_library_root(root, library_root)
    existing = load_authoritative_reference_entries(
        root=root,
        library_root=resolved_root,
        include_superseded=True,
    )
    reference_id = str(reference_payload.get("reference_id", "")).strip()
    if not reference_id:
        raise ValueError("Reference payload is missing reference_id")
    reference_id = ensure_safe_path_component(reference_id, label="reference_id")
    version = 1 + max(
        [
            _coerce_int(row.get("version"), 0)
            for row in existing
            if str(row.get("reference_id", "")).strip() == reference_id
        ] or [0]
    )
    reference_level = normalize_reference_level(str(reference_payload.get("reference_level", "provisional_reference")))
    normalized = normalize_reference_entry(
        {
            **reference_payload,
            "reference_id": reference_id,
            "reference_level": reference_level,
            "version": version,
            "reference_status": "active",
            "snapshot_id": f"{reference_id}-v{version:04d}",
        },
        source_kind="authoritative_library",
        strict=reference_level == "promoted_reference",
        library_root=resolved_root,
    )
    snapshot_path = _snapshot_path(
        resolved_root,
        level=str(normalized["reference_level"]),
        reference_id=reference_id,
        version=version,
    )
    normalized["snapshot_path"] = snapshot_path.as_posix()
    prior_entries: list[dict[str, Any]] = []
    for entry in existing:
        existing_level = str(entry.get("reference_level", "provisional_reference")).strip()
        if (
            str(entry.get("reference_id", "")).strip() == reference_id
            and str(entry.get("reference_status", "active")).strip() == "active"
            and _should_supersede_existing_reference(existing_level=existing_level, new_level=reference_level)
        ):
            updated_entry = dict(entry)
            updated_entry["reference_status"] = "superseded"
            prior_snapshot_path = str(updated_entry.get("snapshot_path", "")).strip()
            if prior_snapshot_path:
                prior_snapshot = Path(prior_snapshot_path)
                if prior_snapshot.exists():
                    prior_snapshot_payload = _read_json(prior_snapshot)
                    if isinstance(prior_snapshot_payload, dict):
                        _write_json(
                            prior_snapshot,
                            {
                                **prior_snapshot_payload,
                                "reference_status": "superseded",
                            },
                        )
            prior_entries.append(updated_entry)
        else:
            prior_entries.append(entry)
    all_entries = _sorted_reference_entries(prior_entries + [normalized])
    snapshot_payload = {
        **normalized,
        "stored_at_utc": _utc_now_iso(),
    }
    _write_json(snapshot_path, snapshot_payload)
    index_payload = {
        "generated_at_utc": _utc_now_iso(),
        "library_root": resolved_root.as_posix(),
        "references": all_entries,
    }
    _write_json(_index_path(resolved_root, "all"), index_payload)
    _write_json(
        _index_path(resolved_root, "promoted"),
        {
            **index_payload,
            "references": [entry for entry in all_entries if str(entry.get("reference_level", "")).strip() == "promoted_reference"],
        },
    )
    _write_json(
        _index_path(resolved_root, "provisional"),
        {
            **index_payload,
            "references": [entry for entry in all_entries if str(entry.get("reference_level", "")).strip() == "provisional_reference"],
        },
    )
    return snapshot_payload


def find_reference_entry(
    *,
    root: Path,
    reference_id: str,
    version: int | None = None,
    library_root: str | Path | None = None,
    reference_file: str | Path | None = None,
    include_bootstrap: bool = True,
    include_reference_file: bool = True,
    company_cfg: dict[str, Any] | None = None,
    skills_cfg: dict[str, Any] | None = None,
    include_superseded: bool = True,
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    if include_bootstrap:
        if company_cfg is None or skills_cfg is None:
            raise ValueError("Bootstrap inspection requires company_cfg and skills_cfg")
        entries.extend(
            build_bootstrap_reference_entries(root=root, company_cfg=company_cfg, skills_cfg=skills_cfg)
        )
    entries.extend(
        load_authoritative_reference_entries(
            root=root,
            library_root=library_root,
            include_superseded=include_superseded,
        )
    )
    if include_reference_file:
        entries.extend(load_reference_file_entries(reference_file, root=root))
    matched = [
        entry for entry in entries
        if str(entry.get("reference_id", "")).strip() == str(reference_id).strip()
        and (version is None or _coerce_int(entry.get("version"), 0) == version)
    ]
    if not matched:
        raise ValueError(f"Reference not found: {reference_id}")
    ordered = _sorted_reference_entries(matched)
    selected = ordered[0]
    snapshot_path = str(selected.get("snapshot_path", "")).strip()
    if snapshot_path and Path(snapshot_path).exists():
        return _read_json(Path(snapshot_path))
    return selected
