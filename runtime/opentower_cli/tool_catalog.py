from __future__ import annotations

from typing import Any


DEFAULT_TOOL_STRATEGY = "search_then_bind"
DEFAULT_TOOL_SOURCE_TYPE = "platform_seed"
DEFAULT_TOOL_READINESS = "planned"
DEFAULT_TOOL_VALIDATION_STATUS = "pending"
DEFAULT_TOOL_MISSING_REQUIREMENT = "binding_resolution_pending"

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


def build_family_tool_catalog(*, company_id: str, family_id: str) -> list[dict[str, Any]]:
    seed_ids = FAMILY_TOOL_SEED_IDS.get(family_id, [])
    rows: list[dict[str, Any]] = []
    for seed_id in seed_ids:
        seed = TOOL_SEED_LIBRARY[seed_id]
        rows.append(
            {
                "id": f"{company_id}-{seed_id}",
                "source_tool_id": seed_id,
                "selected_family": family_id,
                "kind": seed["kind"],
                "strategy": DEFAULT_TOOL_STRATEGY,
                "source_type": DEFAULT_TOOL_SOURCE_TYPE,
                "summary": seed["summary"],
                "capabilities": list(seed["capabilities"]),
                "required_runtime": list(seed["required_runtime"]),
                "required_credentials": list(seed["required_credentials"]),
                "readiness": DEFAULT_TOOL_READINESS,
                "validation_status": DEFAULT_TOOL_VALIDATION_STATUS,
                "missing_requirements": [DEFAULT_TOOL_MISSING_REQUIREMENT],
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


__all__ = [
    "FAMILY_TOOL_SEED_IDS",
    "TOOL_SEED_LIBRARY",
    "build_family_tool_catalog",
    "default_tool_bindings",
    "default_tool_readiness",
]
