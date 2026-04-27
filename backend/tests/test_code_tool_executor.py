from __future__ import annotations

import sys

from opentower_cli.code_tool_executor import CodeToolExecutor, extract_code_actions


def test_code_tool_executor_blocks_sensitive_and_escaped_paths(tmp_path) -> None:
    executor = CodeToolExecutor(workspace_root=tmp_path)
    (tmp_path / "auth.json").write_text('{"OPENAI_API_KEY":"secret"}', encoding="utf-8")

    sensitive = executor.execute({"tool": "read_file", "path": "auth.json"})
    escaped = executor.execute({"tool": "write_file", "path": "../outside.txt", "content": "bad"})
    env_write = executor.execute({"tool": "write_file", "path": ".env.test", "content": "SECRET=1"})

    assert sensitive.status == "error"
    assert "denied" in sensitive.summary
    assert escaped.status == "error"
    assert "escapes workspace root" in escaped.summary
    assert env_write.status == "error"
    assert "denied" in env_write.summary
    assert not (tmp_path.parent / "outside.txt").exists()


def test_code_tool_executor_writes_replaces_and_reads_file(tmp_path) -> None:
    executor = CodeToolExecutor(workspace_root=tmp_path)

    write = executor.execute({"tool": "write_file", "path": "src/example.py", "content": "VALUE = 1\n"})
    replace = executor.execute(
        {
            "tool": "replace_text",
            "path": "src/example.py",
            "old": "VALUE = 1",
            "new": "VALUE = 2",
            "expected_replacements": 1,
        }
    )
    read = executor.execute({"tool": "read_file", "path": "src/example.py"})

    assert write.status == "success"
    assert replace.status == "success"
    assert read.status == "success"
    assert read.data["lines"][0]["text"] == "VALUE = 2"


def test_code_tool_executor_enforces_agent_allowed_tools(tmp_path) -> None:
    executor = CodeToolExecutor(workspace_root=tmp_path, allowed_tools={"read_file", "git_diff"})

    denied = executor.execute({"tool": "write_file", "path": "src/example.py", "content": "VALUE = 1\n"})

    assert denied.status == "error"
    assert "not allowed for this agent profile" in denied.summary
    assert not (tmp_path / "src" / "example.py").exists()


def test_code_tool_executor_runs_allowlisted_tests(tmp_path) -> None:
    executor = CodeToolExecutor(workspace_root=tmp_path)
    (tmp_path / "test_sample.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8")

    result = executor.execute(
        {
            "tool": "run_command",
            "command": [sys.executable, "-m", "pytest", "-q", "test_sample.py"],
            "timeout_seconds": 30,
        }
    )
    blocked = executor.execute({"tool": "run_command", "command": [sys.executable, "-c", "print('no')"]})
    blocked_rg = executor.execute({"tool": "run_command", "command": ["rg", "secret", "."]})
    blocked_pytest_escape = executor.execute({"tool": "run_command", "command": [sys.executable, "-m", "pytest", "../outside"]})
    blocked_git_output = executor.execute({"tool": "run_command", "command": ["git", "diff", "--output=leak.patch"]})

    assert result.status == "success"
    assert result.data["returncode"] == 0
    assert "1 passed" in result.data["stdout"]
    assert blocked.status == "error"
    assert "not allowed" in blocked.summary
    assert blocked_rg.status == "error"
    assert "not allowed" in blocked_rg.summary
    assert blocked_pytest_escape.status == "error"
    assert "escapes workspace root" in blocked_pytest_escape.summary
    assert blocked_git_output.status == "error"
    assert "not allowed" in blocked_git_output.summary


def test_extract_code_actions_from_protocol_block() -> None:
    actions = extract_code_actions(
        """
```opentower-actions
{"actions":[{"tool":"read_file","path":"README.md"}]}
```
"""
    )

    assert actions == [{"tool": "read_file", "path": "README.md"}]
