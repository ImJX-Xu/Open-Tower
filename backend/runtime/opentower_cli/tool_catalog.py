from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from .catalog_contract import (
    DEFAULT_TOOL_READINESS,
    DEFAULT_TOOL_SOURCE_TYPE,
    DEFAULT_TOOL_STRATEGY,
    DEFAULT_TOOL_VALIDATION_STATUS,
    build_catalog_contract_fields,
)
from .online_discovery import (
    REMOTE_TOOL_PROVIDER_ID,
    discover_online_tool_candidate,
    probe_online_tool_candidate,
)
from .strategy_selector import tool_strategy_decision


DEFAULT_TOOL_MISSING_REQUIREMENT = "binding_resolution_pending"
READY_TOOL_READINESS = "ready"
DEGRADED_TOOL_READINESS = "degraded"
MISSING_TOOL_READINESS = "missing"
VALIDATED_TOOL_STATUS = "validated"
WARNING_TOOL_STATUS = "warning"
FAILED_TOOL_STATUS = "failed"
INSTANCE_PROBE_SOURCE = "instance_runtime_probe"
DISABLE_NETWORK_TOOLS_ENV = "OPENTOWER_DISABLE_NETWORK_TOOLS"

CREDENTIAL_ENVIRONMENT_HINTS: dict[str, list[str]] = {
    "market_data_api_key": ["OPENTOWER_MARKET_DATA_API_KEY", "MARKET_DATA_API_KEY"],
    "ops_console_access": ["OPENTOWER_OPS_CONSOLE_ACCESS", "OPS_CONSOLE_ACCESS"],
}

TOOL_SEED_LIBRARY: dict[str, dict[str, Any]] = {
    "filesystem": {
        "kind": "workspace_io",
        "summary": "Read and write the local company workspace.",
        "capabilities": ["read_files", "write_files", "list_paths"],
        "required_runtime": ["local_workspace"],
        "required_credentials": [],
    },
    "edit": {
        "kind": "editor",
        "summary": "Apply structured edits to generated artifacts and code.",
        "capabilities": ["patch_files", "rewrite_content"],
        "required_runtime": ["local_workspace"],
        "required_credentials": [],
    },
    "grep": {
        "kind": "search",
        "summary": "Search repository and generated outputs for targeted evidence.",
        "capabilities": ["search_text", "filter_matches"],
        "required_runtime": ["local_workspace"],
        "required_credentials": [],
    },
    "shell-test-build": {
        "kind": "shell",
        "summary": "Run tests, builds, and lightweight verification commands.",
        "capabilities": ["run_tests", "run_builds", "capture_logs"],
        "required_runtime": ["shell_access"],
        "required_credentials": [],
    },
    "git": {
        "kind": "vcs",
        "summary": "Inspect repository status, diffs, and history during delivery.",
        "capabilities": ["status", "diff", "history"],
        "required_runtime": ["git_repository"],
        "required_credentials": [],
    },
    "market-data": {
        "kind": "data_feed",
        "summary": "Resolve market prices, series, and instrument snapshots.",
        "capabilities": ["quotes", "timeseries", "instrument_lookup"],
        "required_runtime": ["network_access"],
        "required_credentials": ["market_data_api_key"],
    },
    "news-search": {
        "kind": "search",
        "summary": "Search recent regulated-analysis news and public filings.",
        "capabilities": ["news_search", "document_lookup"],
        "required_runtime": ["network_access"],
        "required_credentials": [],
    },
    "spreadsheet-sql": {
        "kind": "analysis",
        "summary": "Query structured research tables and spreadsheet-style models.",
        "capabilities": ["sql_query", "table_transform", "spreadsheet_export"],
        "required_runtime": ["local_workspace"],
        "required_credentials": [],
    },
    "browser-docs": {
        "kind": "browser",
        "summary": "Open documentation, references, and external operating context.",
        "capabilities": ["open_pages", "extract_content"],
        "required_runtime": ["network_access"],
        "required_credentials": [],
    },
    "asset-registry": {
        "kind": "asset_management",
        "summary": "Track media assets and delivery package lineage.",
        "capabilities": ["asset_lookup", "version_trace", "package_manifest"],
        "required_runtime": ["local_workspace"],
        "required_credentials": [],
    },
    "editorial-review": {
        "kind": "review",
        "summary": "Run editorial packaging and release-readiness checks.",
        "capabilities": ["review_checklists", "approval_capture"],
        "required_runtime": ["local_workspace"],
        "required_credentials": [],
    },
    "dashboard-ops": {
        "kind": "operations",
        "summary": "Inspect operational dashboards and service-state snapshots.",
        "capabilities": ["dashboard_snapshot", "incident_lookup", "queue_health"],
        "required_runtime": ["network_access"],
        "required_credentials": ["ops_console_access"],
    },
}

