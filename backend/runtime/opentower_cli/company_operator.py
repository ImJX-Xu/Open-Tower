from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from .llm_gateway import ProviderError
from .collaboration_kernel import (
    PerformanceFilters,
    budget_report,
    inspect_run,
    list_incidents,
    list_memory_entries,
    load_kernel,
    load_or_init_kernel,
    materialize_performance_ledger,
    write_memory_entry,
)
from .engine import list_skills
from .operator_brain import OperatorBrainDecision, decide_operator_actions
from .operator_contract import resolve_company_operator_agent_id
from .runtime_layout import instance_runtime_layout, repo_runtime_layout
from .runtime_service import load_dispatch_runtime, load_repo_configs


DispatchHandler = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class OperatorRuntime:
    company_cfg: dict[str, Any]
    skills_cfg: dict[str, Any]
    runtime_root: Path | None
    ctx: Any


def list_company_instances(root: Path, *, include_reference: bool = True) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if include_reference:
        rows.append(
            {
                "company_id": "repo-global",
                "company_name": "OpenTower Reference Group",
                "company_root": None,
                "mode": "repo-global",
                "lifecycle_state": "active",
                "selected_family": None,
            }
        )
    companies_root = root / "production" / "companies"
    if not companies_root.exists():
        return rows
    for instance_file in sorted(companies_root.glob("*/instance.json")):
        payload = _read_json(instance_file, {})
        if not isinstance(payload, dict):
            continue
        rows.append(
            {
                "company_id": str(payload.get("company_id", instance_file.parent.name)).strip() or instance_file.parent.name,
                "company_name": str(payload.get("company_name", instance_file.parent.name)).strip() or instance_file.parent.name,
                "company_root": instance_file.parent.resolve().as_posix(),
                "mode": "instance",
                "lifecycle_state": str(payload.get("lifecycle_state", "active")).strip() or "active",
                "selected_family": str(payload.get("selected_family", "")).strip() or None,
            }
        )
    return rows


def operator_status(root: Path, locator: dict[str, Any], *, initialize: bool = False) -> dict[str, Any]:
    runtime = _load_operator_runtime(root, locator, initialize=initialize)
    company = runtime.company_cfg.get("company", {}) if isinstance(runtime.company_cfg.get("company"), dict) else {}
    performance_payload = materialize_performance_ledger(runtime.ctx, filters=PerformanceFilters(), persist=False)
    performance_entries = performance_payload.get("entries", [])
    if not isinstance(performance_entries, list):
        performance_entries = []
    budgets = budget_report(runtime.ctx, seed_defaults=True, persist=False)
    incidents = list_incidents(runtime.ctx)
    memories = _safe_memory_entries(runtime.ctx)
    workflows = _workflow_options(runtime.company_cfg, runtime.skills_cfg)
    operator_id = resolve_company_operator_agent_id(runtime.company_cfg)
    runs = _recent_runs(performance_entries, workflows, limit=6)
    return {
        "operator": {
            "agent_id": operator_id,
            "display_name": "Company Operator",
            "capabilities": [
                "chat",
                "intake",
                "dispatch",
                "monitor",
                "agent_status",
                "budget_status",
                "escalation",
            ],
        },
        "company": {
            "company_id": str(company.get("company_id", runtime.ctx.company_id)).strip() or runtime.ctx.company_id,
            "name": str(company.get("name", "OpenTower")).strip() or "OpenTower",
            "mode": "instance" if runtime.runtime_root else "repo-global",
            "company_root": runtime.runtime_root.as_posix() if runtime.runtime_root else None,
            "family": str(company.get("family", "")).strip() or None,
        },
        "workflows": workflows,
        "recent_runs": runs,
        "agents": _agent_status(runtime.company_cfg, performance_entries, incidents),
        "budget": _budget_status(budgets),
        "memory": {
            "recent_count": len(memories),
            "recent": memories[:5],
        },
        "companies": list_company_instances(root),
    }


