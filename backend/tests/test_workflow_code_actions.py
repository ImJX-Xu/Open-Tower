from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from opentower_cli.anthropic_client import AnthropicMessageResponse
from opentower_cli.code_tool_policy import agent_code_tool_access
from opentower_cli.config_loader import load_skills_catalog
from opentower_cli.workflow_executor import execute_workflow

from tests.cli_runtime_helpers import repo_root


def _write_definition(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def test_execute_workflow_runs_code_actions_and_feeds_observations(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "anthropic")
    _write_definition(
        tmp_path / "agent_runtime" / "skills" / "code-task" / "SKILL.md",
        "---\nname: code-task\n---\nImplement a tiny code artifact and verify the result.",
    )
    _write_definition(
        tmp_path / "agent_runtime" / "agents" / "coder.md",
        "---\nsource_role_id: coder\nmodel: claude-sonnet-4\n---\nRole: Coder",
    )
    company_cfg = {
        "company": {"name": "Code Forge", "mission": "Ship validated code"},
        "departments": [{"id": "engineering", "name": "Engineering", "owner": "coder", "agents": ["coder"]}],
    }
    skill_cfg = {
        "id": "code-task",
        "department": "engineering",
        "phase": "implementation",
        "summary": "Code task",
        "default_agents": ["coder"],
        "handoff_chain": ["coder"],
        "escalation_path": [],
        "acceptance_checks": ["file exists"],
        "output": ["diff", "test evidence"],
    }

    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def create_message(
            self,
            *,
            system: str,
            user_text: str,
            model: str | None = None,
            max_tokens: int = 1400,
            temperature: float = 0.2,
        ) -> AnthropicMessageResponse:
            self.calls.append(user_text)
            if len(self.calls) == 1:
                text = (
                    "Summary\n\nNeed to create the file.\n\n"
                    "```opentower-actions\n"
                    + json.dumps(
                        {
                            "actions": [
                                {
                                    "tool": "write_file",
                                    "path": "src/generated_feature.txt",
                                    "content": "feature-ok\n",
                                }
                            ]
                        }
                    )
                    + "\n```"
                )
            else:
                assert "Code tool observations" in user_text
                assert "Created src/generated_feature.txt" in user_text
                text = "Summary\n\nImplemented generated_feature.txt.\n\nAcceptance Evidence\n\nFile write completed."
            return AnthropicMessageResponse(
                id=f"msg-code-{len(self.calls)}",
                model=model or "claude-sonnet-4-20250514",
                text=text,
                stop_reason="end_turn",
                usage={"input_tokens": 10, "output_tokens": 5},
                raw={},
            )

    events: list[dict[str, Any]] = []
    execution = execute_workflow(
        repo_root=tmp_path,
        company_cfg=company_cfg,
        skill_cfg=skill_cfg,
        department="engineering",
        objective="Create a small verified code artifact",
        run_id="run-code-actions",
        client=FakeClient(),
        state_root=tmp_path,
        progress_callback=events.append,
    )

    assert (tmp_path / "src" / "generated_feature.txt").read_text(encoding="utf-8") == "feature-ok\n"
    assert len(execution.turns) == 1
    assert execution.turns[0].usage == {"input_tokens": 20, "output_tokens": 10}
    assert execution.turns[0].tool_iterations[0]["results"][0]["status"] == "success"
    assert [event["event"] for event in events if event["event"].startswith("tool_action_")] == [
        "tool_action_started",
        "tool_action_completed",
    ]
    assert "Implemented generated_feature.txt" in execution.final_output
    assert "Tool evidence:" in execution.transcript_file.read_text(encoding="utf-8")


def test_execute_workflow_warns_on_unverified_file_sections(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "anthropic")
    _write_definition(
        tmp_path / "agent_runtime" / "skills" / "concept-task" / "SKILL.md",
        "---\nname: concept-task\n---\nDraft proposed files, but do not execute tools.",
    )
    _write_definition(
        tmp_path / "agent_runtime" / "agents" / "designer.md",
        "---\nsource_role_id: designer\nmodel: claude-sonnet-4\n---\nRole: Designer",
    )
    company_cfg = {
        "company": {"name": "Concept Forge", "mission": "Avoid fake file evidence"},
        "departments": [{"id": "game", "name": "Game", "owner": "designer", "agents": ["designer"]}],
    }
    skill_cfg = {
        "id": "concept-task",
        "department": "game",
        "phase": "discover",
        "summary": "Concept task",
        "default_agents": ["designer"],
        "handoff_chain": ["designer"],
        "escalation_path": [],
        "acceptance_checks": ["proposal_complete"],
        "output": ["proposal"],
    }

    class FakeClient:
        def create_message(
            self,
            *,
            system: str,
            user_text: str,
            model: str | None = None,
            max_tokens: int = 1400,
            temperature: float = 0.2,
        ) -> AnthropicMessageResponse:
            return AnthropicMessageResponse(
                id="msg-unverified-file-section",
                model=model or "claude-sonnet-4-20250514",
                text="Summary\n\n### File: `plans/pixel-hero.md`\n\nProposed content.",
                stop_reason="end_turn",
                usage={"input_tokens": 5, "output_tokens": 5},
                raw={},
            )

    execution = execute_workflow(
        repo_root=tmp_path,
        company_cfg=company_cfg,
        skill_cfg=skill_cfg,
        department="game",
        objective="Draft a proposed artifact",
        run_id="run-unverified-file-section",
        client=FakeClient(),
        state_root=tmp_path,
    )

    assert not (tmp_path / "plans" / "pixel-hero.md").exists()
    assert "No successful code tool write/patch observation" in execution.final_output
    assert "not materialized repository files" in execution.final_output_file.read_text(encoding="utf-8")


def test_game_code_implementation_skill_is_registered() -> None:
    skills = load_skills_catalog(repo_root())
    skill = next(row for row in skills["skills"] if row["id"] == "game-code-implementation")

    assert skill["phase"] == "build"
    assert skill["handoff_chain"] == ["gameplay-programmer", "game-qa-lead", "game-systems-architect"]
    assert "validation_command_run" in skill["acceptance_checks"]


def test_agent_code_tool_access_maps_roles_to_capabilities() -> None:
    skill_cfg = {"id": "game-code-implementation", "summary": "Implement and review code"}

    implementer = agent_code_tool_access(
        agent_id="gameplay-programmer",
        agent_meta={"source_role_id": "gameplay-programmer"},
        agent_body="Role: Gameplay Programmer",
        skill_cfg=skill_cfg,
    )
    reviewer = agent_code_tool_access(
        agent_id="game-qa-lead",
        agent_meta={"source_role_id": "game-qa-lead"},
        agent_body="Role: QA Lead",
        skill_cfg=skill_cfg,
    )

    assert {"write_file", "replace_text", "apply_patch"}.issubset(implementer.allowed_tools)
    assert "run_command" in reviewer.allowed_tools
    assert "git_diff" in reviewer.allowed_tools
    assert "write_file" not in reviewer.allowed_tools


def test_execute_workflow_prompts_reviewers_with_review_access(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "anthropic")
    _write_definition(
        tmp_path / "agent_runtime" / "skills" / "code-review-task" / "SKILL.md",
        "---\nname: code-review-task\n---\nImplement and review a small change.",
    )
    _write_definition(
        tmp_path / "agent_runtime" / "agents" / "gameplay-programmer.md",
        "---\nsource_role_id: gameplay-programmer\nmodel: claude-sonnet-4\n---\nRole: Gameplay Programmer",
    )
    _write_definition(
        tmp_path / "agent_runtime" / "agents" / "game-qa-lead.md",
        "---\nsource_role_id: game-qa-lead\nmodel: claude-sonnet-4\n---\nRole: QA Lead",
    )
    company_cfg = {
        "company": {"name": "Code Review Forge", "mission": "Ship reviewed code"},
        "departments": [
            {
                "id": "game",
                "name": "Game",
                "owner": "gameplay-programmer",
                "agents": ["gameplay-programmer", "game-qa-lead"],
            }
        ],
    }
    skill_cfg = {
        "id": "code-review-task",
        "department": "game",
        "phase": "build",
        "summary": "Implement and review code",
        "default_agents": ["gameplay-programmer", "game-qa-lead"],
        "handoff_chain": ["gameplay-programmer", "game-qa-lead"],
        "escalation_path": [],
        "acceptance_checks": ["review_complete"],
        "output": ["review_verdict"],
    }

    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        def create_message(
            self,
            *,
            system: str,
            user_text: str,
            model: str | None = None,
            max_tokens: int = 1400,
            temperature: float = 0.2,
        ) -> AnthropicMessageResponse:
            self.calls.append((system, user_text))
            return AnthropicMessageResponse(
                id=f"msg-review-{len(self.calls)}",
                model=model or "claude-sonnet-4-20250514",
                text="Summary\n\nNo repository action requested.\n\nCode Review Verdict\n\napprove",
                stop_reason="end_turn",
                usage={"input_tokens": 5, "output_tokens": 5},
                raw={},
            )

    client = FakeClient()
    execute_workflow(
        repo_root=tmp_path,
        company_cfg=company_cfg,
        skill_cfg=skill_cfg,
        department="game",
        objective="Check role-specific tool prompts",
        run_id="run-code-review-prompts",
        client=client,
        state_root=tmp_path,
    )

    implementer_system = client.calls[0][0]
    reviewer_system = client.calls[1][0]

    assert "profile: implementer" in implementer_system
    assert "apply_patch" in implementer_system
    assert "profile: code_reviewer" in reviewer_system
    assert "Code review protocol:" in reviewer_system
    assert "write_file" not in reviewer_system.split("allowed_code_tools:", 1)[1].splitlines()[0]
