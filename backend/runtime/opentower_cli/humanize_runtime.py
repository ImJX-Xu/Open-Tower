from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CODE_FILE_SUFFIXES = {
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".java",
    ".go",
    ".rs",
    ".c",
    ".cc",
    ".cpp",
    ".cs",
    ".rb",
    ".php",
}
LARGE_FILE_LINE_LIMIT = 2000
SUMMARY_TEMPLATE = """# Round {round_number} Summary

## Work Completed
- [Describe what was implemented in this phase]

## Files Changed
- [List created/modified files]

## Validation
- [List tests/commands run and outcomes]

## Remaining Items
- [List unresolved items, if any]

## BitLesson Delta
Action: none
Lesson ID(s): NONE
Notes: [what changed and why]
"""
GOAL_TRACKER_TEMPLATE = """# Goal Tracker

<!--
This file tracks the ultimate goal, acceptance criteria, and plan evolution.
It prevents goal drift by maintaining a persistent anchor across all rounds.
-->

## IMMUTABLE SECTION

### Ultimate Goal
[To be extracted from plan by Claude in Round 0]

### Acceptance Criteria
[To be defined by Claude in Round 0 based on the plan]

---

## MUTABLE SECTION

### Plan Version: 1 (Updated: Round 0)

#### Plan Evolution Log
| Round | Change | Reason | Impact on AC |
|-------|--------|--------|--------------|
| 0 | Initial plan | - | - |

#### Active Tasks
| Task | Target AC | Status | Tag | Owner | Notes |
|------|-----------|--------|-----|-------|-------|
| [To be populated by Claude based on plan] | - | pending | coding or analyze | claude or codex | - |

### Completed and Verified
| AC | Task | Completed Round | Verified Round | Evidence |
|----|------|-----------------|----------------|----------|

### Explicitly Deferred
| Task | Original AC | Deferred Since | Justification | When to Reconsider |
|------|-------------|----------------|---------------|-------------------|

### Open Issues
| Issue | Discovered Round | Blocking AC | Resolution Path |
|-------|-----------------|-------------|-----------------|
"""
BITLESSON_TEMPLATE = """# BitLesson Knowledge Base

This file is project-specific. Keep entries precise and reusable for future rounds.

## Entry Template (Strict)

Use this exact field order for every entry:

```markdown
## Lesson: <unique-id>
Lesson ID: <BL-YYYYMMDD-short-name>
Scope: <component/subsystem/files>
Problem Description: <specific failure mode with trigger conditions>
Root Cause: <direct technical cause>
Solution: <exact fix that resolved the problem>
Constraints: <limits, assumptions, non-goals>
Validation Evidence: <tests/commands/logs/PR evidence>
Source Rounds: <round numbers where problem appeared and was solved>
```

## Entries

<!-- Add lessons below using the strict template. -->
"""


@dataclass(frozen=True)
class HumanizeSetupOptions:
    plan: str
    track_plan_file: bool
    skip_impl: bool
    skip_quiz: bool