def operator_chat(
    root: Path,
    payload: dict[str, Any],
    *,
    dispatch_handler: DispatchHandler | None = None,
) -> dict[str, Any]:
    message = str(payload.get("message", "")).strip()
    if not message:
        raise ValueError("operator chat requires message")
    runtime = _load_operator_runtime(root, payload, initialize=True)
    status = operator_status(root, payload, initialize=False)
    intent = "slash_command" if _is_slash_command(message) else "conversation"
    selected = None
    intake = _build_intake(message, selected, status)

    if _is_slash_command(message):
        brain = _slash_command_decision(message=message, status=status)
    else:
        brain = _operator_brain_decision(
            payload=payload,
            message=message,
            status=status,
        )
    action_results = _execute_operator_actions(
        payload=payload,
        message=message,
        brain_actions=_actions_with_brain_confirmation(brain.actions, brain.needs_user_confirmation),
        status=status,
        runtime=runtime,
        dispatch_handler=dispatch_handler,
    )
    selected = _selected_workflow_from_results(action_results) or selected
    if selected:
        intake = _build_intake(message, selected, status)
    dispatch_request = _first_result_value(action_results, "dispatch_request")
    dispatch_response = _first_result_value(action_results, "dispatch_response")
    reply = _operator_action_reply(brain_reply=brain.reply, action_results=action_results)
    turn = {
        "message_id": f"operator-msg-{uuid4().hex[:10]}",
        "created_at_utc": _utc_now_iso(),
        "user_message": message,
        "intent": intent,
        "brain": brain.as_dict(),
        "action_results": action_results,
        "selected_workflow": selected,
        "intake": intake,
        "dispatch_request": dispatch_request,
        "dispatch_response": dispatch_response,
        "reply": reply,
    }
    _persist_operator_turn(runtime, turn)
    return {
        "operator": status["operator"],
        "company": status["company"],
        "message": turn,
        "reply": reply,
        "intent": intent,
        "intake": intake,
        "selected_workflow": selected,
        "dispatch_request": dispatch_request,
        "dispatch_response": dispatch_response,
        "action_results": action_results,
        "brain": brain.as_dict(),
        "status": status,
    }


def _load_operator_runtime(root: Path, locator: dict[str, Any], *, initialize: bool) -> OperatorRuntime:
    company_id = str(locator.get("company_id", "")).strip() or None
    company_root = str(locator.get("company_root", "")).strip() or None
    if company_id == "repo-global":
        company_id = None
    if company_id or company_root:
        company_cfg, skills_cfg, runtime_root = load_dispatch_runtime(
            root=root,
            company_id=company_id,
            company_root=company_root,
        )
        loader = load_or_init_kernel if initialize else load_kernel
        return OperatorRuntime(
            company_cfg=company_cfg,
            skills_cfg=skills_cfg,
            runtime_root=runtime_root,
            ctx=loader(instance_runtime_layout(runtime_root), company_cfg),
        )
    company_cfg, skills_cfg = load_repo_configs(root)
    loader = load_or_init_kernel if initialize else load_kernel
    return OperatorRuntime(
        company_cfg=company_cfg,
        skills_cfg=skills_cfg,
        runtime_root=None,
        ctx=loader(repo_runtime_layout(root), company_cfg),
    )


