from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


MAX_FILE_READ_LINES = 400
MAX_LIST_ENTRIES = 200
MAX_GREP_MATCHES = 100
MAX_COMMAND_OUTPUT_CHARS = 12000
MAX_WRITE_CHARS = 400_000
DEFAULT_COMMAND_TIMEOUT_SECONDS = 60
MAX_COMMAND_TIMEOUT_SECONDS = 180

DENIED_PATH_PARTS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
}
DENIED_FILE_NAMES = {
    ".env",
    ".env.local",
    ".env.development",
    ".env.production",
    "auth.json",
}
DENIED_SUFFIXES = {
    ".pem",
    ".key",
    ".p12",
    ".pfx",
}
SHELL_TOKENS = {"&&", "||", ";", "|", ">", ">>", "<", "`"}


class CodeToolError(ValueError):
    pass


@dataclass(frozen=True)
class CodeActionResult:
    tool: str
    status: str
    summary: str
    data: dict[str, Any]
    duration_ms: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "status": self.status,
            "summary": self.summary,
            "duration_ms": self.duration_ms,
            "data": self.data,
        }


def extract_code_actions(text: str) -> list[dict[str, Any]]:
    payload = _extract_actions_payload(text)
    if not isinstance(payload, dict):
        return []
    actions = payload.get("actions", [])
    if not isinstance(actions, list):
        return []
    return [dict(action) for action in actions if isinstance(action, dict)]


