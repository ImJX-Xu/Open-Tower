from __future__ import annotations

from dataclasses import dataclass
from typing import Any


READ_CODE_TOOLS = frozenset({"list_files", "read_file", "grep", "git_status", "git_diff"})
REVIEW_CODE_TOOLS = frozenset({*READ_CODE_TOOLS, "run_command"})
WRITE_CODE_TOOLS = frozenset({*REVIEW_CODE_TOOLS, "write_file", "replace_text", "apply_patch"})


@dataclass(frozen=True)
class AgentCodeToolAccess:
    profile: str
    allowed_tools: frozenset[str]
    responsibilities: tuple[str, ...]

    def as_prompt_block(self) -> str:
        return "\n".join(
            [
                "Agent code tool access:",
                f"- profile: {self.profile}",
                f"- allowed_code_tools: {', '.join(sorted(self.allowed_tools)) or 'none'}",
                "- responsibilities:",
                *[f"  - {item}" for item in self.responsibilities],
            ]
        )


def agent_code_tool_access(
    *,
    agent_id: str,
    agent_meta: dict[str, Any],
    agent_body: str,
    skill_cfg: dict[str, Any],
) -> AgentCodeToolAccess:
    text = " ".join(
        [
            str(agent_id),
            str(agent_meta.get("name", "")),
            str(agent_meta.get("source_role_id", "")),
            str(agent_meta.get("description", "")),
            agent_body,
            str(skill_cfg.get("id", "")),
            str(skill_cfg.get("summary", "")),
        ]
    ).lower()

    if _contains_any(text, ("programmer", "developer", "engineer", "coder", "implementer")):
        return AgentCodeToolAccess(
            profile="implementer",
            allowed_tools=WRITE_CODE_TOOLS,
            responsibilities=(
                "Inspect existing code before writing.",
                "Make the smallest safe code/test changes needed for the task.",
                "Run targeted validation before handing off.",
                "Report changed files and validation evidence.",
            ),
        )
    if _contains_any(text, ("qa", "quality", "test", "validator", "reviewer", "review")):
        return AgentCodeToolAccess(
            profile="code_reviewer",
            allowed_tools=REVIEW_CODE_TOOLS,
            responsibilities=(
                "Review the implementation diff and relevant files.",
                "Run or inspect targeted validation commands.",
                "Report findings with severity P0-P3.",
                "Provide a clear verdict: approve, request changes, or blocked.",
            ),
        )
    if _contains_any(text, ("architect", "lead", "owner", "principal")):
        return AgentCodeToolAccess(
            profile="technical_reviewer",
            allowed_tools=REVIEW_CODE_TOOLS,
            responsibilities=(
                "Review architecture, coupling, and maintainability risks.",
                "Inspect diffs and relevant source files.",
                "Run validation only when it materially improves confidence.",
                "Provide a clear verdict and follow-up risks.",
            ),
        )
    return AgentCodeToolAccess(
        profile="reader",
        allowed_tools=READ_CODE_TOOLS,
        responsibilities=(
            "Inspect repository evidence relevant to the role.",
            "Do not modify files.",
            "Escalate implementation or validation needs to a code-capable role.",
        ),
    )


def is_review_profile(access: AgentCodeToolAccess) -> bool:
    return access.profile in {"code_reviewer", "technical_reviewer"}


def _contains_any(text: str, needles: tuple[str, ...]) -> bool:
    return any(needle in text for needle in needles)


__all__ = [
    "AgentCodeToolAccess",
    "READ_CODE_TOOLS",
    "REVIEW_CODE_TOOLS",
    "WRITE_CODE_TOOLS",
    "agent_code_tool_access",
    "is_review_profile",
]
