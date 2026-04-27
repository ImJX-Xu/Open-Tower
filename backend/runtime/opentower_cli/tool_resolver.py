from __future__ import annotations

from typing import Any

from .tool_registry import build_tool_registry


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


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return _stable_unique_strings(value)


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _policy_sources(policy_inputs: dict[str, Any] | None) -> list[dict[str, Any]]:
    root = policy_inputs if isinstance(policy_inputs, dict) else {}
    nested = root.get("tool_policy", {})
    nested_policy = nested if isinstance(nested, dict) else {}
    return [nested_policy, root]


def _first_string(sources: list[dict[str, Any]], *keys: str) -> str:
    for source in sources:
        for key in keys:
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _has_any_key(sources: list[dict[str, Any]], *keys: str) -> bool:
    return any(key in source for source in sources for key in keys)


def _first_bool(sources: list[dict[str, Any]], *keys: str) -> bool | None:
    for source in sources:
        for key in keys:
            if key not in source:
                continue
            value = source.get(key)
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.strip():
                return _truthy(value)
    return None


def _merged_string_list(sources: list[dict[str, Any]], *keys: str) -> list[str]:
    merged: list[str] = []
    for source in sources:
        for key in keys:
            value = source.get(key)
            if isinstance(value, list):
                merged.extend(value)
    return _stable_unique_strings(merged)


def _normalized_policy(policy_inputs: dict[str, Any] | None) -> dict[str, Any]:
    sources = _policy_sources(policy_inputs)
    execution_mode = _first_string(
        sources,
        "execution_mode",
        "tool_execution_mode",
    ) or "best_effort"
    allow_degraded_tools = _first_bool(
        sources,
        "allow_degraded_tools",
        "allow_degraded_tool_execution",
    )
    return {
        "execution_mode": execution_mode,
        "allow_degraded_tools": bool(allow_degraded_tools) if allow_degraded_tools is not None else False,
        "allowed_tool_ids": _merged_string_list(sources, "allowed_tool_ids", "allowed_tools"),
        "prohibited_tool_ids": _merged_string_list(sources, "prohibited_tool_ids", "prohibited_tools"),
        "required_tool_ids": _merged_string_list(sources, "required_tool_ids", "required_tools"),
        "allowed_capabilities": _merged_string_list(sources, "allowed_capabilities", "allowed_tool_capabilities"),
        "prohibited_capabilities": _merged_string_list(sources, "prohibited_capabilities", "prohibited_tool_capabilities"),
        "required_capabilities": _merged_string_list(sources, "required_capabilities", "required_tool_capabilities"),
    }


def _tool_snapshot(row: dict[str, Any], *, disposition: str, reasons: list[str]) -> dict[str, Any]:
    return {
        "tool_id": str(row.get("tool_id", "")).strip(),
        "kind": str(row.get("kind", "")).strip(),
        "summary": str(row.get("summary", "")).strip(),
        "capabilities": _string_list(row.get("capabilities")),
        "readiness": str(row.get("readiness", "")).strip(),
        "binding_state": str(row.get("binding_state", "")).strip(),
        "binding_target": str(row.get("binding_target", "")).strip(),
        "strategy": str(row.get("strategy", "")).strip(),
        "source_type": str(row.get("source_type", "")).strip(),
        "external": bool(row.get("external", False)),
        "missing_requirements": _string_list(row.get("missing_requirements")),
        "notes": _string_list(row.get("notes")),
        "disposition": disposition,
        "reasons": _stable_unique_strings(reasons),
    }


