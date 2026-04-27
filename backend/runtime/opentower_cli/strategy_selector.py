from __future__ import annotations

from typing import Any


SKILL_STRATEGIES = {
    "local_search",
    "online_search",
    "hybrid_search",
    "generate_only",
    "search_then_adapt",
}
TOOL_STRATEGIES = {
    "local_search",
    "online_search",
    "hybrid_search",
    "generate_only",
    "search_then_bind",
}
LOCAL_TOOL_RUNTIME_HINTS = {"local_workspace", "shell_access", "git_repository"}
REMOTE_REFERENCE_SOURCES = {"online_registry", "remote_marketplace", "remote_reference_file"}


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


def _reference_source(reference: dict[str, Any]) -> str:
    provenance = reference.get("provenance", {})
    if isinstance(provenance, dict):
        source = str(provenance.get("source", "")).strip()
        if source:
            return source
    return "reference_seed"


def _reference_ids(references: list[dict[str, Any]]) -> list[str]:
    return [
        str(row.get("reference_id", "")).strip()
        for row in references
        if isinstance(row, dict) and str(row.get("reference_id", "")).strip()
    ]


def skill_strategy_decision(
    *,
    brief: dict[str, Any],
    matched_references: list[dict[str, Any]],
    selected_family: str,
) -> dict[str, Any]:
    constraints = brief.get("constraints", {})
    if not isinstance(constraints, dict):
        constraints = {}
    reference_ids = _reference_ids(matched_references)
    local_reference_ids = [
        reference_id
        for row, reference_id in zip(matched_references, reference_ids)
        if _reference_source(row) not in REMOTE_REFERENCE_SOURCES
    ]
    remote_reference_ids = [
        reference_id
        for row, reference_id in zip(matched_references, reference_ids)
        if _reference_source(row) in REMOTE_REFERENCE_SOURCES
    ]
    prefer_online = _truthy_constraint(
        constraints,
        "prefer_online_search",
        "prefer_online_skill_search",
        "online_search_enabled",
    )
    require_online = _truthy_constraint(
        constraints,
        "require_online_search",
        "require_online_skill_search",
    )
    force_generate = _truthy_constraint(
        constraints,
        "force_generate_only",
        "force_generate_skills",
        "generate_only_skills",
    )

    if force_generate:
        strategy = "generate_only"
        source_type = "brief_generator"
        source_id = f"brief:{brief.get('company_id', selected_family)}"
        rationale = ["Brief constraints force brief-led skill generation instead of reference-first adaptation."]
    elif require_online and remote_reference_ids:
        strategy = "online_search"
        source_type = "online_reference_registry"
        source_id = remote_reference_ids[0]
        rationale = ["Brief constraints require online skill search and a remote reference source is available."]
    elif prefer_online and reference_ids:
        strategy = "hybrid_search"
        source_type = "hybrid_reference_set"
        source_id = reference_ids[0]
        rationale = ["Brief constraints prefer online augmentation, but a reusable local/reference seed still exists, so use a hybrid strategy."]
    elif local_reference_ids:
        strategy = "search_then_adapt"
        source_type = "local_reference_library"
        source_id = local_reference_ids[0]
        rationale = ["A compatible local reference seed exists, so reuse it first and adapt it into company-scoped skills."]
    elif reference_ids:
        strategy = "search_then_adapt"
        source_type = "reference_seed"
        source_id = reference_ids[0]
        rationale = ["A compatible reference exists, so adapt it into company-scoped skills."]
    else:
        strategy = "generate_only"
        source_type = "brief_generator"
        source_id = f"brief:{brief.get('company_id', selected_family)}"
        rationale = ["No reusable reference matched, so fallback to generation from the brief."]

    return {
        "strategy": strategy,
        "source_type": source_type,
        "source_id": source_id,
        "strategy_rationale": rationale,
        "strategy_inputs": {
            "selected_family": selected_family,
            "reference_ids": reference_ids,
            "local_reference_ids": local_reference_ids,
            "remote_reference_ids": remote_reference_ids,
            "prefer_online": prefer_online,
            "require_online": require_online,
            "force_generate": force_generate,
        },
    }


def tool_strategy_decision(
    *,
    brief: dict[str, Any],
    family_id: str,
    seed_id: str,
    required_runtime: list[str],
    required_credentials: list[str],
) -> dict[str, Any]:
    constraints = brief.get("constraints", {})
    if not isinstance(constraints, dict):
        constraints = {}
    runtime_requirements = [str(item).strip() for item in required_runtime if str(item).strip()]
    credential_requirements = [str(item).strip() for item in required_credentials if str(item).strip()]
    has_local_runtime = any(requirement in LOCAL_TOOL_RUNTIME_HINTS for requirement in runtime_requirements)
    needs_network = "network_access" in runtime_requirements
    prefer_online = _truthy_constraint(
        constraints,
        "prefer_online_search",
        "prefer_online_tool_search",
        "online_search_enabled",
    )
    require_online = _truthy_constraint(
        constraints,
        "require_online_search",
        "require_online_tool_search",
    )
    force_generate = _truthy_constraint(
        constraints,
        "force_generate_only",
        "force_generate_tools",
        "generate_only_tools",
    )

    if force_generate:
        strategy = "generate_only"
        source_type = "brief_generator"
        source_id = f"tool:{family_id}:{seed_id}"
        rationale = ["Brief constraints force tool generation rather than seed reuse or discovery."]
    elif require_online and needs_network:
        strategy = "online_search"
        source_type = "provider_capability_registry"
        source_id = seed_id
        rationale = ["The tool requires external connectivity and the brief explicitly requires online tool discovery."]
    elif prefer_online and (needs_network or credential_requirements):
        strategy = "hybrid_search"
        source_type = "hybrid_tool_registry"
        source_id = seed_id
        rationale = ["The tool needs network/credential capability and the brief prefers online augmentation on top of platform seeds."]
    elif has_local_runtime and not needs_network:
        strategy = "local_search"
        source_type = "platform_seed"
        source_id = seed_id
        rationale = ["The tool can be satisfied from local runtime capabilities, so local discovery is sufficient before binding."]
    else:
        strategy = "search_then_bind"
        source_type = "platform_seed"
        source_id = seed_id
        rationale = ["Use the platform seed as the desired capability profile, then resolve and bind a runtime endpoint during instantiation."]

    return {
        "strategy": strategy,
        "source_type": source_type,
        "source_id": source_id,
        "strategy_rationale": rationale,
        "strategy_inputs": {
            "family_id": family_id,
            "seed_id": seed_id,
            "required_runtime": runtime_requirements,
            "required_credentials": credential_requirements,
            "has_local_runtime": has_local_runtime,
            "needs_network": needs_network,
            "prefer_online": prefer_online,
            "require_online": require_online,
            "force_generate": force_generate,
        },
    }


__all__ = [
    "SKILL_STRATEGIES",
    "TOOL_STRATEGIES",
    "skill_strategy_decision",
    "tool_strategy_decision",
]