def _bool_from_frontmatter(value: str | None, *, default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() == "true"


def _parse_frontmatter(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError(f"State file is missing frontmatter: {path}")
    parts = text.split("---\n", 2)
    if len(parts) < 3:
        raise ValueError(f"State file frontmatter is malformed: {path}")
    frontmatter_text = parts[1]
    body = parts[2]
    result: dict[str, str] = {}
    for raw_line in frontmatter_text.splitlines():
        line = raw_line.strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        result[key.strip()] = value.strip()
    return result, body


def _write_frontmatter(path: Path, data: dict[str, Any]) -> None:
    lines = ["---"]
    for key, value in data.items():
        lines.append(f"{key}: {value}")
    lines.append("---")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _git(root: Path, *args: str, timeout: int = 30, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if check and proc.returncode != 0:
        stderr = proc.stderr.strip() or proc.stdout.strip() or f"git {' '.join(args)} failed"
        raise RuntimeError(stderr)
    return proc


def _active_loop_dir(root: Path) -> Path | None:
    loop_base = root / ".humanize" / "rlcr"
    if not loop_base.exists():
        return None
    for entry in sorted((path for path in loop_base.iterdir() if path.is_dir()), reverse=True):
        if (entry / "state.md").exists() or (entry / "finalize-state.md").exists():
            return entry
    return None


def _state_path(loop_dir: Path) -> Path:
    finalize = loop_dir / "finalize-state.md"
    if finalize.exists():
        return finalize
    state = loop_dir / "state.md"
    if state.exists():
        return state
    raise FileNotFoundError(f"No active state file found in {loop_dir}")


def _parse_int(value: str | None, default: int) -> int:
    try:
        return int(str(value or "").strip())
    except (TypeError, ValueError):
        return default


def _ensure_bitlesson_file(root: Path) -> None:
    bitlesson = root / ".humanize" / "bitlesson.md"
    if bitlesson.exists():
        return
    bitlesson.parent.mkdir(parents=True, exist_ok=True)
    bitlesson.write_text(BITLESSON_TEMPLATE, encoding="utf-8")


def _cache_dir(root: Path, loop_dir: Path) -> Path:
    key = "-" + str(root).replace(":", "").replace("\\", "-").replace("/", "-")
    target = Path.home() / ".cache" / "humanize" / key / loop_dir.name
    target.mkdir(parents=True, exist_ok=True)
    return target


def _render_round_prompt(loop_dir: Path, round_number: int, plan_text: str) -> str:
    summary_path = loop_dir / f"round-{round_number}-summary.md"
    return (
        "Read and execute below with ultrathink\n\n"
        "## Original Implementation Plan\n\n"
        f"{plan_text.strip()}\n\n"
        "---\n\n"
        "Before executing tasks in this round:\n"
        "1. Read @.humanize/bitlesson.md\n"
        "2. Run `bitlesson-selector` for each task/sub-task\n"
        "3. Follow selected lesson IDs (or `NONE`)\n\n"
        "After completing the work, please:\n"
        "1. Commit your changes with a descriptive commit message\n"
        f"2. Write your work summary into @{summary_path.as_posix()}\n"
        "3. Include a `## BitLesson Delta` block using plain `Action:`, `Lesson ID(s):`, and `Notes:` fields\n"
    )


def _next_round_prompt(plan_file: str, goal_tracker: Path, bitlesson_file: Path, review_result: str, summary_file: Path) -> str:
    return (
        "Your work is not finished. Read and execute the below with ultrathink.\n\n"
        "## Original Implementation Plan\n\n"
        f"@{plan_file}\n\n"
        "---\n"
        "Below is Codex's review result:\n"
        "<!-- CODEX's REVIEW RESULT START -->\n"
        f"{review_result.strip()}\n"
        "<!-- CODEX's REVIEW RESULT  END  -->\n"
        "---\n\n"
        f"Read @{goal_tracker.as_posix()} and @{bitlesson_file.as_posix()} before continuing.\n"
        f"After completing the work, commit your changes and write your summary to @{summary_file.as_posix()}.\n"
    )


def _summary_review_prompt(root: Path, loop_dir: Path, state: dict[str, str], summary_text: str) -> str:
    round_number = int(state["current_round"])
    plan_file = state["plan_file"]
    round_prompt = loop_dir / f"round-{round_number}-prompt.md"
    review_result = loop_dir / f"round-{round_number}-review-result.md"
    goal_tracker = loop_dir / "goal-tracker.md"
    return (
        f"# Code Review - Round {round_number}\n\n"
        "## Original Implementation Plan\n\n"
        f"**IMPORTANT**: The original plan that Claude is implementing is located at:\n@{plan_file}\n\n"
        "You MUST read this plan file first to understand the full scope of work before conducting your review.\n"
        f"Based on the original plan and @{round_prompt.as_posix()}, Claude claims to have completed the work. Please conduct a thorough critical review to verify this.\n\n"
        "---\nBelow is Claude's summary of the work completed:\n"
        "<!-- CLAUDE's WORK SUMMARY START -->\n"
        f"{summary_text.strip()}\n"
        "<!-- CLAUDE's WORK SUMMARY  END  -->\n"
        "---\n\n"
        "## Part 1: Implementation Review\n\n"
        "- Conduct a deep critical review against the original plan and current repo state.\n"
        "- Flag incomplete work, broken claims, or missing evidence.\n\n"
        "## Part 2: Goal Alignment Check\n\n"
        f"Read @{goal_tracker.as_posix()} and verify AC progress, forgotten items, deferred items, and plan evolution.\n"
        "Include a brief Goal Alignment Summary in your review:\n"
        "`ACs: X/Y addressed | Forgotten items: N | Unjustified deferrals: N`\n\n"
        "## Part 3: Goal Tracker Update Requests\n\n"
        "If Claude includes a `## Goal Tracker Update Request` section, evaluate and apply justified changes to the goal tracker yourself.\n\n"
        "## Part 4: Output Requirements\n\n"
        f"- Write your review comments to @{review_result.as_posix()}.\n"
        "- The final non-empty line of your response must be exactly `COMPLETE` if all work is fully complete with no pending items or deferrals.\n"
        "- The final non-empty line of your response must be exactly `STOP` if development is clearly stagnating.\n"
        "- Do not describe the marker in prose; emit the marker itself on its own final line.\n"
    )


def _review_result_last_line(text: str) -> str:
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def _review_result_terminal_marker(text: str) -> str:
    last_line = _review_result_last_line(text)
    if last_line in {"COMPLETE", "STOP"}:
        return last_line
    if re.search(r"(?i)\bmarked\s+(?:the\s+)?review\s+with\s+`STOP`(?:\W|$)", text):
        return "STOP"
    if re.search(r"(?i)\b(?:ends\s+with|marked\s+(?:the\s+)?review\s+with)\s+`COMPLETE`(?:\W|$)", text):
        return "COMPLETE"
    if re.search(r"(?im)^no findings\b", text) and not re.search(r"\[P[0-9]\]", text):
        return "COMPLETE"
    return last_line


def _summary_path(loop_dir: Path, round_number: int) -> Path:
    return loop_dir / f"round-{round_number}-summary.md"


def _bitlesson_delta_error(summary_text: str, *, allow_empty_none: bool) -> str | None:
    block_match = re.search(r"(?ims)^##\s*BitLesson Delta\s*$([\s\S]*)", summary_text)
    if not block_match:
        return "Summary is missing the required `## BitLesson Delta` section."
    block_lines: list[str] = []
    for raw_line in block_match.group(1).splitlines():
        if raw_line.startswith("#"):
            break
        line = raw_line.strip()
        if line.startswith("- "):
            line = line[2:].strip()
        if line:
            block_lines.append(line)
    values: dict[str, str] = {}
    for line in block_lines:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        values[key.strip().lower()] = value.strip()
    action = values.get("action", "").lower()
    lesson_ids = values.get("lesson id(s)", "").strip()
    notes = values.get("notes", "").strip()
    if action not in {"none", "add", "update"}:
        return "Your `## BitLesson Delta` section exists, but must include one action: none, add, or update."
    if action == "none":
        if lesson_ids and lesson_ids.upper() != "NONE":
            return "`Action: none` requires `Lesson ID(s): NONE` (or leaving Lesson ID(s) empty)."
        if not allow_empty_none and not notes:
            return "`Action: none` is not allowed without a concrete BitLesson entry in this loop."
        return None
    if not lesson_ids or lesson_ids.upper() == "NONE":
        return f"`Action: {action}` requires concrete `Lesson ID(s)` (not `NONE`)."
    if not notes:
        return f"`Action: {action}` requires `Notes:`."
    return None


def _large_files(root: Path, status_lines: list[str]) -> list[tuple[str, int]]:
    offenders: list[tuple[str, int]] = []
    for raw_line in status_lines:
        if len(raw_line) < 4:
            continue
        rel = raw_line[3:]
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1]
        path = root / rel.strip()
        if not path.is_file():
            continue
        if path.suffix.lower() not in CODE_FILE_SUFFIXES:
            continue
        try:
            line_count = sum(1 for _ in path.open("r", encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if line_count > LARGE_FILE_LINE_LIMIT:
            offenders.append((rel.replace("\\", "/"), line_count))
    return offenders


def _git_status(root: Path) -> list[str]:
    proc = _git(root, "status", "--porcelain", "--untracked-files=all", check=False)
    lines = []
    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("?? .humanize") or line.startswith("?? .humanize-"):
            continue
        lines.append(raw_line)
    return lines


def _codex_base_args() -> list[str]:
    args: list[str] = []
    if os.name == "nt":
        args.extend(["-s", "danger-full-access"])
    return args


def _codex_command(*args: str) -> list[str]:
    resolved = (
        shutil.which("codex.cmd")
        or shutil.which("codex.bat")
        or shutil.which("codex.exe")
        or shutil.which("codex")
    )
    if not resolved:
        raise FileNotFoundError("codex executable was not found on PATH")
    command = [resolved, *args]
    if os.name == "nt" and Path(resolved).suffix.lower() in {".cmd", ".bat"}:
        return ["cmd.exe", "/d", "/s", "/c", subprocess.list2cmdline(command)]
    return command


def _run_codex_exec(*, root: Path, model: str, effort: str, prompt: str, stdout_file: Path, stderr_file: Path, timeout: int) -> tuple[int, str, str]:
    cmd = _codex_command(*_codex_base_args(), "exec", "-m", model, "-c", f"model_reasoning_effort={effort}", "-C", str(root), "-")
    try:
        proc = subprocess.run(
            cmd,
            input=prompt,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        stdout_file.write_text(proc.stdout, encoding="utf-8")
        stderr_file.write_text(proc.stderr, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as exc:
        stdout = str(exc.stdout or "")
        stderr = str(exc.stderr or "")
        stdout_file.write_text(stdout, encoding="utf-8")
        stderr_file.write_text(stderr, encoding="utf-8")
        return 124, stdout, stderr


def _run_codex_review(*, root: Path, base_branch: str, model: str, effort: str, log_file: Path, timeout: int) -> tuple[int, str]:
    cmd = _codex_command(
        *_codex_base_args(),
        "review",
        "--base",
        base_branch,
        "-c",
        f"model={model}",
        "-c",
        f"review_model={model}",
        "-c",
        f"model_reasoning_effort={effort}",
    )
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        combined = proc.stdout + (("\n" + proc.stderr) if proc.stderr else "")
        log_file.write_text(combined, encoding="utf-8")
        return proc.returncode, combined
    except subprocess.TimeoutExpired as exc:
        combined = str(exc.stdout or "") + (("\n" + str(exc.stderr)) if exc.stderr else "")
        log_file.write_text(combined, encoding="utf-8")
        return 124, combined


def _write_next_round(loop_dir: Path, state: dict[str, str], review_result: str, *, review_started: bool) -> Path:
    next_round = int(state["current_round"]) + 1
    state["current_round"] = str(next_round)
    state["review_started"] = "true" if review_started else state.get("review_started", "false")
    _write_frontmatter(_state_path(loop_dir), state)
    prompt_file = loop_dir / f"round-{next_round}-prompt.md"
    summary_file = _summary_path(loop_dir, next_round)
    if not summary_file.exists():
        summary_file.write_text(SUMMARY_TEMPLATE.format(round_number=next_round), encoding="utf-8")
    prompt_file.write_text(
        _next_round_prompt(
            state["plan_file"],
            loop_dir / "goal-tracker.md",
            Path(state.get("bitlesson_file", ".humanize/bitlesson.md")),
            review_result,
            summary_file,
        ),
        encoding="utf-8",
    )
    return prompt_file


def _end_loop(loop_dir: Path, state_file: Path, reason: str) -> None:
    state_file.rename(loop_dir / f"{reason}-state.md")


def _print_block(message: str, details: str) -> int:
    print(f"BLOCK: {message}")
    print(details)
    return 10


def setup_rlcr(root: Path, options: HumanizeSetupOptions) -> int:
    if _active_loop_dir(root) is not None:
        print("Error: An RLCR loop is already active")
        return 1
    _git(root, "rev-parse", "--git-dir")
    plan_path = root / options.plan
    if not options.skip_impl:
        if not plan_path.exists():
            print(f"Error: Plan file not found: {options.plan}")
            return 1
        if options.track_plan_file:
            tracked = _git(root, "ls-files", "--error-unmatch", options.plan, check=False)
            if tracked.returncode != 0:
                print(f"Error: --track-plan-file requires plan file to be tracked in git: {options.plan}")
                return 1
            status = _git(root, "status", "--porcelain", options.plan, check=False)
            if status.stdout.strip():
                print(f"Error: --track-plan-file requires a clean plan file: {options.plan}")
                return 1
    dirty = _git_status(root)
    if dirty:
        print("Error: Git working tree is not clean")
        print("\n".join(dirty))
        return 1
    start_branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    base_branch = ""
    for candidate in ("main", "master"):
        probe = _git(root, "show-ref", "--verify", "--quiet", f"refs/heads/{candidate}", check=False)
        if probe.returncode == 0:
            base_branch = candidate
            break
    if not base_branch:
        base_branch = start_branch
    base_commit = _git(root, "rev-parse", base_branch).stdout.strip()
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    loop_dir = root / ".humanize" / "rlcr" / timestamp
    loop_dir.mkdir(parents=True, exist_ok=True)
    _ensure_bitlesson_file(root)
    if options.skip_impl:
        (loop_dir / "plan.md").write_text(
            "# Skip Implementation Mode\n\nThis RLCR loop was started with `--skip-impl`.\n",
            encoding="utf-8",
        )
    else:
        shutil.copyfile(plan_path, loop_dir / "plan.md")
    state = {
        "current_round": 0,
        "max_iterations": 42,
        "codex_model": "gpt-5.4",
        "codex_effort": "high",
        "codex_timeout": 5400,
        "push_every_round": "false",
        "full_review_round": 5,
        "plan_file": options.plan,
        "plan_tracked": str(options.track_plan_file).lower(),
        "start_branch": start_branch,
        "base_branch": base_branch,
        "base_commit": base_commit,
        "review_started": str(options.skip_impl).lower(),
        "ask_codex_question": "true",
        "session_id": "",
        "agent_teams": "false",
        "bitlesson_required": "false" if options.skip_impl else "true",
        "bitlesson_file": ".humanize/bitlesson.md",
        "bitlesson_allow_empty_none": "true",
        "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    _write_frontmatter(loop_dir / "state.md", state)
    if options.skip_impl:
        (loop_dir / ".review-phase-started").write_text("build_finish_round=0\n", encoding="utf-8")
    (loop_dir / "goal-tracker.md").write_text(GOAL_TRACKER_TEMPLATE, encoding="utf-8")
    plan_text = (root / options.plan).read_text(encoding="utf-8") if plan_path.exists() else ""
    (loop_dir / "round-0-prompt.md").write_text(_render_round_prompt(loop_dir, 0, plan_text), encoding="utf-8")
    print("=== start-rlcr-loop activated ===")
    print(f"Plan File: {options.plan}")
    print(f"Plan Tracked: {str(options.track_plan_file).lower()}")
    print(f"Start Branch: {start_branch}")
    print(f"Base Branch: {base_branch}")
    print(f"Loop Directory: {loop_dir.as_posix()}")
    print(f"Base commit SHA captured: {base_commit}")
    return 0


def gate_rlcr(root: Path) -> int:
    loop_dir = _active_loop_dir(root)
    if loop_dir is None:
        print("ALLOW: stop gate passed.")
        return 0
    state_file = _state_path(loop_dir)
    state, _ = _parse_frontmatter(state_file)
    round_number = int(state["current_round"])
    summary_file = _summary_path(loop_dir, round_number)
    dirty = _git_status(root)
    offenders = _large_files(root, dirty)
    if offenders:
        detail_lines = [
            "# Large Files Detected",
            "",
            "You are trying to stop, but some files exceed the 2000-line limit:",
            "",
        ]
        for rel, lines in offenders:
            detail_lines.append(f"- `{(root / rel).as_posix()}`: {lines} lines")
        return _print_block(
            "Loop: Blocked - large files detected (>2000 lines), please split into smaller modules",
            "\n".join(detail_lines),
        )
    if dirty:
        return _print_block("Loop: Blocked - git working tree is not clean", "\n".join(dirty))

    cache_dir = _cache_dir(root, loop_dir)
    codex_timeout = _parse_int(state.get("codex_timeout"), 5400)
    review_started = _bool_from_frontmatter(state.get("review_started"))

    if review_started:
        review_exit, review_output = _run_codex_review(
            root=root,
            base_branch=state["base_branch"],
            model=state.get("codex_model", "gpt-5.4"),
            effort="high",
            log_file=cache_dir / f"round-{round_number + 1}-codex-review.log",
            timeout=codex_timeout,
        )
        if review_exit != 0:
            return _print_block(
                "Loop: Blocked - codex review failed",
                review_output.strip() or f"codex review exited with code {review_exit}",
            )
        if re.search(r"\[P[0-9]\]", review_output):
            next_prompt = _write_next_round(loop_dir, state, review_output, review_started=True)
            return _print_block(
                f"Loop: Review Phase Round {round_number + 1} - Fix code review issues",
                next_prompt.read_text(encoding="utf-8"),
            )
        _end_loop(loop_dir, state_file, "complete")
        print("ALLOW: stop gate passed.")
        return 0

    if not summary_file.exists():
        return _print_block(
            f"Loop: Summary missing for round {round_number}",
            f"Expected summary file: {summary_file.as_posix()}",
        )
    summary_text = summary_file.read_text(encoding="utf-8")
    bitlesson_error = _bitlesson_delta_error(
        summary_text,
        allow_empty_none=_bool_from_frontmatter(state.get("bitlesson_allow_empty_none"), default=True),
    )
    if bitlesson_error:
        return _print_block(
            f"Loop: BitLesson Delta invalid (round {round_number})",
            bitlesson_error,
        )

    review_prompt_file = loop_dir / f"round-{round_number}-review-prompt.md"
    review_result_file = loop_dir / f"round-{round_number}-review-result.md"
    stdout_file = cache_dir / f"round-{round_number}-codex-run.out"
    stderr_file = cache_dir / f"round-{round_number}-codex-run.log"
    review_prompt = _summary_review_prompt(root, loop_dir, state, summary_text)
    review_prompt_file.write_text(review_prompt, encoding="utf-8")
    exit_code, stdout, stderr = _run_codex_exec(
        root=root,
        model=state.get("codex_model", "gpt-5.4"),
        effort=state.get("codex_effort", "high"),
        prompt=review_prompt,
        stdout_file=stdout_file,
        stderr_file=stderr_file,
        timeout=codex_timeout,
    )
    if exit_code != 0:
        return _print_block(
            "Loop: Blocked - Codex summary review failed",
            stderr.strip() or stdout.strip() or f"codex exec exited with code {exit_code}",
        )
    review_result = stdout.strip()
    if not review_result:
        return _print_block("Loop: Blocked - Codex summary review produced no output", stderr.strip() or "No review output captured.")
    review_result_file.write_text(review_result + "\n", encoding="utf-8")
    terminal_marker = _review_result_terminal_marker(review_result)
    if terminal_marker == "STOP":
        _end_loop(loop_dir, state_file, "stop")
        print("Loop ended: stop")
        return 0
    if terminal_marker != "COMPLETE":
        next_prompt = _write_next_round(loop_dir, state, review_result, review_started=False)
        return _print_block(
            f"Loop: Round {round_number + 1} requires more work",
            next_prompt.read_text(encoding="utf-8"),
        )

    review_exit, review_output = _run_codex_review(
        root=root,
        base_branch=state["base_branch"],
        model=state.get("codex_model", "gpt-5.4"),
        effort="high",
        log_file=cache_dir / f"round-{round_number + 1}-codex-review.log",
        timeout=codex_timeout,
    )
    if review_exit != 0:
        return _print_block("Loop: Blocked - codex review failed", review_output.strip() or f"codex review exited with code {review_exit}")
    if re.search(r"\[P[0-9]\]", review_output):
        next_prompt = _write_next_round(loop_dir, state, review_output, review_started=True)
        (loop_dir / ".review-phase-started").write_text(f"build_finish_round={round_number}\n", encoding="utf-8")
        return _print_block(
            f"Loop: Review Phase Round {round_number + 1} - Fix code review issues",
            next_prompt.read_text(encoding="utf-8"),
        )
    _end_loop(loop_dir, state_file, "complete")
    print("ALLOW: stop gate passed.")
    return 0
