from __future__ import annotations

from copy import deepcopy
from typing import Any


COMPANY_OPERATOR_AGENT_ID = "company-operator"
COMPANY_OPERATOR_DISPLAY_NAME = "Company Operator"
COMPANY_OPERATOR_SOURCE_ROLE_ID = "company-operator"


def company_operator_agent_doc(agent_id: str = COMPANY_OPERATOR_AGENT_ID) -> str:
    return "\n".join(
        [
            "---",
            f"name: {agent_id}",
            'description: "Human-facing company operator for intake, orchestration, monitoring, and escalation."',
            "tools: Read, Glob, Grep, Write, Edit",
            "model: sonnet",
            "---",
            "",
            "# Role Mission",
            "",
            "Serve as the single bridge between a human user and the agent company.",
            "",
            "# Responsibilities",
            "- Translate natural-language requests into scoped objectives, milestones, and acceptance criteria.",
            "- Select the right department workflow and delegate execution to role-specific agents.",
            "- Monitor workflow progress, budgets, tool evidence, artifacts, and review verdicts.",
            "- Make reversible operational decisions; escalate high-impact or ambiguous choices to the user.",
            "- Keep company memory updated with user intent, assumptions, decisions, and handoff state.",
            "",
            "# Boundaries",
            "- Do not bypass specialist code review or evidence gates.",
            "- Do not claim project completion without artifacts and validation evidence.",
            "- Ask the user only for high-impact scope, safety, cost, or product-direction decisions.",
        ]
    )


def generated_company_operator_agent_id(company_id: str) -> str:
    clean = str(company_id).strip()
    return f"{clean}-operator" if clean else COMPANY_OPERATOR_AGENT_ID


def resolve_company_operator_agent_id(company_cfg: dict[str, Any]) -> str:
    company = company_cfg.get("company", {}) if isinstance(company_cfg.get("company"), dict) else {}
    company_id = str(company.get("company_id", "")).strip()
    preferred = generated_company_operator_agent_id(company_id) if company_id else COMPANY_OPERATOR_AGENT_ID
    declared_agents = _declared_agents(company_cfg)
    if preferred in declared_agents:
        return preferred
    if COMPANY_OPERATOR_AGENT_ID in declared_agents:
        return COMPANY_OPERATOR_AGENT_ID
    return COMPANY_OPERATOR_AGENT_ID


def ensure_company_operator_config(company_cfg: dict[str, Any]) -> dict[str, Any]:
    cfg = deepcopy(company_cfg)
    operator_id = resolve_company_operator_agent_id(cfg)
    layers = cfg.setdefault("layers", [])
    if not isinstance(layers, list):
        layers = []
        cfg["layers"] = layers

    if not any(
        isinstance(layer, dict) and operator_id in _string_list(layer.get("agents"))
        for layer in layers
    ):
        layers.insert(
            0,
            {
                "id": "company-operator",
                "name": "Company Operator",
                "agents": [operator_id],
            },
        )

    coordination = cfg.setdefault("coordination", {})
    if isinstance(coordination, dict):
        escalation_path = _string_list(coordination.get("escalation_path"))
        if operator_id not in escalation_path:
            coordination["escalation_path"] = [operator_id] + escalation_path
        cross_department_board = _string_list(coordination.get("cross_department_board"))
        if cross_department_board and operator_id not in cross_department_board:
            coordination["cross_department_board"] = [operator_id] + cross_department_board
        coordination["operator_agent_id"] = operator_id

    departments = cfg.get("departments", [])
    if isinstance(departments, list):
        for department in departments:
            if not isinstance(department, dict):
                continue
            agents = _string_list(department.get("agents"))
            if operator_id not in agents:
                department["agents"] = [operator_id] + agents

    return cfg


