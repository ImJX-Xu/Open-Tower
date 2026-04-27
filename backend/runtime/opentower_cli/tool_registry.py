from __future__ import annotations

from typing import Any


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


def _external_tool_flag(
    *,
    binding_target: str,
    required_runtime: list[str],
    required_credentials: list[str],
) -> bool:
    normalized_target = str(binding_target).strip()
    return (
        normalized_target.startswith("external://")
        or "network_access" in required_runtime
        or bool(required_credentials)
    )


def _tool_registry_entry(
    *,
    tool_id: str,
    selected_family: str,
    catalog: dict[str, Any],
    binding: dict[str, Any],
    readiness: dict[str, Any],
) -> dict[str, Any]:
    required_runtime = _string_list(catalog.get("required_runtime"))
    required_credentials = _string_list(catalog.get("required_credentials"))
    missing_requirements = _stable_unique_strings(
        _string_list(readiness.get("missing_requirements"))
        + _string_list(binding.get("missing_requirements"))
        + _string_list(catalog.get("missing_requirements"))
    )
    notes = _stable_unique_strings(
        _string_list(readiness.get("notes"))
        + _string_list(binding.get("notes"))
    )
    readiness_status = (
        str(readiness.get("status", "")).strip()
        or str(catalog.get("readiness", "")).strip()
        or "missing"
    )
    binding_target = str(binding.get("binding_target", "")).strip()
    return {
        "tool_id": tool_id,
        "selected_family": selected_family,
        "source_tool_id": str(catalog.get("source_tool_id", "")).strip(),
        "source_id": str(catalog.get("source_id", "")).strip() or str(catalog.get("source_tool_id", "")).strip(),
        "kind": str(catalog.get("kind", "")).strip(),
        "summary": str(catalog.get("summary", "")).strip(),
        "capabilities": _string_list(catalog.get("capabilities")),
        "required_runtime": required_runtime,
        "required_credentials": required_credentials,
        "strategy": str(catalog.get("strategy", "")).strip(),
        "source_type": str(catalog.get("source_type", "")).strip(),
        "validation_status": (
            str(readiness.get("validation_status", "")).strip()
            or str(catalog.get("validation_status", "")).strip()
            or "pending"
        ),
        "last_validated_at": (
            str(readiness.get("last_validated_at", "")).strip()
            or str(catalog.get("last_validated_at", "")).strip()
        ),
        "binding_state": str(binding.get("binding_state", "")).strip() or "missing",
        "binding_target": binding_target,
        "resolution_source": str(binding.get("resolution_source", "")).strip(),
        "readiness": readiness_status,
        "missing_requirements": missing_requirements,
        "notes": notes,
        "external": _external_tool_flag(
            binding_target=binding_target,
            required_runtime=required_runtime,
            required_credentials=required_credentials,
        ),
        "catalog": dict(catalog),
        "binding": dict(binding),
        "readiness_payload": dict(readiness),
    }


def build_tool_registry(
    company_cfg: dict[str, Any],
    *,
    selected_family: str = "",
) -> list[dict[str, Any]]:
    tooling = company_cfg.get("tooling", {})
    if not isinstance(tooling, dict):
        return []

    definitions = tooling.get("tool_definitions", [])
    if isinstance(definitions, list) and definitions:
        rows: list[dict[str, Any]] = []
        for definition in definitions:
            if not isinstance(definition, dict):
                continue
            catalog = definition.get("catalog", {})
            binding = definition.get("binding", {})
            readiness = definition.get("readiness", {})
            if not isinstance(catalog, dict):
                continue
            tool_id = str(definition.get("tool_id", catalog.get("id", ""))).strip()
            row_family = str(catalog.get("selected_family", "")).strip()
            if not tool_id:
                continue
            if selected_family and row_family and row_family != selected_family:
                continue
            rows.append(
                _tool_registry_entry(
                    tool_id=tool_id,
                    selected_family=row_family,
                    catalog=catalog,
                    binding=binding if isinstance(binding, dict) else {},
                    readiness=readiness if isinstance(readiness, dict) else {},
                )
            )
        return rows

    catalog_rows = tooling.get("tool_catalog", {}).get("tools", [])
    if not isinstance(catalog_rows, list):
        return []
    binding_by_tool = {
        str(row.get("tool_id", "")).strip(): row
        for row in tooling.get("tool_bindings", [])
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    readiness_by_tool = {
        str(row.get("tool_id", "")).strip(): row
        for row in tooling.get("tool_readiness", [])
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    rows: list[dict[str, Any]] = []
    for catalog in catalog_rows:
        if not isinstance(catalog, dict):
            continue
        tool_id = str(catalog.get("id", "")).strip()
        row_family = str(catalog.get("selected_family", "")).strip()
        if not tool_id:
            continue
        if selected_family and row_family and row_family != selected_family:
            continue
        rows.append(
            _tool_registry_entry(
                tool_id=tool_id,
                selected_family=row_family,
                catalog=catalog,
                binding=binding_by_tool.get(tool_id, {}),
                readiness=readiness_by_tool.get(tool_id, {}),
            )
        )
    return rows


def tool_registry_index(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        str(row.get("tool_id", "")).strip(): row
        for row in rows
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }


__all__ = [
    "build_tool_registry",
    "tool_registry_index",
]
