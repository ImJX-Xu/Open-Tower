from __future__ import annotations

from typing import Any


DEFAULT_SKILL_STRATEGY = "search_then_adapt"
DEFAULT_SKILL_SOURCE_TYPE = "reference_seed"
DEFAULT_SKILL_READINESS = "ready"
DEFAULT_SKILL_VALIDATION_STATUS = "validated"

DEFAULT_TOOL_STRATEGY = "search_then_bind"
DEFAULT_TOOL_SOURCE_TYPE = "platform_seed"
DEFAULT_TOOL_READINESS = "planned"
DEFAULT_TOOL_VALIDATION_STATUS = "pending"


def build_catalog_contract_fields(
    *,
    company_id: str,
    selected_family: str,
    strategy: str,
    source_type: str,
    source_id: str,
    readiness: str,
    validation_status: str,
    validated_at_utc: str,
    builder: str,
    extra_provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    provenance = {
        "builder": builder,
        "company_id": company_id,
        "selected_family": selected_family,
        "strategy": strategy,
        "source_type": source_type,
        "source_id": source_id,
        "generated_at_utc": validated_at_utc,
    }
    if isinstance(extra_provenance, dict):
        provenance.update(extra_provenance)
    return {
        "strategy": strategy,
        "source_type": source_type,
        "source_id": source_id,
        "provenance": provenance,
        "readiness": readiness,
        "validation_status": validation_status,
        "last_validated_at": validated_at_utc,
    }


__all__ = [
    "DEFAULT_SKILL_READINESS",
    "DEFAULT_SKILL_SOURCE_TYPE",
    "DEFAULT_SKILL_STRATEGY",
    "DEFAULT_SKILL_VALIDATION_STATUS",
    "DEFAULT_TOOL_READINESS",
    "DEFAULT_TOOL_SOURCE_TYPE",
    "DEFAULT_TOOL_STRATEGY",
    "DEFAULT_TOOL_VALIDATION_STATUS",
    "build_catalog_contract_fields",
]