FAMILY_TOOL_SEED_IDS = {
    "interactive_product_studio": ["filesystem", "edit", "grep", "shell-test-build", "git"],
    "regulated_analysis_risk": ["market-data", "news-search", "spreadsheet-sql", "browser-docs"],
    "narrative_content_studio": ["browser-docs", "asset-registry", "editorial-review"],
    "project_delivery_firm": ["filesystem", "edit", "browser-docs", "git"],
    "operations_heavy_operator": ["filesystem", "shell-test-build", "browser-docs", "dashboard-ops"],
}


def _default_credential_env_names(requirement: str) -> list[str]:
    normalized = str(requirement).strip()
    if not normalized:
        return []
    return [normalized.upper().replace("-", "_")]


def _credential_binding_present(requirement: str) -> bool:
    env_names = CREDENTIAL_ENVIRONMENT_HINTS.get(requirement, _default_credential_env_names(requirement))
    return any(str(os.environ.get(env_name, "")).strip() for env_name in env_names)


def _network_access_enabled() -> bool:
    disabled = str(os.environ.get(DISABLE_NETWORK_TOOLS_ENV, "")).strip().lower()
    return disabled not in {"1", "true", "yes", "on"}


def _git_repository_available(repo_root: Path) -> bool:
    resolved_root = repo_root.resolve()
    for candidate_root in [resolved_root, *resolved_root.parents]:
        if (candidate_root / ".git").exists():
            return True
    try:
        probe = subprocess.run(
            ["git", "-C", str(resolved_root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0 and str(probe.stdout or "").strip().lower() == "true"


def _binding_target_for_tool(*, source_tool_id: str, repo_root: Path, company_root: Path) -> str:
    local_repo_tools = {
        "filesystem",
        "edit",
        "grep",
        "shell-test-build",
        "git",
        "spreadsheet-sql",
        "asset-registry",
        "editorial-review",
    }
    company_scoped_tools = {"dashboard-ops"}
    if source_tool_id in local_repo_tools:
        return repo_root.resolve().as_posix()
    if source_tool_id in company_scoped_tools:
        return company_root.resolve().as_posix()
    return f"external://{source_tool_id}"


def _tool_discovery_payload(row: dict[str, Any]) -> dict[str, Any]:
    provenance = row.get("provenance", {})
    if not isinstance(provenance, dict):
        return {}
    payload = provenance.get("online_discovery", {})
    return payload if isinstance(payload, dict) else {}


def build_family_tool_catalog(
    *,
    company_id: str,
    family_id: str,
    brief: dict[str, Any] | None = None,
    generated_at_utc: str | None = None,
) -> list[dict[str, Any]]:
    seed_ids = FAMILY_TOOL_SEED_IDS.get(family_id, [])
    rows: list[dict[str, Any]] = []
    validated_at_utc = generated_at_utc or ""
    effective_brief = brief if isinstance(brief, dict) else {"company_id": company_id, "constraints": {}}
    for seed_id in seed_ids:
        seed = TOOL_SEED_LIBRARY[seed_id]
        decision = tool_strategy_decision(
            brief=effective_brief,
            family_id=family_id,
            seed_id=seed_id,
            required_runtime=list(seed["required_runtime"]),
            required_credentials=list(seed["required_credentials"]),
        )
        discovery_payload = discover_online_tool_candidate(
            family_id=family_id,
            seed_id=seed_id,
            brief=effective_brief,
            strategy=str(decision.get("strategy", "")).strip(),
            discovered_at_utc=validated_at_utc,
        )
        source_type = str(decision.get("source_type", DEFAULT_TOOL_SOURCE_TYPE)).strip() or DEFAULT_TOOL_SOURCE_TYPE
        source_id = str(decision.get("source_id", seed_id)).strip() or seed_id
        if discovery_payload:
            source_type = str(discovery_payload.get("source_type", source_type)).strip() or source_type
            source_id = str(discovery_payload.get("candidate_id", source_id)).strip() or source_id
        rows.append(
            {
                "id": f"{company_id}-{seed_id}",
                "source_tool_id": seed_id,
                "selected_family": family_id,
                "kind": seed["kind"],
                "summary": seed["summary"],
                "capabilities": list(seed["capabilities"]),
                "required_runtime": list(seed["required_runtime"]),
                "required_credentials": list(seed["required_credentials"]),
                "missing_requirements": [DEFAULT_TOOL_MISSING_REQUIREMENT],
                "discovery_provider_id": str(discovery_payload.get("provider_id", "")).strip() if discovery_payload else "",
                "binding_target_hint": str(discovery_payload.get("binding_target", "")).strip() if discovery_payload else "",
                "installation_hints": (
                    [
                        str(item).strip()
                        for item in discovery_payload.get("installation_hints", [])
                        if str(item).strip()
                    ]
                    if discovery_payload
                    else []
                ),
                **build_catalog_contract_fields(
                    company_id=company_id,
                    selected_family=family_id,
                    strategy=str(decision.get("strategy", DEFAULT_TOOL_STRATEGY)).strip() or DEFAULT_TOOL_STRATEGY,
                    source_type=source_type,
                    source_id=source_id,
                    readiness=DEFAULT_TOOL_READINESS,
                    validation_status=DEFAULT_TOOL_VALIDATION_STATUS,
                    validated_at_utc=validated_at_utc,
                    builder="tool_catalog.build_family_tool_catalog",
                    extra_provenance={
                        "source_tool_id": seed_id,
                        "catalog_kind": seed["kind"],
                        "strategy_rationale": [
                            str(item).strip()
                            for item in decision.get("strategy_rationale", [])
                            if str(item).strip()
                        ],
                        "strategy_inputs": (
                            decision.get("strategy_inputs", {})
                            if isinstance(decision.get("strategy_inputs"), dict)
                            else {}
                        ),
                        "online_discovery": discovery_payload,
                    },
                ),
            }
        )
    return rows


def default_tool_bindings(tool_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "binding_id": f"{row['id']}-binding",
            "tool_id": row["id"],
            "selected_family": row["selected_family"],
            "binding_state": "planned",
            "binding_target": "pending-resolution",
            "resolution_source": row["source_type"],
            "missing_requirements": list(row["missing_requirements"]),
        }
        for row in tool_rows
    ]


def default_tool_readiness(tool_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "tool_id": row["id"],
            "selected_family": row["selected_family"],
            "status": row["readiness"],
            "validation_status": row["validation_status"],
            "missing_requirements": list(row["missing_requirements"]),
            "notes": ["Await binding resolution during instance materialization."],
        }
        for row in tool_rows
    ]


def materialize_tool_runtime(
    tool_rows: list[dict[str, Any]],
    *,
    repo_root: Path,
    company_root: Path,
    validated_at_utc: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    materialized_catalog: list[dict[str, Any]] = []
    materialized_bindings: list[dict[str, Any]] = []
    materialized_readiness: list[dict[str, Any]] = []
    for row in tool_rows:
        tool_id = str(row.get("id", "")).strip()
        source_tool_id = str(row.get("source_tool_id", "")).strip()
        selected_family = str(row.get("selected_family", "")).strip()
        required_runtime = [str(item).strip() for item in row.get("required_runtime", []) if str(item).strip()]
        required_credentials = [str(item).strip() for item in row.get("required_credentials", []) if str(item).strip()]
        missing_requirements: list[str] = []
        notes: list[str] = []

        for requirement in required_runtime:
            if requirement == "local_workspace":
                notes.append(f"local_workspace={company_root.resolve().as_posix()}")
                continue
            if requirement == "shell_access":
                notes.append("shell_access=available")
                continue
            if requirement == "git_repository":
                if _git_repository_available(repo_root):
                    notes.append(f"git_repository={repo_root.resolve().as_posix()}")
                else:
                    missing_requirements.append("git_repository_missing")
                continue
            if requirement == "network_access":
                if _network_access_enabled():
                    notes.append("network_access=enabled")
                else:
                    missing_requirements.append("network_access_disabled")
                continue
            missing_requirements.append(f"unsupported_runtime:{requirement}")

        for credential in required_credentials:
            if _credential_binding_present(credential):
                notes.append(f"credential={credential}:present")
            else:
                missing_requirements.append(f"missing_credential:{credential}")

        discovery_payload = _tool_discovery_payload(row)
        discovery_probe = probe_online_tool_candidate(
            discovery_payload,
            network_enabled=_network_access_enabled(),
        )
        binding_target = (
            str(discovery_probe.get("binding_target", "")).strip()
            or _binding_target_for_tool(
                source_tool_id=source_tool_id,
                repo_root=repo_root,
                company_root=company_root,
            )
        )
        notes.extend(
            [
                str(item).strip()
                for item in discovery_probe.get("notes", [])
                if str(item).strip()
            ]
        )
        notes.extend(
            [
                f"install_hint={str(item).strip()}"
                for item in discovery_probe.get("installation_hints", [])
                if str(item).strip()
            ]
        )
        missing_requirements.extend(
            [
                str(item).strip()
                for item in discovery_probe.get("missing_requirements", [])
                if str(item).strip()
            ]
        )
        if not binding_target:
            missing_requirements.append("binding_target_unresolved")
        missing_requirements = list(dict.fromkeys(missing_requirements))

        if not missing_requirements:
            binding_state = "bound"
            readiness = READY_TOOL_READINESS
            validation_status = VALIDATED_TOOL_STATUS
        elif binding_target:
            binding_state = "degraded"
            readiness = DEGRADED_TOOL_READINESS
            validation_status = WARNING_TOOL_STATUS
        else:
            binding_state = "missing"
            readiness = MISSING_TOOL_READINESS
            validation_status = FAILED_TOOL_STATUS

        if not notes:
            notes = ["No runtime notes captured during instance materialization."]

        catalog_row = {
            **row,
            "missing_requirements": list(missing_requirements),
            "readiness": readiness,
            "validation_status": validation_status,
            "last_validated_at": validated_at_utc,
            "discovery_provider_id": str(discovery_probe.get("provider_id", "")).strip() or str(row.get("discovery_provider_id", "")).strip(),
            "binding_target_hint": str(row.get("binding_target_hint", "")).strip(),
            "installation_hints": [
                str(item).strip()
                for item in row.get("installation_hints", [])
                if str(item).strip()
            ],
            "provenance": {
                **(row.get("provenance", {}) if isinstance(row.get("provenance"), dict) else {}),
                "materialized_at_utc": validated_at_utc,
                "materialization_source": INSTANCE_PROBE_SOURCE,
                "binding_target": binding_target,
                "binding_state": binding_state,
                "remote_probe": {
                    "provider_id": str(discovery_probe.get("provider_id", "")).strip() or REMOTE_TOOL_PROVIDER_ID,
                    "candidate_id": str(discovery_probe.get("candidate_id", "")).strip(),
                    "probe_status": str(discovery_probe.get("probe_status", "")).strip(),
                }
                if discovery_probe
                else {},
            },
        }
        materialized_catalog.append(catalog_row)
        materialized_bindings.append(
            {
                "binding_id": f"{tool_id}-binding",
                "tool_id": tool_id,
                "selected_family": selected_family,
                "binding_state": binding_state,
                "binding_target": binding_target or "pending-resolution",
                "resolution_source": str(discovery_probe.get("resolution_source", "")).strip() or INSTANCE_PROBE_SOURCE,
                "missing_requirements": list(missing_requirements),
                "notes": list(notes),
                "last_validated_at": validated_at_utc,
                "provider_id": str(discovery_probe.get("provider_id", "")).strip() or str(row.get("discovery_provider_id", "")).strip(),
                "discovery_candidate_id": str(discovery_probe.get("candidate_id", "")).strip(),
                "installation_hints": [
                    str(item).strip()
                    for item in discovery_probe.get("installation_hints", [])
                    if str(item).strip()
                ],
                "remote_probe_status": str(discovery_probe.get("probe_status", "")).strip(),
            }
        )
        materialized_readiness.append(
            {
                "tool_id": tool_id,
                "selected_family": selected_family,
                "status": readiness,
                "validation_status": validation_status,
                "missing_requirements": list(missing_requirements),
                "notes": list(notes),
                "last_validated_at": validated_at_utc,
                "provider_id": str(discovery_probe.get("provider_id", "")).strip() or str(row.get("discovery_provider_id", "")).strip(),
                "discovery_candidate_id": str(discovery_probe.get("candidate_id", "")).strip(),
                "remote_probe_status": str(discovery_probe.get("probe_status", "")).strip(),
            }
        )
    return materialized_catalog, materialized_bindings, materialized_readiness


def tool_definition_payloads(
    tool_rows: list[dict[str, Any]],
    binding_rows: list[dict[str, Any]],
    readiness_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    binding_by_tool = {
        str(row.get("tool_id", "")).strip(): row
        for row in binding_rows
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    readiness_by_tool = {
        str(row.get("tool_id", "")).strip(): row
        for row in readiness_rows
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    payloads: list[dict[str, Any]] = []
    for row in tool_rows:
        tool_id = str(row.get("id", "")).strip()
        if not tool_id:
            continue
        payloads.append(
            {
                "tool_id": tool_id,
                "payload": {
                    "tool_id": tool_id,
                    "selected_family": row.get("selected_family"),
                    "catalog": row,
                    "binding": binding_by_tool.get(tool_id, {}),
                    "readiness": readiness_by_tool.get(tool_id, {}),
                },
            }
        )
    return payloads


__all__ = [
    "DEGRADED_TOOL_READINESS",
    "FAMILY_TOOL_SEED_IDS",
    "FAILED_TOOL_STATUS",
    "INSTANCE_PROBE_SOURCE",
    "MISSING_TOOL_READINESS",
    "TOOL_SEED_LIBRARY",
    "VALIDATED_TOOL_STATUS",
    "WARNING_TOOL_STATUS",
    "build_family_tool_catalog",
    "default_tool_bindings",
    "default_tool_readiness",
    "materialize_tool_runtime",
    "tool_definition_payloads",
]