def _workflow_options(company_cfg: dict[str, Any], skills_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    department_names = {
        str(row.get("id", "")).strip(): str(row.get("name", "")).strip()
        for row in company_cfg.get("departments", [])
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    rows: list[dict[str, Any]] = []
    for skill in list_skills(skills_cfg):
        department = str(skill.get("department", "")).strip()
        rows.append(
            {
                "department": department,
                "department_name": department_names.get(department, department),
                "skill_id": str(skill.get("id", "")).strip(),
                "phase": str(skill.get("phase", "")).strip(),
                "summary": str(skill.get("summary", "")).strip(),
                "default_agents": _string_list(skill.get("default_agents")),
                "handoff_chain": _string_list(skill.get("handoff_chain")),
                "escalation_path": _string_list(skill.get("escalation_path")),
                "acceptance_checks": _string_list(skill.get("acceptance_checks")),
                "output": _string_list(skill.get("output")),
            }
        )
    return rows


def _is_slash_command(message: str) -> bool:
    return str(message or "").lstrip().startswith("/")


def _slash_command_decision(*, message: str, status: dict[str, Any]) -> OperatorBrainDecision:
    command_line = str(message or "").strip()[1:].strip()
    if not command_line:
        return _local_command_decision(
            reply="请输入明确的 / 命令。可用：/status、/agent [id]、/run [id]、/dispatch <department>/<skill_id> <objective>。",
            actions=[{"type": "reply"}],
            confidence=1.0,
        )
    command, _, remainder = command_line.partition(" ")
    command = command.lower().strip()
    remainder = remainder.strip()
    if command in {"help", "?"}:
        return _local_command_decision(
            reply=(
                "可用命令：/status 查看公司状态；/agent [agent_id] 查看 agent；"
                "/run [run_id] 查看运行；/dispatch <department>/<skill_id> <objective> 准备下发。"
            ),
            actions=[{"type": "reply"}],
            confidence=1.0,
        )
    if command in {"status", "progress"}:
        return _local_command_decision(
            reply="我会读取当前公司状态。",
            actions=[{"type": "inspect_status"}],
            confidence=1.0,
        )
    if command == "agent":
        return _local_command_decision(
            reply="我会读取 agent 状态。",
            actions=[{"type": "inspect_agent", "agent_id": remainder}],
            confidence=1.0,
        )
    if command == "run":
        return _local_command_decision(
            reply="我会读取运行记录。",
            actions=[{"type": "inspect_run", "run_id": remainder}],
            confidence=1.0,
        )
    if command in {"dispatch", "workflow"}:
        target, _, objective = remainder.partition(" ")
        workflow = _workflow_from_slash_target(target=target, workflows=status.get("workflows", []))
        if workflow is None or not objective.strip():
            return _local_command_decision(
                reply="格式：/dispatch <department>/<skill_id> <objective>。例如：/dispatch game/game-code-implementation 实现一个小游戏原型。",
                actions=[{"type": "ask_user", "question": "请补全 department/skill_id 和 objective。"}],
                confidence=1.0,
            )
        return _local_command_decision(
            reply=f"已按显式命令准备下发到 {workflow['department']}/{workflow['skill_id']}，等待你确认执行。",
            actions=[
                {
                    "type": "dispatch_workflow",
                    "department": workflow["department"],
                    "skill_id": workflow["skill_id"],
                    "objective": objective.strip(),
                    "requires_confirmation": True,
                    "source": "slash",
                }
            ],
            confidence=1.0,
        )
    return _local_command_decision(
        reply=f"未知命令：/{command}。可用：/status、/agent、/run、/dispatch、/help。",
        actions=[{"type": "reply"}],
        confidence=1.0,
    )


def _workflow_from_slash_target(*, target: str, workflows: list[dict[str, Any]]) -> dict[str, Any] | None:
    clean = str(target or "").strip()
    if not clean:
        return None
    department = ""
    skill_id = clean
    if "/" in clean:
        department, skill_id = [part.strip() for part in clean.split("/", 1)]
    for workflow in workflows:
        if not isinstance(workflow, dict):
            continue
        if skill_id and str(workflow.get("skill_id", "")).strip() != skill_id:
            continue
        if department and str(workflow.get("department", "")).strip() != department:
            continue
        return dict(workflow)
    return None


def _local_command_decision(*, reply: str, actions: list[dict[str, Any]], confidence: float) -> OperatorBrainDecision:
    return OperatorBrainDecision(
        reply=reply,
        actions=actions,
        confidence=confidence,
        needs_user_confirmation=False,
        assumptions=["Explicit slash command; local command parser only, no natural-language routing."],
        provider="local-command",
        model=None,
        usage={},
    )


def _build_intake(message: str, selected: dict[str, Any] | None, status: dict[str, Any]) -> dict[str, Any]:
    scope = "Turn the user request into a bounded, reviewable workflow objective."
    acceptance = [
        "明确阶段边界和默认假设",
        "产出可审查 artifact 或代码变更",
        "保留运行记录、工具证据和 QA verdict",
        "遇到高成本/高风险/不可逆决策时请示用户",
    ]
    if selected:
        acceptance.extend(_string_list(selected.get("acceptance_checks"))[:4])
    return {
        "normalized_objective": message,
        "scope_policy": scope,
        "default_assumptions": [
            "默认先落 MVP/vertical slice，不直接承诺完整产品完工",
            "默认使用当前公司已配置的 memory、skills、tools 和 provider",
            "默认把实现、验证、review 分给不同角色执行",
        ],
        "stage_boundary": {
            "current_stage": str(selected.get("phase", "intake")) if selected else "intake",
            "definition_of_done": acceptance,
        },
        "clarifying_questions": _clarifying_questions(message),
        "selected_company": status["company"],
    }


def _dispatch_request(
    *,
    payload: dict[str, Any],
    message: str,
    selected: dict[str, Any],
    intake: dict[str, Any],
    runtime: OperatorRuntime,
) -> dict[str, Any]:
    objective = "\n".join(
        [
            f"Operator intake objective: {message}",
            f"Scope policy: {intake['scope_policy']}",
            "Default assumptions:",
            *[f"- {item}" for item in intake["default_assumptions"]],
            "Acceptance criteria:",
            *[f"- {item}" for item in intake["stage_boundary"]["definition_of_done"]],
            "Operator instruction: execute the selected workflow, preserve tool evidence, and escalate unresolved high-impact decisions.",
        ]
    )
    request = {
        "department": selected["department"],
        "skill_id": selected["skill_id"],
        "objective": objective,
        "execute": bool(payload.get("execute", True)),
        "async": bool(payload.get("async", True)),
        "max_tokens": int(payload.get("max_tokens", 5000) or 5000),
        "temperature": float(payload.get("temperature", 0.2) or 0.2),
    }
    if runtime.runtime_root is not None:
        request["company_root"] = runtime.runtime_root.as_posix()
    return request


def _operator_brain_decision(
    *,
    payload: dict[str, Any],
    message: str,
    status: dict[str, Any],
) -> Any:
    try:
        return decide_operator_actions(
            message=message,
            status=status,
            history=_operator_history(status),
            max_tokens=_int_value(payload.get("operator_max_tokens"), 1200),
            temperature=_float_value(payload.get("operator_temperature"), 0.1),
        )
    except (ProviderError, ValueError) as exc:
        return OperatorBrainDecision(
            reply=(
                "LLM \u603b\u7ba1\u5f53\u524d\u4e0d\u53ef\u7528\uff1b\u81ea\u7136\u8bed\u8a00\u4e0d\u4f1a\u5207\u6362\u5230\u672c\u5730\u89c4\u5219\u8def\u7531\u3002"
                "\u8bf7\u7a0d\u540e\u91cd\u8bd5\uff0c\u6216\u4f7f\u7528 /status\u3001/agent\u3001/run \u8fd9\u7c7b\u663e\u5f0f\u547d\u4ee4\u67e5\u770b\u72b6\u6001\u3002"
            ),
            actions=[{"type": "reply"}],
            confidence=0.0,
            needs_user_confirmation=False,
            assumptions=["Natural-language routing requires the LLM operator brain."],
            routing_rationale="No routing decision was made because the LLM operator brain was unavailable.",
            fallback_reason=str(exc),
        )

def _execute_operator_actions(
    *,
    payload: dict[str, Any],
    message: str,
    brain_actions: list[dict[str, Any]],
    status: dict[str, Any],
    runtime: OperatorRuntime,
    dispatch_handler: DispatchHandler | None,
) -> list[dict[str, Any]]:
    actions = brain_actions or [{"type": "reply"}]
    results: list[dict[str, Any]] = []
    for action in actions:
        action_type = str(action.get("type", "")).strip()
        if action_type == "reply":
            results.append({"type": action_type, "status": "ok"})
            continue
        if action_type == "ask_user":
            results.append(
                {
                    "type": action_type,
                    "status": "needs_user_input",
                    "question": str(action.get("question", "")).strip(),
                    "choices": _choice_list(action.get("choices")),
                }
            )
            continue
        if action_type == "inspect_status":
            results.append({"type": action_type, "status": "ok", "summary": _status_summary(status)})
            continue
        if action_type == "inspect_agent":
            agent_id = str(action.get("agent_id", "")).strip()
            matches = [
                row for row in status.get("agents", [])
                if not agent_id or str(row.get("agent_id", "")).strip() == agent_id
            ]
            results.append({"type": action_type, "status": "ok", "agent_id": agent_id or None, "agents": matches[:12]})
            continue
        if action_type == "inspect_run":
            run_id = str(action.get("run_id", "")).strip()
            if not run_id:
                latest = status.get("recent_runs", [{}])
                if isinstance(latest, list) and latest:
                    run_id = str(latest[0].get("run_id", "")).strip()
            if not run_id:
                results.append({"type": action_type, "status": "blocked", "error": "No run_id provided and no recent run exists."})
                continue
            try:
                results.append({"type": action_type, "status": "ok", "run_id": run_id, "run": inspect_run(runtime.ctx, run_id=run_id)})
            except (ValueError, OSError) as exc:
                results.append({"type": action_type, "status": "error", "run_id": run_id, "error": str(exc)})
            continue
        if action_type == "dispatch_workflow":
            results.append(
                _execute_dispatch_action(
                    payload=payload,
                    message=message,
                    action=action,
                    status=status,
                    runtime=runtime,
                    dispatch_handler=dispatch_handler,
                )
            )
            continue
        results.append({"type": action_type or "unknown", "status": "blocked", "error": "Unsupported operator action."})
    return results


def _actions_with_brain_confirmation(actions: list[dict[str, Any]], needs_confirmation: bool) -> list[dict[str, Any]]:
    if not needs_confirmation:
        return actions
    updated: list[dict[str, Any]] = []
    for action in actions:
        if str(action.get("type", "")).strip() == "dispatch_workflow":
            updated.append({**action, "requires_confirmation": True})
        else:
            updated.append(action)
    return updated


def _execute_dispatch_action(
    *,
    payload: dict[str, Any],
    message: str,
    action: dict[str, Any],
    status: dict[str, Any],
    runtime: OperatorRuntime,
    dispatch_handler: DispatchHandler | None,
) -> dict[str, Any]:
    selected = _workflow_from_action(action, status.get("workflows", []))
    if selected is None:
        return {
            "type": "dispatch_workflow",
            "status": "blocked",
            "error": "dispatch_workflow requires an exact department and skill_id from the LLM or /dispatch command.",
        }
    objective = str(action.get("objective", "")).strip() or message
    intake = _build_intake(objective, selected, status)
    dispatch_request = _dispatch_request(
        payload=payload,
        message=objective,
        selected=selected,
        intake=intake,
        runtime=runtime,
    )
    requires_confirmation = bool(action.get("requires_confirmation", action.get("needs_user_confirmation", False)))
    allowed = _operator_action_execution_allowed(payload, message=message, requires_confirmation=requires_confirmation)
    result: dict[str, Any] = {
        "type": "dispatch_workflow",
        "status": "pending_confirmation" if not allowed else "ready",
        "selected_workflow": selected,
        "dispatch_request": dispatch_request,
        "requires_confirmation": requires_confirmation,
    }
    if not allowed:
        result["summary"] = "Dispatch prepared but not executed; user confirmation is required."
        return result
    if dispatch_handler is None:
        result["status"] = "blocked"
        result["error"] = "Dispatch handler is not available."
        return result
    dispatch_response = dispatch_handler(dispatch_request)
    result["status"] = "executed"
    result["dispatch_response"] = dispatch_response
    result["summary"] = f"Dispatched workflow {selected['department']}/{selected['skill_id']}."
    return result


def _workflow_from_action(action: dict[str, Any], workflows: list[dict[str, Any]]) -> dict[str, Any] | None:
    department = str(action.get("department", "")).strip()
    skill_id = str(action.get("skill_id", "")).strip()
    for workflow in workflows:
        if skill_id and str(workflow.get("skill_id", "")).strip() != skill_id:
            continue
        if department and str(workflow.get("department", "")).strip() != department:
            continue
        return dict(workflow)
    return None


def _operator_action_execution_allowed(
    payload: dict[str, Any],
    *,
    message: str,
    requires_confirmation: bool,
) -> bool:
    if _bool_value(payload.get("auto_dispatch"), False) or _bool_value(payload.get("dispatch"), False):
        return True
    return False


def _operator_action_reply(*, brain_reply: str, action_results: list[dict[str, Any]]) -> str:
    lines = [brain_reply.strip()] if brain_reply.strip() else []
    for result in action_results:
        summary = _action_result_summary(result)
        if summary:
            lines.append(summary)
    return "\n".join(dict.fromkeys(lines)).strip() or "我已处理。"


def _action_result_summary(result: dict[str, Any]) -> str:
    action_type = str(result.get("type", "")).strip()
    status = str(result.get("status", "")).strip()
    if action_type == "inspect_status":
        return str(result.get("summary", "")).strip()
    if action_type == "inspect_agent":
        agents = result.get("agents", [])
        count = len(agents) if isinstance(agents, list) else 0
        return f"已查看 agent 状态：{count} 个匹配项。"
    if action_type == "inspect_run":
        if status == "ok":
            return f"已读取 run：{result.get('run_id')}。"
        return f"读取 run 失败：{result.get('error', 'unknown error')}"
    if action_type == "dispatch_workflow":
        if status == "executed":
            response = result.get("dispatch_response", {}) if isinstance(result.get("dispatch_response"), dict) else {}
            return f"已下发 workflow，run_id={response.get('run_id', 'unknown')}。"
        if status == "pending_confirmation":
            selected = result.get("selected_workflow", {}) if isinstance(result.get("selected_workflow"), dict) else {}
            return f"已准备下发到 {selected.get('department')}/{selected.get('skill_id')}，等待你确认执行。"
        return f"下发失败：{result.get('error', 'unknown error')}"
    if action_type == "ask_user":
        question = str(result.get("question", "")).strip()
        choices = result.get("choices", [])
        choice_text = ""
        if isinstance(choices, list) and choices:
            labels = [
                str(choice.get("label", choice.get("value", ""))).strip()
                for choice in choices
                if isinstance(choice, dict)
            ]
            labels = [label for label in labels if label]
            if labels:
                choice_text = f" 可选：{' / '.join(labels[:5])}"
        return f"需要你确认：{question}{choice_text}" if question else f"需要你确认下一步。{choice_text}".strip()
    return ""


def _status_summary(status: dict[str, Any]) -> str:
    company = status.get("company", {}) if isinstance(status.get("company"), dict) else {}
    recent_runs = status.get("recent_runs", []) if isinstance(status.get("recent_runs"), list) else []
    latest_run = recent_runs[0].get("run_id") if recent_runs and isinstance(recent_runs[0], dict) else "none"
    budget = status.get("budget", {}) if isinstance(status.get("budget"), dict) else {}
    return (
        f"当前公司：{company.get('name', '-')}; "
        f"最近 run：{latest_run}; "
        f"agent 数：{len(status.get('agents', [])) if isinstance(status.get('agents'), list) else 0}; "
        f"预算阻塞：{budget.get('blocking_count', 0)}。"
    )


def _operator_history(status: dict[str, Any]) -> list[dict[str, Any]]:
    memory = status.get("memory", {}) if isinstance(status.get("memory"), dict) else {}
    rows = memory.get("recent", []) if isinstance(memory.get("recent"), list) else []
    history: list[dict[str, Any]] = []
    for row in reversed(rows):
        if not isinstance(row, dict):
            continue
        user_message = str(row.get("user_message", "")).strip()
        if user_message:
            history.append(
                {
                    "role": "user",
                    "created_at_utc": str(row.get("created_at_utc", "")).strip(),
                    "content": user_message[:600],
                }
            )
        reply = str(row.get("reply", "")).strip()
        if _is_transient_operator_health_reply(reply) or _is_low_value_operator_reply(reply):
            continue
        if reply:
            history.append(
                {
                    "role": "operator",
                    "created_at_utc": str(row.get("created_at_utc", "")).strip(),
                    "content": reply[:600],
                }
            )
    return history


def _selected_workflow_from_results(results: list[dict[str, Any]]) -> dict[str, Any] | None:
    for result in results:
        selected = result.get("selected_workflow")
        if isinstance(selected, dict):
            return selected
    return None


def _first_result_value(results: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    for result in results:
        value = result.get(key)
        if isinstance(value, dict):
            return value
    return None


def _persist_operator_turn(runtime: OperatorRuntime, turn: dict[str, Any]) -> None:
    operator_id = resolve_company_operator_agent_id(runtime.company_cfg)
    content = {
        "operator_agent_id": operator_id,
        "turn": turn,
    }
    write_memory_entry(
        runtime.ctx,
        layer="episodic",
        memory_type="operator_conversation_turn",
        owner_scope=operator_id,
        source_record_ids=_source_record_ids(turn),
        content=content,
        retrieval_metadata={
            "intent": turn.get("intent"),
            "selected_skill_id": (turn.get("selected_workflow") or {}).get("skill_id"),
            "selected_department": (turn.get("selected_workflow") or {}).get("department"),
        },
        state="episodic_recorded",
    )


def _source_record_ids(turn: dict[str, Any]) -> list[str]:
    response = turn.get("dispatch_response")
    if isinstance(response, dict):
        run_id = str(response.get("run_id", "")).strip()
        if run_id:
            return [run_id]
    return []


def _safe_memory_entries(ctx: Any) -> list[dict[str, Any]]:
    try:
        rows = list_memory_entries(ctx, layer="episodic")
    except OSError:
        return []
    output = []
    for row in reversed(rows[-20:]):
        content = row.get("content", {}) if isinstance(row.get("content"), dict) else {}
        turn = content.get("turn", {}) if isinstance(content.get("turn"), dict) else {}
        reply = str(turn.get("reply", "")).strip()
        if _is_transient_operator_health_reply(reply) or _is_low_value_operator_reply(reply):
            continue
        output.append(
            {
                "memory_id": str(row.get("memory_id", "")).strip(),
                "created_at_utc": str(row.get("created_at_utc", "")).strip(),
                "memory_type": str(row.get("memory_type", "")).strip(),
                "intent": str(turn.get("intent", "")).strip() or None,
                "user_message": str(turn.get("user_message", "")).strip() or None,
                "reply": reply or None,
            }
        )
    return output


def _is_transient_operator_health_reply(reply: str) -> bool:
    normalized = str(reply or "").replace(" ", "")
    if not normalized:
        return False
    transient_markers = (
        "总管暂时不可用",
        "LLM总管暂时不可用",
        "切换到了本地规则模式",
        "切换到本地规则模式",
        "operatorbrainunavailable",
        "localrulemode",
    )
    lowered = normalized.lower()
    return any(marker.lower() in lowered for marker in transient_markers)


def _is_low_value_operator_reply(reply: str) -> bool:
    normalized = str(reply or "").replace(" ", "")
    if not normalized:
        return False
    lowered = normalized.lower()
    low_value_markers = (
        "您想做什么",
        "你想做什么",
        "请用文字描述您的需求",
        "请用文字描述你的需求",
        "whatdoyouwant",
    )
    return any(marker.lower() in lowered for marker in low_value_markers)


def _recent_runs(performance_entries: list[dict[str, Any]], workflows: list[dict[str, Any]], *, limit: int) -> list[dict[str, Any]]:
    workflow_index = {str(row.get("skill_id", "")).strip(): row for row in workflows}
    rows: list[dict[str, Any]] = []
    for entry in performance_entries:
        if not isinstance(entry, dict):
            continue
        run_id = str(entry.get("run_id", "")).strip()
        if not run_id:
            continue
        skill_id = str(entry.get("skill_id", "")).strip()
        workflow = workflow_index.get(skill_id, {})
        rows.append(
            {
                "run_id": run_id,
                "skill_id": skill_id,
                "department": str(workflow.get("department", "")).strip(),
                "phase": str(workflow.get("phase", entry.get("workflow_type", ""))).strip(),
                "completion_state": str(entry.get("completion_state", "")).strip(),
                "review_status": str(entry.get("review_status", "")).strip(),
                "updated_at_utc": str(entry.get("updated_at_utc", "")).strip(),
                "token_usage": float(entry.get("token_usage", 0.0) or 0.0),
            }
        )
    rows.sort(key=lambda row: (row["updated_at_utc"], row["run_id"]), reverse=True)
    return rows[:limit]


def _agent_status(company_cfg: dict[str, Any], performance_entries: list[dict[str, Any]], incidents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    agent_ids: list[str] = []
    for department in company_cfg.get("departments", []):
        if isinstance(department, dict):
            agent_ids.extend(_string_list(department.get("agents")))
    activity: dict[str, dict[str, Any]] = {}
    incident_run_ids = {
        str((row.get("data", {}) if isinstance(row.get("data"), dict) else {}).get("run_id", "")).strip()
        for row in incidents
        if isinstance(row, dict)
    }
    for entry in sorted(
        [row for row in performance_entries if isinstance(row, dict)],
        key=lambda row: str(row.get("updated_at_utc", "")).strip(),
        reverse=True,
    ):
        run_id = str(entry.get("run_id", "")).strip()
        for agent_id in _string_list(entry.get("agent_ids")):
            if agent_id not in activity:
                activity[agent_id] = {
                    "last_run_id": run_id or None,
                    "last_seen_at_utc": str(entry.get("updated_at_utc", "")).strip() or None,
                    "state": "blocked" if run_id in incident_run_ids else str(entry.get("completion_state", "recent")).strip() or "recent",
                }
    return [
        {
            "agent_id": agent_id,
            "state": activity.get(agent_id, {}).get("state", "idle"),
            "last_run_id": activity.get(agent_id, {}).get("last_run_id"),
            "last_seen_at_utc": activity.get(agent_id, {}).get("last_seen_at_utc"),
        }
        for agent_id in sorted(set(agent_ids))
    ]


def _budget_status(budgets: list[dict[str, Any]]) -> dict[str, Any]:
    resources = []
    blocking = 0
    for row in budgets:
        if not isinstance(row, dict) or str(row.get("scope", "")).strip() != "company":
            continue
        state = str(row.get("state", "")).strip()
        if state in {"gated", "stopped"}:
            blocking += 1
        resources.append(
            {
                "resource_type": str(row.get("resource_type", "")).strip(),
                "state": state,
                "current_usage": float(row.get("current_usage", 0.0) or 0.0),
                "limit": float(row.get("limit", 0.0) or 0.0),
            }
        )
    return {"blocking_count": blocking, "resources": resources}


def _clarifying_questions(message: str) -> list[str]:
    questions: list[str] = []
    if any(term in message for term in ("完整", "商业级", "上线", "发布")):
        questions.append("这次阶段验收按 MVP、vertical slice，还是完整产品发布标准？")
    if any(term in message.lower() for term in ("cost", "budget", "token", "长期", "长程")):
        questions.append("是否允许总管在预算接近阈值时自动降级模型或暂停请示？")
    return questions[:2]


def _string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None:
        return []
    text = str(value).strip()
    return [text] if text else []


def _choice_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    choices: list[dict[str, Any]] = []
    for row in value:
        if isinstance(row, dict):
            label = str(row.get("label", "")).strip()
            choice_value = str(row.get("value", label)).strip()
            if not label and choice_value:
                label = choice_value
            if not label:
                continue
            choices.append(
                {
                    "label": label,
                    "value": choice_value or label,
                    "recommended": bool(row.get("recommended", False)),
                }
            )
        else:
            label = str(row).strip()
            if label:
                choices.append({"label": label, "value": label, "recommended": False})
    return choices[:6]


def _bool_value(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _int_value(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float_value(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


__all__ = [
    "operator_chat",
    "operator_status",
    "list_company_instances",
]
