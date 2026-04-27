from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any


ONLINE_REFERENCE_PROVENANCE_SOURCE = "online_registry"
REMOTE_REFERENCE_PROVIDER_ID = "opentower-reference-registry"
REMOTE_REFERENCE_PROVIDER_LABEL = "OpenTower Remote Reference Registry"
REMOTE_TOOL_PROVIDER_ID = "opentower-tool-registry"
REMOTE_TOOL_PROVIDER_LABEL = "OpenTower Remote Tool Registry"

REFERENCE_ONLINE_CONSTRAINT_KEYS = (
    "prefer_online_search",
    "prefer_online_skill_search",
    "require_online_search",
    "require_online_skill_search",
    "online_search_enabled",
)
TOOL_ONLINE_CONSTRAINT_KEYS = (
    "prefer_online_search",
    "prefer_online_tool_search",
    "require_online_search",
    "require_online_tool_search",
    "online_search_enabled",
)

REMOTE_TOOL_DISCOVERY_LIBRARY: dict[str, dict[str, Any]] = {
    "market-data": {
        "candidate_id": "remote-market-data-feed",
        "source_type": "provider_capability_registry",
        "provider_kind": "http_api",
        "binding_target": "https://registry.opentower.example/market-data/v1",
        "resolution_source": "online_registry_probe",
        "network_required": True,
        "installation_hints": [
            "Set OPENTOWER_MARKET_DATA_API_KEY before execution.",
            "Allow outbound HTTPS access to the configured market-data endpoint.",
        ],
        "probe_notes": [
            "remote_probe_profile=market-data-http",
            "remote_probe_expectation=credentialed_api",
        ],
    },
    "news-search": {
        "candidate_id": "remote-news-search-index",
        "source_type": "provider_capability_registry",
        "provider_kind": "search_api",
        "binding_target": "https://registry.opentower.example/news-search/v1",
        "resolution_source": "online_registry_probe",
        "network_required": True,
        "installation_hints": [
            "Allow outbound HTTPS access for public-news retrieval.",
        ],
        "probe_notes": [
            "remote_probe_profile=public-search",
            "remote_probe_expectation=network_only",
        ],
    },
    "browser-docs": {
        "candidate_id": "remote-browser-docs-gateway",
        "source_type": "provider_capability_registry",
        "provider_kind": "browser_gateway",
        "binding_target": "https://registry.opentower.example/browser-docs/v1",
        "resolution_source": "online_registry_probe",
        "network_required": True,
        "installation_hints": [
            "Allow outbound HTTPS access for documentation browsing.",
        ],
        "probe_notes": [
            "remote_probe_profile=browser-gateway",
            "remote_probe_expectation=network_only",
        ],
    },
    "dashboard-ops": {
        "candidate_id": "remote-dashboard-ops-console",
        "source_type": "provider_capability_registry",
        "provider_kind": "ops_console",
        "binding_target": "https://registry.opentower.example/dashboard-ops/v1",
        "resolution_source": "online_registry_probe",
        "network_required": True,
        "installation_hints": [
            "Set OPENTOWER_OPS_CONSOLE_ACCESS before execution.",
            "Allow outbound HTTPS access to the dashboard gateway.",
        ],
        "probe_notes": [
            "remote_probe_profile=ops-console",
            "remote_probe_expectation=credentialed_gateway",
        ],
    },
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stable_unique_strings(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        text = str(value).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        ordered.append(text)
    return ordered


def _truthy_constraint(constraints: dict[str, Any], *keys: str) -> bool:
    for key in keys:
        value = constraints.get(key)
        if isinstance(value, bool):
            if value:
                return True
            continue
        if isinstance(value, str) and value.strip().lower() in {"1", "true", "yes", "on"}:
            return True
    return False


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return _stable_unique_strings(value)


def online_reference_discovery_requested(constraints: dict[str, Any] | None) -> bool:
    normalized = constraints if isinstance(constraints, dict) else {}
    return _truthy_constraint(normalized, *REFERENCE_ONLINE_CONSTRAINT_KEYS)


def online_tool_discovery_requested(constraints: dict[str, Any] | None) -> bool:
    normalized = constraints if isinstance(constraints, dict) else {}
    return _truthy_constraint(normalized, *TOOL_ONLINE_CONSTRAINT_KEYS)


def discover_online_reference_entries(
    *,
    selected_family: str,
    brief: dict[str, Any],
    local_matches: list[dict[str, Any]],
    discovered_at_utc: str | None = None,
) -> list[dict[str, Any]]:
    constraints = brief.get("constraints", {}) if isinstance(brief, dict) else {}
    if not online_reference_discovery_requested(constraints):
        return []

    discovered_at = discovered_at_utc or _utc_now_iso()
    remote_rows: list[dict[str, Any]] = []
    for base_row in local_matches:
        if not isinstance(base_row, dict):
            continue
        if str(base_row.get("proposed_family", "")).strip() != selected_family:
            continue
        reference_id = str(base_row.get("reference_id", "")).strip()
        source_department_id = str(base_row.get("source_department_id", "")).strip()
        if not reference_id or not source_department_id:
            continue
        remote_row = deepcopy(base_row)
        remote_row["reference_id"] = f"{reference_id}-online"
        remote_row["reference_status"] = "active"
        remote_row["reference_level"] = str(remote_row.get("reference_level", "promoted_reference")).strip() or "promoted_reference"
        remote_row["source_family"] = str(
            remote_row.get("source_family", remote_row.get("proposed_family", selected_family))
        ).strip() or selected_family
        remote_row["proposed_family"] = selected_family
        remote_row["source_company_id"] = (
            str(remote_row.get("source_company_id", "")).strip()
            or f"remote-{selected_family}-reference"
        )
        remote_row["source_department_name"] = (
            str(remote_row.get("source_department_name", "")).strip()
            or source_department_id.replace("-", " ").title()
        )

        department_snapshot = remote_row.get("department_snapshot")
        if not isinstance(department_snapshot, dict):
            agents = _string_list(remote_row.get("agents"))
            owner = str(remote_row.get("owner", "")).strip() or (agents[0] if agents else "")
            if owner and owner not in agents:
                agents.insert(0, owner)
            if owner and agents:
                remote_row["department_snapshot"] = {
                    "id": source_department_id,
                    "name": remote_row["source_department_name"],
                    "owner": owner,
                    "agents": agents,
                }
        skill_catalog = remote_row.get("skill_catalog", remote_row.get("skills"))
        if isinstance(skill_catalog, list):
            remote_row["skill_catalog"] = {"skills": skill_catalog}
        elif isinstance(skill_catalog, dict):
            remote_row["skill_catalog"] = skill_catalog

        provider_result = {
            "provider_id": REMOTE_REFERENCE_PROVIDER_ID,
            "provider_label": REMOTE_REFERENCE_PROVIDER_LABEL,
            "candidate_id": remote_row["reference_id"],
            "discovered_at_utc": discovered_at,
            "registry_url": f"https://registry.opentower.example/references/{selected_family}",
            "query": {
                "selected_family": selected_family,
                "company_id": str(brief.get("company_id", "")).strip(),
                "company_name": str(brief.get("company_name", "")).strip(),
            },
        }
        provenance = deepcopy(remote_row.get("provenance", {}) if isinstance(remote_row.get("provenance"), dict) else {})
        provenance.update(
            {
                "source": ONLINE_REFERENCE_PROVENANCE_SOURCE,
                "provider_id": REMOTE_REFERENCE_PROVIDER_ID,
                "provider_label": REMOTE_REFERENCE_PROVIDER_LABEL,
                "provider_result": provider_result,
            }
        )
        remote_row["provenance"] = provenance
        remote_row["reusable_traits"] = _stable_unique_strings(
            _string_list(remote_row.get("reusable_traits"))
            + [f"Remote registry candidate discovered for family {selected_family}."]
        )
        promotion_decision = deepcopy(
            remote_row.get("promotion_decision", {}) if isinstance(remote_row.get("promotion_decision"), dict) else {}
        )
        promotion_decision.update(
            {
                "target_level": str(remote_row.get("reference_level", "promoted_reference")).strip() or "promoted_reference",
                "status": "registry_candidate",
                "evaluated_at_utc": discovered_at,
            }
        )
        remote_row["promotion_decision"] = promotion_decision
        remote_rows.append(remote_row)
    return remote_rows


def merge_reference_matches(
    *,
    brief: dict[str, Any],
    local_matches: list[dict[str, Any]],
    online_matches: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    constraints = brief.get("constraints", {}) if isinstance(brief, dict) else {}
    require_online = _truthy_constraint(
        constraints,
        "require_online_search",
        "require_online_skill_search",
    )
    if require_online:
        return [*online_matches, *local_matches]
    return [*local_matches, *online_matches]


def discover_online_tool_candidate(
    *,
    family_id: str,
    seed_id: str,
    brief: dict[str, Any],
    strategy: str,
    discovered_at_utc: str | None = None,
) -> dict[str, Any]:
    if strategy not in {"online_search", "hybrid_search"}:
        return {}

    template = deepcopy(REMOTE_TOOL_DISCOVERY_LIBRARY.get(seed_id, {}))
    if not template:
        template = {
            "candidate_id": f"{family_id}-{seed_id}-remote",
            "source_type": "provider_capability_registry",
            "provider_kind": "generic_remote_tool",
            "binding_target": f"https://registry.opentower.example/tools/{seed_id}",
            "resolution_source": "online_registry_probe",
            "network_required": True,
            "installation_hints": [
                f"Bind a remote endpoint for tool seed '{seed_id}'.",
            ],
            "probe_notes": [
                "remote_probe_profile=generic",
                "remote_probe_expectation=network_only",
            ],
        }

    discovered_at = discovered_at_utc or _utc_now_iso()
    template["provider_id"] = REMOTE_TOOL_PROVIDER_ID
    template["provider_label"] = REMOTE_TOOL_PROVIDER_LABEL
    template["strategy"] = strategy
    template["seed_id"] = seed_id
    template["selected_family"] = family_id
    template["discovered_at_utc"] = discovered_at
    template["registry_url"] = f"https://registry.opentower.example/tools/{family_id}/{seed_id}"
    template["source_type"] = "hybrid_tool_registry" if strategy == "hybrid_search" else "provider_capability_registry"
    template["query"] = {
        "selected_family": family_id,
        "company_id": str(brief.get("company_id", "")).strip(),
        "company_name": str(brief.get("company_name", "")).strip(),
        "constraints": deepcopy(brief.get("constraints", {}) if isinstance(brief.get("constraints"), dict) else {}),
    }
    return template


def probe_online_tool_candidate(
    discovery_payload: dict[str, Any] | None,
    *,
    network_enabled: bool,
) -> dict[str, Any]:
    if not isinstance(discovery_payload, dict) or not discovery_payload:
        return {}

    missing_requirements: list[str] = []
    notes: list[str] = [
        f"discovery_provider={str(discovery_payload.get('provider_id', REMOTE_TOOL_PROVIDER_ID)).strip() or REMOTE_TOOL_PROVIDER_ID}",
        f"discovery_candidate={str(discovery_payload.get('candidate_id', '')).strip() or 'unknown'}",
    ]
    if bool(discovery_payload.get("network_required", False)) and not network_enabled:
        missing_requirements.append("network_access_disabled")
        probe_status = "network_blocked"
    else:
        probe_status = "reachable"
    notes.extend(_string_list(discovery_payload.get("probe_notes")))
    notes.append(f"remote_probe_status={probe_status}")
    return {
        "binding_target": str(discovery_payload.get("binding_target", "")).strip(),
        "resolution_source": str(discovery_payload.get("resolution_source", "online_registry_probe")).strip()
        or "online_registry_probe",
        "installation_hints": _string_list(discovery_payload.get("installation_hints")),
        "notes": _stable_unique_strings(notes),
        "missing_requirements": _stable_unique_strings(missing_requirements),
        "provider_id": str(discovery_payload.get("provider_id", REMOTE_TOOL_PROVIDER_ID)).strip() or REMOTE_TOOL_PROVIDER_ID,
        "provider_label": str(discovery_payload.get("provider_label", REMOTE_TOOL_PROVIDER_LABEL)).strip() or REMOTE_TOOL_PROVIDER_LABEL,
        "candidate_id": str(discovery_payload.get("candidate_id", "")).strip(),
        "probe_status": probe_status,
    }


__all__ = [
    "ONLINE_REFERENCE_PROVENANCE_SOURCE",
    "REMOTE_REFERENCE_PROVIDER_ID",
    "REMOTE_TOOL_PROVIDER_ID",
    "discover_online_reference_entries",
    "discover_online_tool_candidate",
    "merge_reference_matches",
    "online_reference_discovery_requested",
    "online_tool_discovery_requested",
    "probe_online_tool_candidate",
]