def ensure_blueprint_company_operator(blueprint: dict[str, Any]) -> dict[str, Any]:
    payload = deepcopy(blueprint)
    operator_id = generated_company_operator_agent_id(str(payload.get("company_id", "")).strip())

    agents = _string_list(payload.get("agents"))
    if operator_id not in agents:
        payload["agents"] = [operator_id] + agents

    source_department_id = str(payload.get("source_department_id", "")).strip()
    org_graph = payload.setdefault("org_graph", {})
    if isinstance(org_graph, dict):
        departments = org_graph.setdefault("departments", [])
        if isinstance(departments, list):
            for department in departments:
                if not isinstance(department, dict):
                    continue
                department_id = str(department.get("department_id", department.get("id", ""))).strip()
                if source_department_id and department_id and department_id != source_department_id:
                    continue
                department_agents = _string_list(department.get("agents"))
                if operator_id not in department_agents:
                    department["agents"] = [operator_id] + department_agents
        reporting_lines = org_graph.setdefault("reporting_lines", [])
        if isinstance(reporting_lines, list):
            existing = {
                (str(row.get("from", "")).strip(), str(row.get("to", "")).strip())
                for row in reporting_lines
                if isinstance(row, dict)
            }
            for agent_id in _string_list(payload.get("agents")):
                edge = (agent_id, operator_id)
                if agent_id != operator_id and edge not in existing:
                    reporting_lines.append({"from": agent_id, "to": operator_id})

    role_charters = payload.setdefault("role_charters", [])
    if isinstance(role_charters, list) and not any(
        isinstance(row, dict) and str(row.get("role_id", "")).strip() == operator_id
        for row in role_charters
    ):
        role_charters.insert(
            0,
            {
                "role_id": operator_id,
                "source_role_id": COMPANY_OPERATOR_SOURCE_ROLE_ID,
                "display_name": COMPANY_OPERATOR_DISPLAY_NAME,
                "department_id": source_department_id or str(payload.get("owner", "company")).strip() or "company",
                "charter": "Own user intake, orchestration, monitoring, and escalation for the company.",
                "decision_scope": "company_orchestration",
                "primary_kpis": [
                    "intake_clarity",
                    "workflow_throughput",
                    "evidence_completion",
                    "escalation_precision",
                ],
            },
        )

    decision_rights = payload.setdefault("decision_rights", {})
    if isinstance(decision_rights, dict):
        escalation_path = _string_list(decision_rights.get("escalation_path"))
        if operator_id not in escalation_path:
            decision_rights["escalation_path"] = [operator_id] + escalation_path
        decision_rights.setdefault("operator", operator_id)

    generated = payload.setdefault("generated_definitions", {})
    if isinstance(generated, dict):
        agent_docs = generated.setdefault("agents", [])
        if isinstance(agent_docs, list) and not any(
            isinstance(row, dict) and str(row.get("agent_id", "")).strip() == operator_id
            for row in agent_docs
        ):
            agent_docs.insert(
                0,
                {
                    "agent_id": operator_id,
                    "source_role_id": COMPANY_OPERATOR_SOURCE_ROLE_ID,
                    "body": company_operator_agent_doc(operator_id),
                },
            )

    return payload


def _declared_agents(company_cfg: dict[str, Any]) -> set[str]:
    agents: set[str] = set()
    layers = company_cfg.get("layers", [])
    if isinstance(layers, list):
        for layer in layers:
            if isinstance(layer, dict):
                agents.update(_string_list(layer.get("agents")))
    departments = company_cfg.get("departments", [])
    if isinstance(departments, list):
        for department in departments:
            if isinstance(department, dict):
                agents.update(_string_list(department.get("agents")))
                owner = str(department.get("owner", "")).strip()
                if owner:
                    agents.add(owner)
    return agents


def _string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None:
        return []
    text = str(value).strip()
    return [text] if text else []


__all__ = [
    "COMPANY_OPERATOR_AGENT_ID",
    "COMPANY_OPERATOR_DISPLAY_NAME",
    "COMPANY_OPERATOR_SOURCE_ROLE_ID",
    "company_operator_agent_doc",
    "ensure_blueprint_company_operator",
    "ensure_company_operator_config",
    "generated_company_operator_agent_id",
    "resolve_company_operator_agent_id",
]
