from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

from .anthropic_client import AnthropicMessagesClient
from .code_tool_executor import CodeToolExecutor, extract_code_actions
from .code_tool_policy import AgentCodeToolAccess, agent_code_tool_access, is_review_profile
from .collaboration_kernel import (
    KernelContext,
    load_or_init_kernel,
    plan_agent_turn,
    record_agent_turn_usage,
    record_dispatch,
    record_execution,
    record_execution_failure,
)
from .ollama_client import OllamaMessagesClient
from .openai_compatible_client import OpenAICompatibleMessagesClient
from .llm_gateway import active_llm_provider, chat_completion, create_messages_client, resolve_chat_model
from .runtime_layout import RuntimeLayout, repo_runtime_layout
from .tool_broker import ToolBrokerBlockedError, broker_tooling_turn


ProgressCallback = Callable[[dict[str, Any]], None]
MAX_CODE_TOOL_ITERATIONS = 4


SOURCE_ROLE_DISPLAY_NAMES = {
    "game-lead": "游戏负责人",
    "game-producer": "制作人",
    "game-design-analyst": "设计分析",
    "game-systems-architect": "系统架构",
    "gameplay-programmer": "玩法程序",
    "game-content-designer": "内容设计",
    "game-economy-designer": "经济设计",
    "game-qa-lead": "QA",
    "game-telemetry-analyst": "埋点分析",
    "operations-producer": "运营制作",
    "ceo": "CEO",
    "finance-lead": "金融负责人",
    "portfolio-manager": "组合经理",
    "risk-controller": "风控",
    "compliance-officer": "合规",
    "macro-researcher": "宏观研究",
    "quant-analyst": "量化分析",
    "execution-trader": "交易执行",
    "drama-lead": "影视负责人",
    "drama-showrunner": "总编剧",
    "story-architect": "故事架构",
    "scriptwriter": "编剧",
    "dialogue-editor": "对白编辑",
    "episode-director": "导演",
    "post-production-editor": "后期",
    "audience-analyst": "受众分析",
    "growth-editor": "增长编辑",
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _load_markdown_resource(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    return _parse_markdown_resource(text)


def _parse_markdown_resource(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        return {}, text.strip()
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text.strip()
    frontmatter = text[4:end]
    body = text[end + 5 :]
    data = yaml.safe_load(frontmatter) or {}
    if not isinstance(data, dict):
        data = {}
    return data, body.strip()


def _estimate_prompt_tokens(*texts: str) -> int:
    total_chars = sum(len(text) for text in texts if text)
    return max(total_chars // 4, 1)


def _display_name_from_identifier(identifier: str) -> str:
    clean = str(identifier).strip().replace("_", "-")
    if not clean:
        return "Agent"
    parts = [part for part in clean.split("-") if part]
    if len(parts) >= 2:
        parts = parts[-2:]
    return " ".join(part.capitalize() for part in parts)


def _role_display_name(agent_id: str, agent_meta: dict[str, Any], agent_body: str) -> str:
    source_role_id = str(agent_meta.get("source_role_id", "")).strip().lower()
    if source_role_id in SOURCE_ROLE_DISPLAY_NAMES:
        return SOURCE_ROLE_DISPLAY_NAMES[source_role_id]
    for raw_line in agent_body.splitlines():
        line = raw_line.strip()
        if not line.lower().startswith("role:"):
            continue
        role_text = line.split(":", 1)[1].strip()
        if role_text:
            return role_text
    return _display_name_from_identifier(agent_id)


def _group_chat_dir(layout: RuntimeLayout) -> Path:
    return layout.transcript_dir.parent / "group-chat-recaps"


def _normalize_heading(text: str) -> str:
    clean = text.strip().strip("#").strip().strip("*").strip()
    clean = clean.rstrip(":：").strip()
    return re.sub(r"\s+", " ", clean).lower()


def _section_key(line: str) -> str | None:
    normalized = _normalize_heading(line)
    mapping = {
        "summary": {"summary", "概述", "总结"},
        "decisions": {"decisions", "决策"},
        "action_items": {"action items", "actions", "行动项", "待办"},
        "risks": {"risks", "风险"},
        "handoff_notes": {"handoff notes", "handoff", "交接", "交接说明"},
        "acceptance_evidence": {"acceptance evidence", "evidence", "验收证据", "证据"},
    }
    for key, aliases in mapping.items():
        if normalized in aliases:
            return key
    return None


def _parse_output_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = "body"
    for raw_line in text.splitlines():
        key = _section_key(raw_line)
        if key is not None:
            current = key
            sections.setdefault(current, [])
            continue
        line = raw_line.strip()
        if not line:
            continue
        sections.setdefault(current, []).append(line)
    return sections


def _trim_chat_line(text: str, limit: int = 120) -> str:
    clean = " ".join(str(text).strip().split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _first_meaningful_line(lines: list[str]) -> str | None:
    for line in lines:
        clean = str(line).strip()
        if not clean:
            continue
        if clean.startswith("|") and clean.endswith("|"):
            continue
        return clean.lstrip("-*0123456789. ").strip() or clean
    return None


def _turn_chat_lines(turn: "AgentTurn", *, next_display_name: str | None) -> list[str]:
    if not turn.output_text.strip():
        lines = ["这轮没有返回正文，当前只记录到流程推进，建议复核这一跳的模型输出。"]
        if next_display_name:
            lines.append(f"先交给 {next_display_name} 按现有 objective 继续兜底推进。")
        return lines
    sections = _parse_output_sections(turn.output_text)
    summary = (
        _first_meaningful_line(sections.get("summary", []))
        or _first_meaningful_line(sections.get("body", []))
        or _first_meaningful_line(sections.get("decisions", []))
        or _first_meaningful_line(sections.get("action_items", []))
        or "本轮已推进，但正文不够稳定，建议结合 transcript 查看全量内容。"
    )
    lines = [_trim_chat_line(summary)]
    handoff = _first_meaningful_line(sections.get("handoff_notes", []))
    action = _first_meaningful_line(sections.get("action_items", []))
    risk = _first_meaningful_line(sections.get("risks", []))
    if handoff:
        lines.append(f"交接：{_trim_chat_line(handoff)}")
    elif action:
        lines.append(f"动作：{_trim_chat_line(action)}")
    if risk:
        lines.append(f"风险：{_trim_chat_line(risk)}")
    if next_display_name:
        lines.append(f"@{next_display_name} 你按这条继续往下接。")
    return lines


def _workflow_group_chat_report(
    *,
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    skill_cfg: dict[str, Any],
    objective: str,
    run_id: str,
    department: str,
    turns: list["AgentTurn"],
) -> Path:
    report_dir = _group_chat_dir(layout)
    report_dir.mkdir(parents=True, exist_ok=True)
    report_file = report_dir / f"{run_id}.md"
    company = company_cfg.get("company", {})
    company_name = str(company.get("name", "")).strip() or "OpenTower"
    phase = str(skill_cfg.get("phase", "")).strip() or "-"
    summary = str(skill_cfg.get("summary", "")).strip() or str(skill_cfg.get("id", "")).strip()
    display_chain = " -> ".join(turn.display_name for turn in turns) or "-"
    escalation = ", ".join(str(item).strip() for item in skill_cfg.get("escalation_path", []) if str(item).strip()) or "-"
    lines = [
        f"# 工作群纪要 {run_id}",
        "",
        f"- generated_at_utc: {_utc_now().isoformat()}",
        f"- company: {company_name}",
        f"- department: {department}",
        f"- skill: {skill_cfg.get('id')}",
        f"- phase: {phase}",
        f"- summary: {summary}",
        f"- flow: {display_chain}",
        f"- escalation: {escalation}",
        "",
        f"群名：`{company_name}｜{summary} 工作群`",
        "",
        "## 流向速览",
        "",
        f"`{display_chain}`",
        "",
        "## 群聊纪要",
        "",
        "`[09:00] 系统`",
        f"本次任务已创建，当前阶段是 `{phase}`。",
        f"目标：{objective}",
        "",
        "`[09:01] 系统`",
        f"这次 handoff 顺序是：{display_chain}。",
        f"如果中途卡住，升级路径按：{escalation} 处理。",
        "",
    ]
    for index, turn in enumerate(turns, start=1):
        next_display_name = turns[index].display_name if index < len(turns) else None
        lines.append(f"`[09:{index + 1:02d}] {turn.display_name}`")
        lines.extend(_turn_chat_lines(turn, next_display_name=next_display_name))
        lines.append("")
    required_artifacts = ", ".join(_string_list(skill_cfg.get("stage_required_artifacts"))) or "-"
    lines.extend(
        [
            "`[09:59] 系统`",
            "本轮流程已收口。",
            f"要求沉淀的证据：{required_artifacts}",
            "如果需要复核细节，请继续查看同 run 的 transcript、session-log 和 final output。",
            "",
        ]
    )
    report_file.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return report_file


def _definition_path(
    *,
    repo_root: Path,
    company_root: Path | None,
    kind: str,
    identifier: str,
) -> Path:
    if company_root is not None:
        generated_root = company_root / "generated"
        if kind == "skill":
            candidate = generated_root / "skills" / identifier / "SKILL.md"
        else:
            candidate = generated_root / "agents" / f"{identifier}.md"
        if candidate.exists():
            return candidate
    if kind == "skill":
        return repo_root / "agent_runtime" / "skills" / identifier / "SKILL.md"
    return repo_root / "agent_runtime" / "agents" / f"{identifier}.md"


def _generated_definition_body(
    *,
    blueprint: dict[str, Any] | None,
    kind: str,
    identifier: str,
) -> str | None:
    if not isinstance(blueprint, dict):
        return None
    generated = blueprint.get("generated_definitions", {})
    if not isinstance(generated, dict):
        return None
    collection_key = "skills" if kind == "skill" else "agents"
    identifier_key = "skill_id" if kind == "skill" else "agent_id"
    rows = generated.get(collection_key, [])
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get(identifier_key, "")).strip() != identifier:
            continue
        body = str(row.get("body", "")).strip()
        if body:
            return body
    return None


def _load_definition_resource(
    *,
    repo_root: Path,
    company_root: Path | None,
    blueprint: dict[str, Any] | None,
    kind: str,
    identifier: str,
) -> tuple[dict[str, Any], str]:
    generated_body = _generated_definition_body(
        blueprint=blueprint,
        kind=kind,
        identifier=identifier,
    )
    if generated_body is not None:
        return _parse_markdown_resource(generated_body)
    return _load_markdown_resource(
        _definition_path(
            repo_root=repo_root,
            company_root=company_root,
            kind=kind,
            identifier=identifier,
        )
    )


def _resolve_model(agent_meta: dict[str, Any], provider: str | None = None) -> str:
    return resolve_chat_model(
        provider=provider,
        agent_meta=agent_meta,
        allow_agent_model=provider is not None,
    )


def _default_messages_client() -> Any:
    return create_messages_client(
        client_factories={
            "anthropic": AnthropicMessagesClient,
            "ollama": OllamaMessagesClient,
            "openai-compatible": OpenAICompatibleMessagesClient,
        }
    )


def _emit_progress(progress_callback: ProgressCallback | None, payload: dict[str, Any]) -> None:
    if progress_callback is None:
        return
    try:
        progress_callback(payload)
    except Exception:
        return


def _write_execution_log_snapshot(
    *,
    layout: RuntimeLayout,
    run_id: str,
    execution_payload: dict[str, Any],
) -> None:
    log_file = layout.log_file(run_id)
    if not log_file.exists():
        return
    payload = json.loads(log_file.read_text(encoding="utf-8"))
    current_execution = payload.get("execution", {})
    if not isinstance(current_execution, dict):
        current_execution = {}
    current_execution.update(execution_payload)
    payload["execution"] = current_execution
    log_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _derived_cycle_id(*, department: str, skill_cfg: dict[str, Any], run_id: str) -> str:
    loop_id = str(skill_cfg.get("loop_id", "")).strip()
    stage_id = str(skill_cfg.get("stage_id", skill_cfg.get("phase", ""))).strip()
    if loop_id:
        return f"{loop_id}:{stage_id}:{run_id}"
    return f"{department}:{stage_id or str(skill_cfg.get('phase', '')).strip()}:{run_id}"


def _ensure_dispatch_seed(
    *,
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    skill_cfg: dict[str, Any],
    department: str,
    objective: str,
    run_id: str,
    ctx: KernelContext,
) -> None:
    run_view = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))
    records = run_view.get("records", {}) if isinstance(run_view, dict) else {}
    if isinstance(records, dict) and isinstance(records.get(f"run-{run_id}"), dict):
        return
    log_file = layout.log_file(run_id)
    if not log_file.exists():
        payload = {
            "run_id": run_id,
            "timestamp_utc": _utc_now().isoformat(),
            "department": department,
            "skill_id": skill_cfg.get("id"),
            "skill_command": skill_cfg.get("command"),
            "phase": skill_cfg.get("phase"),
            "objective": objective,
            "assigned_agents": skill_cfg.get("default_agents", []),
            "handoff_chain": skill_cfg.get("handoff_chain", []),
            "escalation_path": skill_cfg.get("escalation_path", []),
            "acceptance_checks": skill_cfg.get("acceptance_checks", []),
            "expected_output": skill_cfg.get("output", []),
            "selected_family": skill_cfg.get("selected_family"),
            "operating_loops": skill_cfg.get("operating_loops", []),
            "loop_id": skill_cfg.get("loop_id"),
            "stage_id": skill_cfg.get("stage_id", skill_cfg.get("phase")),
            "cycle_id": _derived_cycle_id(department=department, skill_cfg=skill_cfg, run_id=run_id),
            "stage_required_artifacts": _string_list(skill_cfg.get("stage_required_artifacts")),
            "stage_required_reviews": _string_list(skill_cfg.get("stage_required_reviews")),
            "runtime_context": layout.describe(),
        }
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    record_dispatch(
        layout=layout,
        company_cfg=company_cfg,
        department=department,
        skill_cfg=skill_cfg,
        run_id=run_id,
        objective=objective,
        log_file=log_file,
        cycle_id=_derived_cycle_id(department=department, skill_cfg=skill_cfg, run_id=run_id),
        ctx=ctx,
    )


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _compact_tool_runtime_context(*, company_cfg: dict[str, Any], skill_cfg: dict[str, Any]) -> str:
    tooling = company_cfg.get("tooling", {})
    if not isinstance(tooling, dict):
        return "Tool runtime metadata:\nNo materialized tool definitions loaded."
    definitions = tooling.get("tool_definitions", [])
    if not isinstance(definitions, list) or not definitions:
        return "Tool runtime metadata:\nNo materialized tool definitions loaded."
    selected_family = str(skill_cfg.get("selected_family", "")).strip()
    lines = ["Tool runtime metadata:"]
    matched = 0
    for definition in definitions:
        if not isinstance(definition, dict):
            continue
        catalog = definition.get("catalog", {})
        binding = definition.get("binding", {})
        readiness = definition.get("readiness", {})
        if not isinstance(catalog, dict):
            continue
        row_family = str(catalog.get("selected_family", "")).strip()
        if selected_family and row_family and row_family != selected_family:
            continue
        tool_id = str(definition.get("tool_id", catalog.get("id", ""))).strip()
        if not tool_id:
            continue
        matched += 1
        capabilities = ", ".join(_string_list(catalog.get("capabilities"))) or "-"
        missing_requirements = ", ".join(
            _string_list(readiness.get("missing_requirements", catalog.get("missing_requirements")))
        ) or "none"
        lines.extend(
            [
                f"- {tool_id}: kind={catalog.get('kind', '-')}, readiness={readiness.get('status', catalog.get('readiness', '-'))}, binding_state={binding.get('binding_state', '-')}",
                f"  strategy={catalog.get('strategy', '-')}, source_type={catalog.get('source_type', '-')}, binding_target={binding.get('binding_target', '-')}",
                f"  capabilities={capabilities}",
                f"  missing_requirements={missing_requirements}",
            ]
        )
    if matched == 0:
        return "Tool runtime metadata:\nNo materialized tool definitions matched this workflow family."
    return "\n".join(lines)


def _compact_skill_context(skill_cfg: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"skill_id: {skill_cfg.get('id', '-')}",
            f"department: {skill_cfg.get('department', '-')}",
            f"phase: {skill_cfg.get('phase', '-')}",
            f"selected_family: {skill_cfg.get('selected_family', '-')}",
            f"loop_id: {skill_cfg.get('loop_id', '-')}",
            f"stage_id: {skill_cfg.get('stage_id', skill_cfg.get('phase', '-'))}",
            f"summary: {skill_cfg.get('summary', '-')}",
            f"handoff_chain: {', '.join(skill_cfg.get('handoff_chain', []))}",
            f"escalation_path: {', '.join(skill_cfg.get('escalation_path', []))}",
            f"stage_required_artifacts: {', '.join(_string_list(skill_cfg.get('stage_required_artifacts')))}",
            f"stage_required_reviews: {', '.join(_string_list(skill_cfg.get('stage_required_reviews')))}",
            f"acceptance_checks: {', '.join(skill_cfg.get('acceptance_checks', []))}",
            f"expected_output: {', '.join(skill_cfg.get('output', []))}",
        ]
    )


def _code_tool_protocol_context() -> str:
    return "\n".join(
        [
            "Code tool protocol:",
            "- If concrete repository work is required, request tools with exactly one fenced block named opentower-actions.",
            "- The block must contain JSON: {\"actions\":[{\"tool\":\"read_file\",\"path\":\"...\"}]}",
            "- Supported tools: list_files, read_file, grep, write_file, replace_text, apply_patch, run_command, git_status, git_diff.",
            "- Prefer replace_text or apply_patch over full-file rewrites for existing files.",
            "- Use grep for repository search; run_command is limited to validation/build/git status commands.",
            "- Never claim a file was created, modified, validated, or reviewed unless the corresponding tool observation succeeded.",
            "- After tool observations are returned, continue with more actions if needed; otherwise provide the final response without an opentower-actions block.",
        ]
    )


def _code_review_protocol_context(access: AgentCodeToolAccess) -> str:
    if not is_review_profile(access):
        return "Code review protocol:\n- This agent is not the primary code reviewer for the current turn."
    return "\n".join(
        [
            "Code review protocol:",
            "- Inspect git_diff/git_status and relevant files before approving code work when changes are present.",
            "- Review implementation correctness, regression risk, tests, maintainability, and scope control.",
            "- Use severity labels P0, P1, P2, P3 for findings.",
            "- Required final sections: Code Review Verdict, Findings, Validation Evidence, Required Changes.",
            "- Do not modify files during review; request changes through findings unless explicitly assigned implementer access.",
        ]
    )


def _format_previous_turns(turns: list["AgentTurn"]) -> str:
    if not turns:
        return "No prior handoff yet."
    sections: list[str] = []
    for turn in turns:
        sections.append(
            "\n".join(
                [
                    f"Agent: {turn.agent_id}",
                    f"Model: {turn.model}",
                    "Output:",
                    turn.output_text.strip() or "(empty)",
                    "Tool evidence:",
                    *(_summarize_tool_iterations(turn.tool_iterations) or ["- none"]),
                ]
            )
        )
    return "\n\n".join(sections)


def _system_prompt(
    *,
    company_cfg: dict[str, Any],
    agent_id: str,
    agent_meta: dict[str, Any],
    agent_body: str,
    skill_cfg: dict[str, Any],
    skill_meta: dict[str, Any],
    skill_body: str,
    code_tool_access: AgentCodeToolAccess,
) -> str:
    company = company_cfg.get("company", {})
    return "\n\n".join(
        [
            f"You are agent '{agent_id}' inside OpenTower.",
            f"Company: {company.get('name', 'OpenTower')}",
            f"Mission: {company.get('mission', '-')}",
            "You are participating in a real multi-agent business workflow. "
            "Produce concrete, execution-ready output rather than roleplay.",
            "Use explicit sections titled: Summary, Decisions, Action Items, Risks, Handoff Notes, Acceptance Evidence.",
            "When assumptions are required, state them clearly.",
            "Do not describe yourself as an AI assistant. Act as the assigned role.",
            f"Agent metadata:\n{json.dumps(agent_meta, ensure_ascii=False, indent=2)}",
            f"Agent definition:\n{agent_body}",
            f"Skill metadata:\n{json.dumps(skill_meta, ensure_ascii=False, indent=2)}",
            f"Skill definition:\n{skill_body}",
            _compact_tool_runtime_context(company_cfg=company_cfg, skill_cfg=skill_cfg),
            code_tool_access.as_prompt_block(),
            _code_tool_protocol_context(),
            _code_review_protocol_context(code_tool_access),
        ]
    )


def _user_prompt(
    *,
    objective: str,
    department: str,
    skill_cfg: dict[str, Any],
    turns: list["AgentTurn"],
    current_agent: str,
    turn_index: int,
    total_turns: int,
    tool_prompt_context: str | None = None,
) -> str:
    sections = [
        f"Department: {department}",
        f"Objective: {objective}",
        f"Current handoff position: {turn_index}/{total_turns}",
        f"Current agent: {current_agent}",
        "Workflow metadata:",
        _compact_skill_context(skill_cfg),
    ]
    if tool_prompt_context:
        sections.extend(
            [
                "Tool broker resolution:",
                tool_prompt_context,
            ]
        )
    sections.extend(
        [
            "Previous handoff outputs:",
            _format_previous_turns(turns),
            "Instructions:",
            "1. Advance the objective from this role's perspective.",
            "2. Keep the response operational and specific.",
            "3. Leave clear handoff notes for the next role in the chain.",
            "4. Include explicit acceptance evidence against the listed checks.",
        ]
    )
    return "\n\n".join(sections)


@dataclass
class AgentTurn:
    agent_id: str
    display_name: str
    source_role_id: str | None
    model: str
    response_id: str
    stop_reason: str | None
    usage: dict[str, Any]
    output_text: str
    tool_iterations: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class WorkflowExecutionResult:
    transcript_file: Path
    final_output_file: Path
    group_chat_file: Path
    turns: list[AgentTurn]
    final_output: str


def _aggregate_usage(usages: list[dict[str, Any]]) -> dict[str, Any]:
    aggregated: dict[str, Any] = {}
    for usage in usages:
        if not isinstance(usage, dict):
            continue
        for key, value in usage.items():
            if isinstance(value, (int, float)):
                aggregated[key] = int(aggregated.get(key, 0) or 0) + int(value)
            elif key not in aggregated:
                aggregated[key] = value
    return aggregated


def _safe_action_payload(action: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in action.items():
        if key in {"content", "patch", "old", "new"}:
            safe[f"{key}_chars"] = len(str(value or ""))
        else:
            safe[key] = value
    return safe


def _tool_result_preview(result: dict[str, Any]) -> str:
    data = result.get("data", {}) if isinstance(result.get("data"), dict) else {}
    parts = [str(result.get("summary", "")).strip()]
    stdout = str(data.get("stdout", "")).strip()
    stderr = str(data.get("stderr", "")).strip()
    if stdout:
        parts.append(f"stdout:\n{stdout[:1200]}")
    if stderr:
        parts.append(f"stderr:\n{stderr[:1200]}")
    return "\n\n".join(part for part in parts if part).strip()


def _tool_event_payload(
    *,
    base: dict[str, Any],
    iteration: int,
    action_index: int,
    action: dict[str, Any],
    result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = result.get("data", {}) if isinstance(result, dict) and isinstance(result.get("data"), dict) else {}
    payload = {
        **base,
        "tool_iteration": iteration,
        "action_index": action_index,
        "tool_name": str(action.get("tool", "")).strip(),
        "tool_action": _safe_action_payload(action),
        "path": action.get("path") or data.get("path"),
        "command": data.get("command") or action.get("command"),
        "changed_files": data.get("changed_files"),
        "returncode": data.get("returncode"),
    }
    if result is not None:
        payload.update(
            {
                "tool_status": result.get("status"),
                "tool_summary": result.get("summary"),
                "duration_ms": result.get("duration_ms"),
                "output_text": _tool_result_preview(result),
            }
        )
    return payload


def _tool_followup_prompt(
    *,
    original_prompt: str,
    agent_output: str,
    results: list[dict[str, Any]],
    iteration: int,
) -> str:
    observations = [
        {
            "tool": result.get("tool"),
            "status": result.get("status"),
            "summary": result.get("summary"),
            "data": result.get("data"),
        }
        for result in results
    ]
    return "\n\n".join(
        [
            original_prompt,
            f"Code tool iteration {iteration} output:",
            agent_output.strip(),
            "Code tool observations:",
            json.dumps(observations, ensure_ascii=False, indent=2),
            "Continue from these observations. If more repository work is needed, emit another opentower-actions block. If done, provide the final response without any tool action block.",
        ]
    )


def _summarize_tool_iterations(tool_iterations: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for iteration in tool_iterations:
        index = int(iteration.get("iteration", 0) or 0)
        results = iteration.get("results", [])
        if not isinstance(results, list):
            continue
        for result in results:
            if not isinstance(result, dict):
                continue
            lines.append(f"- iteration {index}: {result.get('tool')} => {result.get('status')} ({result.get('summary')})")
    return lines


def _final_output_with_evidence_guard(turns: list[AgentTurn]) -> str:
    final_output = turns[-1].output_text if turns else ""
    if not final_output.strip():
        return final_output
    if not _contains_file_materialization_claim(final_output):
        return final_output
    if _successful_changed_files(turns):
        return final_output
    warning = (
        "Acceptance Evidence Warning\n\n"
        "- No successful code tool write/patch observation was recorded in this run.\n"
        "- Treat file sections as proposed content, not materialized repository files."
    )
    if "No successful code tool write/patch observation" in final_output:
        return final_output
    return f"{final_output.rstrip()}\n\n{warning}"


def _contains_file_materialization_claim(text: str) -> bool:
    patterns = [
        r"(?im)^#{2,4}\s*file\s*:",
        r"(?im)^file\s*:",
        r"(?i)\b(created|updated|modified|wrote|generated)\s+[`'\"]?[\w./\\-]+\.[A-Za-z0-9]+",
        r"(?i)\b(already exists|exists)\s+at\s+[`'\"]?[\w./\\-]+",
    ]
    return any(re.search(pattern, text) for pattern in patterns)


def _successful_changed_files(turns: list[AgentTurn]) -> list[str]:
    changed: list[str] = []
    for turn in turns:
        for iteration in turn.tool_iterations:
            results = iteration.get("results", [])
            if not isinstance(results, list):
                continue
            for result in results:
                if not isinstance(result, dict) or result.get("status") != "success":
                    continue
                tool = str(result.get("tool", "")).strip()
                if tool not in {"write_file", "replace_text", "apply_patch"}:
                    continue
                data = result.get("data", {}) if isinstance(result.get("data"), dict) else {}
                changed.extend(_string_list(data.get("changed_files")))
    return changed


def execute_workflow(
    *,
    repo_root: Path,
    company_cfg: dict[str, Any],
    skill_cfg: dict[str, Any],
    department: str,
    objective: str,
    run_id: str,
    max_tokens: int = 1400,
    temperature: float = 0.2,
    client: Any | None = None,
    state_root: Path | None = None,
    runtime_layout: RuntimeLayout | None = None,
    kernel_ctx: KernelContext | None = None,
    progress_callback: ProgressCallback | None = None,
) -> WorkflowExecutionResult:
    execution_client = client or _default_messages_client()
    provider_name = str(getattr(execution_client, "provider_name", "")).strip()
    if not provider_name:
        if client is not None:
            provider_name = "anthropic"
        else:
            try:
                provider_name = active_llm_provider()
            except ValueError:
                provider_name = "anthropic"
    layout = runtime_layout or repo_runtime_layout(state_root or repo_root)
    layout.ensure_dirs()
    active_kernel_ctx = kernel_ctx or load_or_init_kernel(layout, company_cfg)
    definition_blueprint = active_kernel_ctx.blueprint
    handoff_chain = list(skill_cfg.get("handoff_chain", []))
    if not handoff_chain:
        handoff_chain = list(skill_cfg.get("default_agents", []))

    turns: list[AgentTurn] = []
    tooling_sessions: list[dict[str, Any]] = []
    _ensure_dispatch_seed(
        layout=layout,
        company_cfg=company_cfg,
        skill_cfg=skill_cfg,
        department=department,
        objective=objective,
        run_id=run_id,
        ctx=active_kernel_ctx,
    )
    skill_meta, skill_body = _load_definition_resource(
        repo_root=repo_root,
        company_root=layout.company_root,
        blueprint=definition_blueprint,
        kind="skill",
        identifier=str(skill_cfg["id"]),
    )
    _emit_progress(
        progress_callback,
        {
            "event": "workflow_started",
            "run_id": run_id,
            "department": department,
            "skill_id": str(skill_cfg.get("id", "")).strip(),
            "phase": str(skill_cfg.get("phase", "")).strip(),
            "stage_id": str(skill_cfg.get("stage_id", skill_cfg.get("phase", ""))).strip(),
            "loop_id": str(skill_cfg.get("loop_id", "")).strip(),
            "provider": provider_name,
            "turn_count": len(handoff_chain),
        },
    )
    current_agent_id: str | None = None
    try:
        for index, agent_id in enumerate(handoff_chain, start=1):
            current_agent_id = agent_id
            try:
                tool_session = broker_tooling_turn(
                    repo_root=repo_root,
                    layout=layout,
                    company_cfg=company_cfg,
                    skill_cfg=skill_cfg,
                    department=department,
                    run_id=run_id,
                    agent_id=agent_id,
                    turn_index=index,
                    total_turns=len(handoff_chain),
                    ctx=active_kernel_ctx,
                )
            except ToolBrokerBlockedError as exc:
                tooling_sessions.append(exc.session)
                _write_execution_log_snapshot(
                    layout=layout,
                    run_id=run_id,
                    execution_payload={
                        "provider": provider_name,
                        "turn_count": len(turns),
                        "planned_turn_count": len(handoff_chain),
                        "blocked_by_tooling": True,
                        "blocked_agent_id": agent_id,
                        "blocked_turn_index": index,
                        "runtime_context": layout.describe(),
                        "turns": [asdict(turn) for turn in turns],
                        "tooling_sessions": tooling_sessions,
                    },
                )
                _emit_progress(
                    progress_callback,
                    {
                        "event": "tooling_blocked",
                        "run_id": run_id,
                        "department": department,
                        "skill_id": str(skill_cfg.get("id", "")).strip(),
                        "phase": str(skill_cfg.get("phase", "")).strip(),
                        "stage_id": str(skill_cfg.get("stage_id", skill_cfg.get("phase", ""))).strip(),
                        "loop_id": str(skill_cfg.get("loop_id", "")).strip(),
                        "provider": provider_name,
                        "turn_index": index,
                        "turn_count": len(handoff_chain),
                        "agent_id": agent_id,
                        "status": str(exc.session.get("status", "")).strip(),
                    },
                )
                raise
            tooling_sessions.append(tool_session)
            _write_execution_log_snapshot(
                layout=layout,
                run_id=run_id,
                execution_payload={
                    "provider": provider_name,
                    "turn_count": len(turns),
                    "planned_turn_count": len(handoff_chain),
                    "runtime_context": layout.describe(),
                    "turns": [asdict(turn) for turn in turns],
                    "tooling_sessions": tooling_sessions,
                },
            )
            _emit_progress(
                progress_callback,
                {
                    "event": "tooling_resolved",
                    "run_id": run_id,
                    "department": department,
                    "skill_id": str(skill_cfg.get("id", "")).strip(),
                    "phase": str(skill_cfg.get("phase", "")).strip(),
                    "stage_id": str(skill_cfg.get("stage_id", skill_cfg.get("phase", ""))).strip(),
                    "loop_id": str(skill_cfg.get("loop_id", "")).strip(),
                    "provider": provider_name,
                    "turn_index": index,
                    "turn_count": len(handoff_chain),
                    "agent_id": agent_id,
                    "status": str(tool_session.get("status", "")).strip(),
                },
            )
            agent_meta, agent_body = _load_definition_resource(
                repo_root=repo_root,
                company_root=layout.company_root,
                blueprint=definition_blueprint,
                kind="agent",
                identifier=agent_id,
            )
            display_name = _role_display_name(agent_id, agent_meta, agent_body)
            code_tool_access = agent_code_tool_access(
                agent_id=agent_id,
                agent_meta=agent_meta,
                agent_body=agent_body,
                skill_cfg=skill_cfg,
            )
            model = _resolve_model(agent_meta, provider=provider_name if client is not None else None)
            system_prompt = _system_prompt(
                company_cfg=company_cfg,
                agent_id=agent_id,
                agent_meta=agent_meta,
                agent_body=agent_body,
                skill_cfg=skill_cfg,
                skill_meta=skill_meta,
                skill_body=skill_body,
                code_tool_access=code_tool_access,
            )
            user_prompt = _user_prompt(
                objective=objective,
                department=department,
                skill_cfg=skill_cfg,
                turns=turns,
                current_agent=agent_id,
                turn_index=index,
                total_turns=len(handoff_chain),
                tool_prompt_context=str(tool_session.get("prompt_context", "")).strip() or None,
            )
            turn_budget = plan_agent_turn(
                layout,
                company_cfg,
                run_id=run_id,
                agent_id=agent_id,
                requested_max_tokens=max_tokens,
                planned_input_tokens=_estimate_prompt_tokens(system_prompt, user_prompt),
                ctx=active_kernel_ctx,
            )
            turn_max_tokens = max_tokens
            if turn_budget["decision"] == "degrade":
                recommended = int(turn_budget.get("recommended_max_tokens") or max_tokens)
                turn_max_tokens = max(1, min(max_tokens, recommended))
            _emit_progress(
                progress_callback,
                {
                    "event": "turn_started",
                    "run_id": run_id,
                    "department": department,
                    "skill_id": str(skill_cfg.get("id", "")).strip(),
                    "phase": str(skill_cfg.get("phase", "")).strip(),
                    "stage_id": str(skill_cfg.get("stage_id", skill_cfg.get("phase", ""))).strip(),
                    "loop_id": str(skill_cfg.get("loop_id", "")).strip(),
                    "provider": provider_name,
                    "turn_index": index,
                    "turn_count": len(handoff_chain),
                    "agent_id": agent_id,
                    "display_name": display_name,
                    "model": model,
                    "code_tool_profile": code_tool_access.profile,
                    "allowed_code_tools": sorted(code_tool_access.allowed_tools),
                },
            )
            code_executor = CodeToolExecutor(workspace_root=repo_root, allowed_tools=code_tool_access.allowed_tools)
            iteration_prompt = user_prompt
            usage_entries: list[dict[str, Any]] = []
            tool_iterations: list[dict[str, Any]] = []
            final_response: Any | None = None
            final_output_text = ""
            for tool_iteration in range(1, MAX_CODE_TOOL_ITERATIONS + 1):
                response = chat_completion(
                    system=system_prompt,
                    user_text=iteration_prompt,
                    provider=provider_name,
                    client=execution_client,
                    model=model,
                    max_tokens=turn_max_tokens,
                    temperature=temperature,
                )
                final_response = response
                usage_entries.append(response.usage)
                record_agent_turn_usage(
                    layout,
                    company_cfg,
                    run_id=run_id,
                    agent_id=agent_id,
                    usage=response.usage,
                    ctx=active_kernel_ctx,
                )
                actions = extract_code_actions(response.text)
                if not actions:
                    final_output_text = response.text
                    break
                action_results: list[dict[str, Any]] = []
                base_tool_event = {
                    "run_id": run_id,
                    "department": department,
                    "skill_id": str(skill_cfg.get("id", "")).strip(),
                    "phase": str(skill_cfg.get("phase", "")).strip(),
                    "stage_id": str(skill_cfg.get("stage_id", skill_cfg.get("phase", ""))).strip(),
                    "loop_id": str(skill_cfg.get("loop_id", "")).strip(),
                    "provider": provider_name,
                    "turn_index": index,
                    "turn_count": len(handoff_chain),
                    "agent_id": agent_id,
                    "display_name": display_name,
                    "model": model,
                    "code_tool_profile": code_tool_access.profile,
                    "allowed_code_tools": sorted(code_tool_access.allowed_tools),
                }
                for action_index, action in enumerate(actions, start=1):
                    _emit_progress(
                        progress_callback,
                        {
                            "event": "tool_action_started",
                            **_tool_event_payload(
                                base=base_tool_event,
                                iteration=tool_iteration,
                                action_index=action_index,
                                action=action,
                            ),
                        },
                    )
                    result = code_executor.execute(action).as_dict()
                    action_results.append(result)
                    _emit_progress(
                        progress_callback,
                        {
                            "event": "tool_action_completed" if result.get("status") == "success" else "tool_action_failed",
                            **_tool_event_payload(
                                base=base_tool_event,
                                iteration=tool_iteration,
                                action_index=action_index,
                                action=action,
                                result=result,
                            ),
                        },
                    )
                tool_iterations.append(
                    {
                        "iteration": tool_iteration,
                        "response_id": response.id,
                        "model": response.model,
                        "usage": response.usage,
                        "actions": [_safe_action_payload(action) for action in actions],
                        "results": action_results,
                    }
                )
                if tool_iteration >= MAX_CODE_TOOL_ITERATIONS:
                    final_output_text = "\n\n".join(
                        [
                            response.text.strip(),
                            "Acceptance Evidence",
                            "Code tool loop stopped after reaching the iteration limit; review recorded tool observations before finalizing.",
                        ]
                    ).strip()
                    break
                iteration_prompt = _tool_followup_prompt(
                    original_prompt=user_prompt,
                    agent_output=response.text,
                    results=action_results,
                    iteration=tool_iteration,
                )
            if final_response is None:
                raise RuntimeError("Agent turn produced no model response.")
            turn_usage = _aggregate_usage(usage_entries)
            turns.append(
                AgentTurn(
                    agent_id=agent_id,
                    display_name=display_name,
                    source_role_id=str(agent_meta.get("source_role_id", "")).strip() or None,
                    model=final_response.model,
                    response_id=final_response.id,
                    stop_reason=final_response.stop_reason,
                    usage=turn_usage,
                    output_text=final_output_text,
                    tool_iterations=tool_iterations,
                )
            )
            _emit_progress(
                progress_callback,
                {
                    "event": "turn_completed",
                    "run_id": run_id,
                    "department": department,
                    "skill_id": str(skill_cfg.get("id", "")).strip(),
                    "phase": str(skill_cfg.get("phase", "")).strip(),
                    "stage_id": str(skill_cfg.get("stage_id", skill_cfg.get("phase", ""))).strip(),
                    "loop_id": str(skill_cfg.get("loop_id", "")).strip(),
                    "provider": provider_name,
                    "turn_index": index,
                    "turn_count": len(handoff_chain),
                    "agent_id": agent_id,
                    "display_name": display_name,
                    "model": final_response.model,
                    "stop_reason": final_response.stop_reason,
                    "usage": turn_usage,
                    "output_text": final_output_text,
                    "code_tool_profile": code_tool_access.profile,
                    "allowed_code_tools": sorted(code_tool_access.allowed_tools),
                },
            )

        transcript_file = layout.transcript_dir / f"{run_id}.md"
        final_output_file = layout.output_dir / f"{run_id}.md"
        group_chat_file = _workflow_group_chat_report(
            layout=layout,
            company_cfg=company_cfg,
            skill_cfg=skill_cfg,
            objective=objective,
            run_id=run_id,
            department=department,
            turns=turns,
        )

        transcript_lines = [
            f"# Workflow Transcript {run_id}",
            "",
            f"- generated_at_utc: {_utc_now().isoformat()}",
            f"- department: {department}",
            f"- skill: {skill_cfg.get('id')}",
            f"- objective: {objective}",
            f"- selected_family: {skill_cfg.get('selected_family', '-')}",
            f"- loop_id: {skill_cfg.get('loop_id', '-')}",
            f"- stage_id: {skill_cfg.get('stage_id', skill_cfg.get('phase', '-'))}",
            f"- runtime_mode: {layout.mode}",
            f"- runtime_root: {layout.root.as_posix()}",
            "",
        ]
        for turn in turns:
            tool_summary_lines = _summarize_tool_iterations(turn.tool_iterations)
            transcript_lines.extend(
                [
                    f"## {turn.agent_id}",
                    "",
                    f"- model: {turn.model}",
                    f"- response_id: {turn.response_id}",
                    f"- stop_reason: {turn.stop_reason}",
                    f"- usage: {json.dumps(turn.usage, ensure_ascii=False)}",
                    f"- code_tool_iterations: {len(turn.tool_iterations)}",
                    "",
                    turn.output_text.strip(),
                    "",
                ]
            )
            if tool_summary_lines:
                transcript_lines.extend(["Tool evidence:", "", *tool_summary_lines, ""])
        transcript_file.write_text("\n".join(transcript_lines).strip() + "\n", encoding="utf-8")

        final_output = _final_output_with_evidence_guard(turns)
        final_output_file.write_text(final_output.strip() + "\n", encoding="utf-8")

        log_file = layout.log_file(run_id)
        if log_file.exists():
            payload = json.loads(log_file.read_text(encoding="utf-8"))
            payload["execution"] = {
                "provider": provider_name,
                "turn_count": len(turns),
                "models": [turn.model for turn in turns],
                "transcript_file": transcript_file.as_posix(),
                "final_output_file": final_output_file.as_posix(),
                "group_chat_file": group_chat_file.as_posix(),
                "selected_family": skill_cfg.get("selected_family"),
                "loop_id": skill_cfg.get("loop_id"),
                "stage_id": skill_cfg.get("stage_id", skill_cfg.get("phase")),
                "stage_required_artifacts": _string_list(skill_cfg.get("stage_required_artifacts")),
                "stage_required_reviews": _string_list(skill_cfg.get("stage_required_reviews")),
                "runtime_context": layout.describe(),
                "turns": [asdict(turn) for turn in turns],
                "tooling_sessions": tooling_sessions,
            }
            log_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        active_file = layout.active_file
        if active_file.exists():
            active_lines = active_file.read_text(encoding="utf-8").rstrip("\n")
            active_lines += (
                "\n"
                f"- transcript_file: {transcript_file.as_posix()}\n"
                f"- final_output_file: {final_output_file.as_posix()}\n"
                f"- group_chat_file: {group_chat_file.as_posix()}\n"
            )
            active_file.write_text(active_lines, encoding="utf-8")

        record_execution(
            layout=layout,
            company_cfg=company_cfg,
            skill_cfg=skill_cfg,
            department=department,
            run_id=run_id,
            transcript_file=transcript_file,
            final_output_file=final_output_file,
            turns=[asdict(turn) for turn in turns],
            tooling_sessions=tooling_sessions,
            ctx=active_kernel_ctx,
        )
        _emit_progress(
            progress_callback,
            {
                "event": "workflow_completed",
                "run_id": run_id,
                "department": department,
                "skill_id": str(skill_cfg.get("id", "")).strip(),
                "phase": str(skill_cfg.get("phase", "")).strip(),
                "stage_id": str(skill_cfg.get("stage_id", skill_cfg.get("phase", ""))).strip(),
                "loop_id": str(skill_cfg.get("loop_id", "")).strip(),
                "provider": provider_name,
                "turn_count": len(turns),
                "transcript_file": transcript_file.as_posix(),
                "final_output_file": final_output_file.as_posix(),
                "group_chat_file": group_chat_file.as_posix(),
            },
        )

        return WorkflowExecutionResult(
            transcript_file=transcript_file,
            final_output_file=final_output_file,
            group_chat_file=group_chat_file,
            turns=turns,
            final_output=final_output,
        )
    except ToolBrokerBlockedError:
        raise
    except Exception:
        failure_actor = current_agent_id or str(skill_cfg.get("department", "")).strip() or department
        try:
            record_execution_failure(
                layout,
                company_cfg,
                run_id=run_id,
                actor=failure_actor,
                error_message=str(sys.exc_info()[1]),
                ctx=active_kernel_ctx,
            )
        except Exception:
            pass
        raise
