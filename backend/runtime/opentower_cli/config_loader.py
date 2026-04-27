from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .skill_catalog import SKILL_LIST_FIELDS, SkillCatalogError, list_skill_rows, validate_skill_catalog_payload


class ConfigError(RuntimeError):
    """Raised when a required config cannot be loaded or is invalid."""


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ConfigError(f"Config must be a mapping: {path}")
    return data


def _require_string_list(value: Any, *, label: str) -> list[str]:
    if not isinstance(value, list) or not value or any(not isinstance(item, str) or not item for item in value):
        raise ConfigError(f"{label} must be a non-empty list of strings")
    return value


def _agent_doc_exists(root: Path, agent_id: str, extra_definition_roots: list[Path]) -> bool:
    if (root / "agent_runtime" / "agents" / f"{agent_id}.md").exists():
        return True
    return any((definition_root / "agents" / f"{agent_id}.md").exists() for definition_root in extra_definition_roots)


def _skill_doc_exists(root: Path, skill_id: str, extra_definition_roots: list[Path]) -> bool:
    if (root / "agent_runtime" / "skills" / skill_id / "SKILL.md").exists():
        return True
    return any((definition_root / "skills" / skill_id / "SKILL.md").exists() for definition_root in extra_definition_roots)


def load_company_config(root: Path) -> dict[str, Any]:
    data = _load_yaml(root / "org" / "company.yaml")
    layers = data.get("layers")
    departments = data.get("departments")
    if not isinstance(layers, list) or not layers:
        raise ConfigError("org/company.yaml must contain a non-empty layers list")
    if not isinstance(departments, list) or not departments:
        raise ConfigError("org/company.yaml must contain a non-empty departments list")

    seen_departments: set[str] = set()
    for department in departments:
        if not isinstance(department, dict):
            raise ConfigError("Each department entry must be a mapping")
        department_id = department.get("id")
        if not isinstance(department_id, str) or not department_id:
            raise ConfigError("Each department must define a non-empty id")
        if department_id in seen_departments:
            raise ConfigError(f"Duplicate department id: {department_id}")
        seen_departments.add(department_id)

        owner = department.get("owner")
        if not isinstance(owner, str) or not owner:
            raise ConfigError(f"Department '{department_id}' must define a non-empty owner")
        agents = _require_string_list(department.get("agents"), label=f"Department '{department_id}' agents")
        if owner not in agents:
            raise ConfigError(f"Department '{department_id}' owner must also appear in its agents list")
        _require_string_list(department.get("skills"), label=f"Department '{department_id}' skills")

    return data


def load_skills_catalog(root: Path) -> dict[str, Any]:
    data = _load_yaml(root / "org" / "skills.yaml")
    try:
        return validate_skill_catalog_payload(data)
    except SkillCatalogError as exc:
        raise ConfigError(str(exc)) from exc


def validate_repository_integrity(
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    extra_definition_roots: list[Path] | None = None,
    enforce_department_minimums: bool = True,
) -> None:
    errors: list[str] = []
    declared_agents: set[str] = set()
    definition_roots = extra_definition_roots or []

    for layer in company_cfg.get("layers", []):
        agents = layer.get("agents")
        if not isinstance(agents, list) or not agents:
            errors.append(f"Layer '{layer.get('id', '?')}' must define a non-empty agents list")
            continue
        declared_agents.update(agent for agent in agents if isinstance(agent, str))

    departments = company_cfg.get("departments", [])
    department_ids = {
        department.get("id")
        for department in departments
        if isinstance(department, dict) and isinstance(department.get("id"), str)
    }
    department_skill_refs: dict[str, set[str]] = {}
    for department in departments:
        department_id = department.get("id")
        if not isinstance(department_id, str):
            continue
        agents = department.get("agents", [])
        skills = department.get("skills", [])
        declared_agents.update(agent for agent in agents if isinstance(agent, str))
        department_skill_refs[department_id] = set(skill for skill in skills if isinstance(skill, str))

        if enforce_department_minimums:
            if len(agents) < 8:
                errors.append(f"Department '{department_id}' must define at least 8 agents")
            if len(skills) < 8:
                errors.append(f"Department '{department_id}' must define at least 8 skills")

        for agent in agents:
            if not _agent_doc_exists(root, agent, definition_roots):
                errors.append(f"Missing agent definition: agent_runtime/agents/{agent}.md")

    for agent in declared_agents:
        if not _agent_doc_exists(root, agent, definition_roots):
            errors.append(f"Missing agent definition: agent_runtime/agents/{agent}.md")

    skill_rows = list_skill_rows(skills_cfg)
    skill_by_id: dict[str, dict[str, Any]] = {}
    for skill in skill_rows:
        skill_id = skill.get("id")
        if not isinstance(skill_id, str):
            continue
        skill_by_id[skill_id] = skill
        department = skill.get("department")
        if department not in department_ids:
            errors.append(f"Skill '{skill_id}' references unknown department '{department}'")
        if skill.get("command") != f"/{skill_id}":
            errors.append(f"Skill '{skill_id}' command must be '/{skill_id}'")

        referenced_agents = set()
        for key in SKILL_LIST_FIELDS[:3]:
            referenced_agents.update(skill.get(key, []))
        unknown_agents = sorted(agent for agent in referenced_agents if agent not in declared_agents)
        if unknown_agents:
            errors.append(f"Skill '{skill_id}' references unknown agents: {', '.join(unknown_agents)}")

        if not _skill_doc_exists(root, skill_id, definition_roots):
            errors.append(f"Missing skill definition: agent_runtime/skills/{skill_id}/SKILL.md")

    for department_id, skill_ids in department_skill_refs.items():
        for skill_id in sorted(skill_ids):
            skill = skill_by_id.get(skill_id)
            if not skill:
                errors.append(f"Department '{department_id}' references missing skill '{skill_id}'")
                continue
            if skill.get("department") != department_id:
                errors.append(
                    f"Skill '{skill_id}' is assigned to department '{skill.get('department')}', not '{department_id}'"
                )

    required_docs = [
        root / "agent_runtime" / "docs" / "agent-coordination-map.md",
        root / "agent_runtime" / "docs" / "agent-upgrade-path.md",
        root / "agent_runtime" / "docs" / "agentic-workflow-playbook.md",
        root / "agent_runtime" / "docs" / "skills-reference.md",
    ]
    for doc in required_docs:
        if not doc.exists():
            errors.append(f"Missing documentation file: {doc.relative_to(root).as_posix()}")

    if errors:
        joined = "\n- ".join(errors)
        raise ConfigError(f"Repository integrity check failed:\n- {joined}")