def execute_code_actions(
    actions: list[dict[str, Any]],
    *,
    workspace_root: Path,
    default_timeout_seconds: int = DEFAULT_COMMAND_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    executor = CodeToolExecutor(workspace_root=workspace_root, default_timeout_seconds=default_timeout_seconds)
    return [executor.execute(action).as_dict() for action in actions]


class CodeToolExecutor:
    def __init__(
        self,
        *,
        workspace_root: Path,
        default_timeout_seconds: int = DEFAULT_COMMAND_TIMEOUT_SECONDS,
        allowed_tools: set[str] | frozenset[str] | list[str] | tuple[str, ...] | None = None,
    ) -> None:
        self.workspace_root = workspace_root.expanduser().resolve()
        self.default_timeout_seconds = min(max(int(default_timeout_seconds), 1), MAX_COMMAND_TIMEOUT_SECONDS)
        self.allowed_tools = {str(tool).strip() for tool in allowed_tools if str(tool).strip()} if allowed_tools is not None else None

    def execute(self, action: dict[str, Any]) -> CodeActionResult:
        started = time.monotonic()
        tool = str(action.get("tool", "")).strip()
        if not tool:
            raise CodeToolError("Tool action is missing 'tool'.")
        try:
            if self.allowed_tools is not None and tool not in self.allowed_tools:
                raise CodeToolError(f"Tool is not allowed for this agent profile: {tool}")
            data = self._execute(tool=tool, action=action)
            status = str(data.pop("status", "success"))
            summary = str(data.pop("summary", f"{tool} completed."))
        except Exception as exc:
            status = "error"
            summary = str(exc)
            data = {"error": str(exc)}
        duration_ms = int((time.monotonic() - started) * 1000)
        return CodeActionResult(tool=tool, status=status, summary=summary, data=data, duration_ms=duration_ms)

    def _execute(self, *, tool: str, action: dict[str, Any]) -> dict[str, Any]:
        if tool == "list_files":
            return self._list_files(action)
        if tool == "read_file":
            return self._read_file(action)
        if tool == "grep":
            return self._grep(action)
        if tool == "write_file":
            return self._write_file(action)
        if tool == "replace_text":
            return self._replace_text(action)
        if tool == "apply_patch":
            return self._apply_patch(action)
        if tool == "run_command":
            return self._run_command(action)
        if tool == "git_status":
            return self._run_command({"command": ["git", "status", "--short", "--branch"]})
        if tool == "git_diff":
            path = str(action.get("path", "")).strip()
            command = ["git", "diff", "--"] + ([self._relative_display_path(self._resolve_path(path))] if path else [])
            return self._run_command({"command": command})
        raise CodeToolError(f"Unsupported code tool: {tool}")

    def _list_files(self, action: dict[str, Any]) -> dict[str, Any]:
        root = self._resolve_path(str(action.get("path", ".")).strip() or ".")
        pattern = str(action.get("pattern", "*")).strip() or "*"
        recursive = bool(action.get("recursive", False))
        if not root.exists():
            raise CodeToolError(f"Path does not exist: {self._relative_display_path(root)}")
        if root.is_file():
            entries = [root]
        else:
            iterator = root.rglob(pattern) if recursive else root.glob(pattern)
            entries = []
            for path in iterator:
                if self._is_denied_path(path):
                    continue
                entries.append(path)
                if len(entries) >= MAX_LIST_ENTRIES:
                    break
        rows = [
            {
                "path": self._relative_display_path(path),
                "type": "dir" if path.is_dir() else "file",
                "size": path.stat().st_size if path.is_file() else None,
            }
            for path in sorted(entries, key=lambda item: self._relative_display_path(item))
        ]
        return {
            "status": "success",
            "summary": f"Listed {len(rows)} paths under {self._relative_display_path(root)}.",
            "entries": rows,
            "truncated": len(rows) >= MAX_LIST_ENTRIES,
        }

    def _read_file(self, action: dict[str, Any]) -> dict[str, Any]:
        path = self._resolve_path(str(action.get("path", "")).strip())
        if not path.exists() or not path.is_file():
            raise CodeToolError(f"File does not exist: {self._relative_display_path(path)}")
        start_line = max(int(action.get("start_line", 1) or 1), 1)
        max_lines = min(max(int(action.get("max_lines", MAX_FILE_READ_LINES) or MAX_FILE_READ_LINES), 1), MAX_FILE_READ_LINES)
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        selected = lines[start_line - 1 : start_line - 1 + max_lines]
        numbered = [
            {"line": start_line + index, "text": line}
            for index, line in enumerate(selected)
        ]
        return {
            "status": "success",
            "summary": f"Read {len(numbered)} lines from {self._relative_display_path(path)}.",
            "path": self._relative_display_path(path),
            "start_line": start_line,
            "line_count": len(numbered),
            "total_lines": len(lines),
            "lines": numbered,
        }

    def _grep(self, action: dict[str, Any]) -> dict[str, Any]:
        pattern = str(action.get("pattern", "")).strip()
        if not pattern:
            raise CodeToolError("grep requires a non-empty pattern.")
        root = self._resolve_path(str(action.get("path", ".")).strip() or ".")
        flags = 0 if bool(action.get("case_sensitive", False)) else re.IGNORECASE
        try:
            compiled = re.compile(pattern, flags)
        except re.error as exc:
            raise CodeToolError(f"Invalid grep pattern: {exc}") from exc
        paths = [root] if root.is_file() else [path for path in root.rglob("*") if path.is_file() and not self._is_denied_path(path)]
        matches: list[dict[str, Any]] = []
        for path in paths:
            if len(matches) >= MAX_GREP_MATCHES:
                break
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line_number, line in enumerate(lines, start=1):
                if compiled.search(line):
                    matches.append(
                        {
                            "path": self._relative_display_path(path),
                            "line": line_number,
                            "text": line[:500],
                        }
                    )
                    if len(matches) >= MAX_GREP_MATCHES:
                        break
        return {
            "status": "success",
            "summary": f"Found {len(matches)} matches for pattern under {self._relative_display_path(root)}.",
            "matches": matches,
            "truncated": len(matches) >= MAX_GREP_MATCHES,
        }

    def _write_file(self, action: dict[str, Any]) -> dict[str, Any]:
        path = self._resolve_path(str(action.get("path", "")).strip(), for_write=True)
        content = str(action.get("content", ""))
        if len(content) > MAX_WRITE_CHARS:
            raise CodeToolError("write_file content is too large.")
        existed = path.exists()
        if existed and not bool(action.get("overwrite", True)):
            raise CodeToolError(f"Refusing to overwrite existing file: {self._relative_display_path(path)}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {
            "status": "success",
            "summary": f"{'Updated' if existed else 'Created'} {self._relative_display_path(path)}.",
            "path": self._relative_display_path(path),
            "bytes": len(content.encode("utf-8")),
            "changed_files": [self._relative_display_path(path)],
        }

    def _replace_text(self, action: dict[str, Any]) -> dict[str, Any]:
        path = self._resolve_path(str(action.get("path", "")).strip(), for_write=True)
        old = str(action.get("old", ""))
        new = str(action.get("new", ""))
        if not path.exists() or not path.is_file():
            raise CodeToolError(f"File does not exist: {self._relative_display_path(path)}")
        if not old:
            raise CodeToolError("replace_text requires non-empty old text.")
        text = path.read_text(encoding="utf-8")
        count = text.count(old)
        expected = action.get("expected_replacements")
        if expected is not None and count != int(expected):
            raise CodeToolError(f"Expected {expected} replacements but found {count}.")
        if count == 0:
            raise CodeToolError("Text to replace was not found.")
        path.write_text(text.replace(old, new), encoding="utf-8")
        return {
            "status": "success",
            "summary": f"Replaced {count} occurrence(s) in {self._relative_display_path(path)}.",
            "path": self._relative_display_path(path),
            "replacements": count,
            "changed_files": [self._relative_display_path(path)],
        }

    def _apply_patch(self, action: dict[str, Any]) -> dict[str, Any]:
        patch = str(action.get("patch", ""))
        if not patch.strip():
            raise CodeToolError("apply_patch requires a non-empty patch.")
        changed_paths = self._patch_paths(patch)
        if not changed_paths:
            raise CodeToolError("Patch does not declare any changed paths.")
        for path in changed_paths:
            self._resolve_path(path, for_write=True)
        proc = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "-"],
            cwd=self.workspace_root,
            input=patch,
            text=True,
            capture_output=True,
            timeout=30,
        )
        if proc.returncode != 0:
            raise CodeToolError(_trim_output(proc.stderr or proc.stdout or "git apply failed."))
        return {
            "status": "success",
            "summary": f"Applied patch touching {len(changed_paths)} file(s).",
            "changed_files": sorted(changed_paths),
            "stdout": _trim_output(proc.stdout),
            "stderr": _trim_output(proc.stderr),
        }

    def _run_command(self, action: dict[str, Any]) -> dict[str, Any]:
        command = _normalize_command(action.get("command"))
        cwd = self._resolve_path(str(action.get("cwd", ".")).strip() or ".")
        timeout = min(
            max(int(action.get("timeout_seconds", self.default_timeout_seconds) or self.default_timeout_seconds), 1),
            MAX_COMMAND_TIMEOUT_SECONDS,
        )
        self._validate_command(command)
        try:
            proc = subprocess.run(
                command,
                cwd=cwd,
                text=True,
                capture_output=True,
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise CodeToolError(f"Command not found: {command[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise CodeToolError(f"Command timed out after {timeout}s: {' '.join(command)}") from exc
        stdout = _trim_output(proc.stdout)
        stderr = _trim_output(proc.stderr)
        return {
            "status": "success" if proc.returncode == 0 else "error",
            "summary": f"Command exited with code {proc.returncode}: {' '.join(command)}",
            "command": command,
            "cwd": self._relative_display_path(cwd),
            "returncode": proc.returncode,
            "stdout": stdout,
            "stderr": stderr,
        }

    def _resolve_path(self, raw_path: str, *, for_write: bool = False) -> Path:
        if not raw_path:
            raise CodeToolError("Path is required.")
        candidate = Path(raw_path)
        if not candidate.is_absolute():
            candidate = self.workspace_root / raw_path
        resolved = candidate.expanduser().resolve()
        if not _is_relative_to(resolved, self.workspace_root):
            raise CodeToolError(f"Path escapes workspace root: {raw_path}")
        if self._is_denied_path(resolved):
            raise CodeToolError(f"Path is denied by code tool policy: {self._relative_display_path(resolved)}")
        if for_write and resolved.name.lower() in DENIED_FILE_NAMES:
            raise CodeToolError(f"Refusing to write sensitive file: {self._relative_display_path(resolved)}")
        return resolved

    def _is_denied_path(self, path: Path) -> bool:
        try:
            relative = path.resolve().relative_to(self.workspace_root)
        except ValueError:
            return True
        parts = [part.lower() for part in relative.parts]
        if any(part in DENIED_PATH_PARTS for part in parts):
            return True
        if path.name.lower() in DENIED_FILE_NAMES or path.name.lower().startswith(".env"):
            return True
        if path.suffix.lower() in DENIED_SUFFIXES:
            return True
        return False

    def _relative_display_path(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.workspace_root).as_posix()
        except ValueError:
            return path.as_posix()

    def _patch_paths(self, patch: str) -> list[str]:
        paths: set[str] = set()
        for line in patch.splitlines():
            if line.startswith("diff --git "):
                parts = line.split()
                for token in parts[2:4]:
                    normalized = _normalize_patch_path(token)
                    if normalized:
                        paths.add(normalized)
            elif line.startswith("+++ ") or line.startswith("--- "):
                normalized = _normalize_patch_path(line[4:].split("\t", 1)[0].strip())
                if normalized:
                    paths.add(normalized)
        return sorted(paths)

    def _validate_command(self, command: list[str]) -> None:
        if not command:
            raise CodeToolError("run_command requires a command.")
        if any(part in SHELL_TOKENS for part in command):
            raise CodeToolError("Shell control tokens are not allowed in run_command.")
        executable = _command_name(command[0])
        args = command[1:]
        if executable in {"python", "python3", "py"} and len(args) >= 2 and args[0] == "-m" and args[1] == "pytest":
            self._validate_relative_command_paths(args[2:])
            return
        if executable == "pytest":
            self._validate_relative_command_paths(args)
            return
        if executable == "npm":
            if args == ["test"]:
                return
            if len(args) >= 2 and args[0] == "run" and args[1] in {"build", "test", "lint", "typecheck", "check"}:
                return
        if executable == "npx" and args and args[0] in {"vitest", "tsc", "eslint"}:
            return
        if executable == "git" and self._git_command_allowed(args):
            return
        raise CodeToolError(f"Command is not allowed by code tool policy: {' '.join(command)}")

    def _validate_relative_command_paths(self, args: list[str]) -> None:
        for arg in args:
            if not arg or arg.startswith("-"):
                continue
            path_part = arg.split("::", 1)[0]
            if not path_part or any(char in path_part for char in "*?[]"):
                continue
            candidate = Path(path_part)
            if candidate.is_absolute() or ".." in candidate.parts:
                self._resolve_path(path_part)

    def _git_command_allowed(self, args: list[str]) -> bool:
        if not args:
            return False
        subcommand = args[0]
        rest = args[1:]
        if subcommand == "status":
            allowed = {"--short", "--branch", "--porcelain", "--untracked-files=all", "--untracked-files=no"}
            return all(arg in allowed for arg in rest)
        if subcommand == "rev-parse":
            return rest in (["--show-toplevel"], ["--abbrev-ref", "HEAD"], ["--short", "HEAD"])
        if subcommand != "diff":
            return False
        allowed_flags = {"--", "--stat", "--name-only", "--name-status", "--cached", "--check", "--summary"}
        path_mode = False
        for arg in rest:
            if arg == "--":
                path_mode = True
                continue
            if not path_mode and arg.startswith("-"):
                if arg not in allowed_flags:
                    return False
                continue
            if arg:
                try:
                    self._resolve_path(arg)
                except CodeToolError:
                    return False
        return True


def _extract_actions_payload(text: str) -> dict[str, Any] | None:
    for pattern in (
        r"```opentower-actions\s*(\{.*?\})\s*```",
        r"<opentower-actions>\s*(\{.*?\})\s*</opentower-actions>",
    ):
        match = re.search(pattern, text, flags=re.DOTALL | re.IGNORECASE)
        if match:
            return _loads_json_object(match.group(1))
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        payload = _loads_json_object(stripped)
        if isinstance(payload, dict) and "actions" in payload:
            return payload
    return None


def _loads_json_object(text: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _normalize_command(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(part).strip() for part in value if str(part).strip()]
    if isinstance(value, str):
        return [part for part in shlex.split(value, posix=os.name != "nt") if part]
    raise CodeToolError("run_command command must be a string or string list.")


def _command_name(value: str) -> str:
    name = Path(value).name.lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return name


def _normalize_patch_path(value: str) -> str | None:
    clean = value.strip().strip('"')
    if not clean or clean == "/dev/null":
        return None
    if clean.startswith("a/") or clean.startswith("b/"):
        clean = clean[2:]
    path = Path(clean)
    if path.is_absolute() or ".." in path.parts:
        raise CodeToolError(f"Patch path escapes workspace root: {value}")
    return path.as_posix()


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _trim_output(value: str, *, limit: int = MAX_COMMAND_OUTPUT_CHARS) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n...<truncated>"