def resolve_tooling(
    *,
    selected_family: str,
    policy_inputs: dict[str, Any] | None = None,
    company_cfg: dict[str, Any] | None = None,
    registry_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    rows = registry_rows if registry_rows is not None else build_tool_registry(company_cfg or {}, selected_family=selected_family)
    sources = _policy_sources(policy_inputs)
    policy = _normalized_policy(policy_inputs)
    allowed_tool_filter = set(policy["allowed_tool_ids"])
    allowed_tool_filter_specified = _has_any_key(sources, "allowed_tool_ids", "allowed_tools")
    prohibited_tool_filter = set(policy["prohibited_tool_ids"])
    allowed_capabilities = set(policy["allowed_capabilities"])
    prohibited_capabilities = set(policy["prohibited_capabilities"])

    ready_tools: list[dict[str, Any]] = []
    degraded_tools: list[dict[str, Any]] = []
    blocked_tools: list[dict[str, Any]] = []
    candidate_tool_ids: list[str] = []

    for row in rows:
        if not isinstance(row, dict):
            continue
        tool_id = str(row.get("tool_id", "")).strip()
        row_family = str(row.get("selected_family", "")).strip()
        if not tool_id:
            continue
        if selected_family and row_family and row_family != selected_family:
            continue
        candidate_tool_ids.append(tool_id)
        capabilities = set(_string_list(row.get("capabilities")))
        reasons: list[str] = []
        if allowed_tool_filter_specified and tool_id not in allowed_tool_filter:
            reasons.append("filtered_by_allowed_tool_ids")
        if tool_id in prohibited_tool_filter:
            reasons.append("prohibited_tool_id")
        prohibited_matches = sorted(capability for capability in capabilities if capability in prohibited_capabilities)
        if prohibited_matches:
            reasons.extend(f"prohibited_capability:{capability}" for capability in prohibited_matches)
        if allowed_capabilities and not capabilities.intersection(allowed_capabilities):
            reasons.append("filtered_by_allowed_capabilities")

        readiness = str(row.get("readiness", "")).strip() or "missing"
        binding_state = str(row.get("binding_state", "")).strip() or "missing"
        missing_requirements = _string_list(row.get("missing_requirements"))
        unavailable_reasons = list(missing_requirements)
        if readiness == "degraded" or binding_state == "degraded":
            unavailable_reasons.append("degraded_runtime")
        elif readiness != "ready" or binding_state not in {"bound", "ready"}:
            unavailable_reasons.append("unbound_runtime")

        if reasons:
            blocked_tools.append(_tool_snapshot(row, disposition="blocked", reasons=reasons))
            continue

        if readiness == "ready" and binding_state in {"bound", "ready"} and not missing_requirements:
            ready_tools.append(_tool_snapshot(row, disposition="ready", reasons=[]))
            continue

        if readiness == "degraded" or binding_state == "degraded" or missing_requirements:
            snapshot = _tool_snapshot(row, disposition="degraded", reasons=unavailable_reasons)
            degraded_tools.append(snapshot)
            if policy["allow_degraded_tools"]:
                ready_tools.append(
                    {
                        **snapshot,
                        "disposition": "allowed_degraded",
                    }
                )
            else:
                blocked_tools.append(
                    {
                        **snapshot,
                        "disposition": "blocked",
                    }
                )
            continue

        blocked_tools.append(_tool_snapshot(row, disposition="blocked", reasons=unavailable_reasons or ["unavailable"]))

    allowed_tool_ids = [row["tool_id"] for row in ready_tools]
    ready_tool_ids = [row["tool_id"] for row in ready_tools if row.get("disposition") == "ready"]
    allowed_degraded_tool_ids = [row["tool_id"] for row in ready_tools if row.get("disposition") == "allowed_degraded"]
    degraded_tool_ids = [row["tool_id"] for row in degraded_tools]
    blocked_tool_ids = _stable_unique_strings([row["tool_id"] for row in blocked_tools])
    external_tool_ids = _stable_unique_strings([row["tool_id"] for row in rows if bool(row.get("external", False))])
    allowed_external_tool_ids = _stable_unique_strings([row["tool_id"] for row in ready_tools if bool(row.get("external", False))])
    available_capabilities = _stable_unique_strings(
        [
            capability
            for row in ready_tools
            for capability in _string_list(row.get("capabilities"))
        ]
    )
    required_tool_ids = list(policy["required_tool_ids"])
    required_capabilities = list(policy["required_capabilities"])
    missing_required_tool_ids = sorted(tool_id for tool_id in required_tool_ids if tool_id not in allowed_tool_ids)
    missing_required_capabilities = sorted(
        capability
        for capability in required_capabilities
        if capability not in available_capabilities
    )
    requires_tooling = (
        policy["execution_mode"] in {"required", "strict", "must_use"}
        or bool(required_tool_ids)
        or bool(required_capabilities)
    )
    blocking_reasons: list[str] = []
    if missing_required_tool_ids:
        blocking_reasons.append(f"missing_required_tool_ids:{', '.join(missing_required_tool_ids)}")
    if missing_required_capabilities:
        blocking_reasons.append(f"missing_required_capabilities:{', '.join(missing_required_capabilities)}")
    if requires_tooling and not allowed_tool_ids:
        blocking_reasons.append("no_allowed_tools_remaining")

    if blocking_reasons:
        status = "blocked"
        summary = "Required tooling unavailable."
    elif degraded_tool_ids or blocked_tool_ids:
        status = "degraded"
        summary = "Tooling resolved with degraded availability."
    else:
        status = "ready"
        summary = "Tooling resolved and ready."

    return {
        "selected_family": selected_family,
        "policy": policy,
        "status": status,
        "summary": summary,
        "requires_tooling": requires_tooling,
        "candidate_tool_ids": _stable_unique_strings(candidate_tool_ids),
        "allowed_tool_ids": allowed_tool_ids,
        "ready_tool_ids": ready_tool_ids,
        "allowed_degraded_tool_ids": allowed_degraded_tool_ids,
        "degraded_tool_ids": degraded_tool_ids,
        "blocked_tool_ids": blocked_tool_ids,
        "external_tool_ids": external_tool_ids,
        "allowed_external_tool_ids": allowed_external_tool_ids,
        "available_capabilities": available_capabilities,
        "required_tool_ids": required_tool_ids,
        "required_capabilities": required_capabilities,
        "missing_required_tool_ids": missing_required_tool_ids,
        "missing_required_capabilities": missing_required_capabilities,
        "blocking_reasons": blocking_reasons,
        "allowed_tools": ready_tools,
        "degraded_tools": degraded_tools,
        "blocked_tools": blocked_tools,
    }


__all__ = [
    "resolve_tooling",
]
