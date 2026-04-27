from __future__ import annotations

from typing import Any


class SkillCatalogError(RuntimeError):
    """Raised when a skill catalog payload is missing required structure."""


REQUIRED_SKILL_KEYS = {
    "id",
    "department",
    "phase",
    "summary",
    "command",
    "default_agents",
    "handoff_chain",
    "escalation_path",
    "acceptance_checks",
    "output",
}

SKILL_LIST_FIELDS = (
    "default_agents",
    "handoff_chain",
    "escalation_path",
    "acceptance_checks",
    "output",
)


def _require_string(value: Any, *, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise SkillCatalogError(f"{label} must be a non-empty string")
    return text


def _require_string_list(value: Any, *, label: str) -> list[str]:
    if not isinstance(value, list) or not value or any(not isinstance(item, str) or not item.strip() for item in value):
        raise SkillCatalogError(f"{label} must be a non-empty list of strings")
    return [str(item).strip() for item in value]


def _normalize_skill_entry(skill: dict[str, Any]) -> dict[str, Any]:
    missing = sorted(REQUIRED_SKILL_KEYS - set(skill))
    if missing:
        raise SkillCatalogError(f"Skill entry missing required keys: {', '.join(missing)}")

    normalized = dict(skill)
    normalized["id"] = _require_string(skill.get("id"), label="Skill id")
    normalized["department"] = _require_string(
        skill.get("department"),
        label=f"Skill '{normalized['id']}' department",
    )
    normalized["phase"] = _require_string(skill.get("phase"), label=f"Skill '{normalized['id']}' phase")
    normalized["summary"] = _require_string(skill.get("summary"), label=f"Skill '{normalized['id']}' summary")
    normalized["command"] = _require_string(skill.get("command"), label=f"Skill '{normalized['id']}' command")
    for field in SKILL_LIST_FIELDS:
        normalized[field] = _require_string_list(skill.get(field), label=f"Skill '{normalized['id']}' field '{field}'")
    return normalized


def validate_skill_catalog_payload(data: dict[str, Any]) -> dict[str, Any]:
    skills = data.get("skills")
    if not isinstance(skills, list) or not skills:
        raise SkillCatalogError("org/skills.yaml must contain a non-empty skills list")

    normalized_skills: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for skill in skills:
        if not isinstance(skill, dict):
            raise SkillCatalogError("Each skill entry must be a mapping")
        normalized = _normalize_skill_entry(skill)
        skill_id = normalized["id"]
        if skill_id in seen_ids:
            raise SkillCatalogError(f"Duplicate skill id: {skill_id}")
        seen_ids.add(skill_id)
        normalized_skills.append(normalized)

    payload = dict(data)
    payload["skills"] = normalized_skills
    return payload


def list_skill_rows(
    skills_cfg: dict[str, Any],
    *,
    department: str | None = None,
    phase: str | None = None,
) -> list[dict[str, Any]]:
    payload = validate_skill_catalog_payload(skills_cfg)
    rows = payload["skills"]
    if department:
        rows = [row for row in rows if row.get("department") == department]
    if phase:
        rows = [row for row in rows if row.get("phase") == phase]
    return sorted(
        (dict(row) for row in rows),
        key=lambda row: (str(row.get("department", "")), str(row.get("phase", "")), str(row.get("id", ""))),
    )


def require_skill_config(
    skills_cfg: dict[str, Any],
    *,
    skill_id: str,
    department: str | None = None,
) -> dict[str, Any]:
    payload = validate_skill_catalog_payload(skills_cfg)
    skill = next((row for row in payload["skills"] if row.get("id") == skill_id), None)
    if not isinstance(skill, dict):
        if department:
            raise ValueError(f"Unknown skill '{skill_id}' for department '{department}'")
        raise ValueError(f"Unknown skill: {skill_id}")
    if department and skill.get("department") != department:
        raise ValueError(f"Unknown skill '{skill_id}' for department '{department}'")
    return dict(skill)


__all__ = [
    "REQUIRED_SKILL_KEYS",
    "SKILL_LIST_FIELDS",
    "SkillCatalogError",
    "list_skill_rows",
    "require_skill_config",
    "validate_skill_catalog_payload",
]
