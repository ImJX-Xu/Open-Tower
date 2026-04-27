from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from .anthropic_client import ProviderError
from .collaboration_kernel import (
    annotate_run_incidents_with_resolution,
    apply_reorg,
    apply_governance_proposal,
    attach_run_lineage,
    budget_report,
    create_replay_lineage,
    create_resume_lineage,
    hydrate_run_from_checkpoint,
    inspect_checkpoint,
    inspect_incident,
    inspect_run,
    inspect_artifact_lifecycle,
    latest_recoverable_checkpoint,
    list_checkpoints,
    list_incidents,
    list_org_history,
    list_governance_proposals,
    list_reorg_proposals,
    list_memory_entries,
    list_registered_artifacts,
    load_or_init_kernel,
    performance_report,
    propose_reorg,
    propose_governance_change,
    review_reorg_proposal,
    review_governance_proposal,
    review_run_outcome,
    rollback_reorg,
)
from .company_builder import (
    build_company_blueprint,
    discover_company_architecture,
    instantiate_company_from_blueprint,
    load_brief,
)
from .config_loader import ConfigError, load_company_config, load_skills_catalog, validate_repository_integrity
from .engine import dispatch, format_hierarchy, list_agents, list_skills, list_workflows
from .migration_adapter import (
    load_materialized_company_runtime,
    load_materialized_company_runtime_snapshot,
    materialize_legacy_department_instance,
    resolve_materialized_company_root,
    verify_materialized_instances,
)
from .path_compat import looks_like_windows_absolute_path, path_from_user_input
from .platform_bootstrap import write_migration_audit, write_reference_fixtures, write_reference_seed_packages
from .provider_runtime import normalize_provider_name, provider_status
from .reference_library import (
    build_reference_package_from_company,
    combined_reference_entries,
    find_reference_entry,
    normalize_reference_level,
    reference_library_root,
    store_reference_snapshot,
)
from .rollout_control import activate_family, show_rollout_gates
from .runtime_layout import instance_runtime_layout, repo_runtime_layout
from .runtime_service import (
    RuntimeBundle,
    checkpoint_dispatch_context as shared_checkpoint_dispatch_context,
    dispatch_and_maybe_execute,
    inspect_tooling as shared_inspect_tooling,
    inspect_tooling_remediation as shared_inspect_tooling_remediation,
    load_dispatch_runtime as shared_load_dispatch_runtime,
    load_repo_configs as shared_load_repo_configs,
    skill_config as shared_skill_config,
    start_recovered_run as shared_start_recovered_run,
)
from .simulation_suite import run_simulations
from .workflow_executor import execute_workflow


_STARTUP_DEFAULT_KEYS = {
    "provider": "provider",
    "company-id": "company_id",
    "company_id": "company_id",
    "company-root": "company_root",
    "company_root": "company_root",
}


@dataclass(frozen=True)
class StartupDefaults:
    provider: str | None = None
    company_id: str | None = None
    company_root: str | None = None


def _repo_root() -> Path:
    override = str(os.environ.get("OPENTOWER_REPO_ROOT", "") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def _startup_defaults_path(root: Path) -> Path:
    return root / ".opentower" / "defaults.txt"


def _preferred_option_name(option_strings: Sequence[str]) -> str:
    for option in option_strings:
        if option.startswith("--"):
            return option
    return option_strings[0] if option_strings else ""


def _argv_has_option(argv: Sequence[str], option_strings: Sequence[str]) -> bool:
    normalized = [str(option) for option in option_strings if str(option)]
    for token in argv:
        text = str(token)
        if text in normalized:
            return True
        if any(text.startswith(f"{option}=") for option in normalized):
            return True
    return False


def _subparser_map(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return {
                str(name): subparser
                for name, subparser in action.choices.items()
                if isinstance(subparser, argparse.ArgumentParser)
            }
    return {}


def _load_startup_defaults(root: Path) -> StartupDefaults:
    path = _startup_defaults_path(root)
    if not path.exists():
        return StartupDefaults()

    seen: set[str] = set()
    values: dict[str, str] = {}
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ConfigError(f"Invalid startup defaults line {path}:{line_number}; expected key=value")
        raw_key, raw_value = line.split("=", 1)
        key = _STARTUP_DEFAULT_KEYS.get(raw_key.strip().lower())
        if key is None:
            raise ConfigError(f"Unsupported startup defaults key '{raw_key.strip()}' in {path}:{line_number}")
        if key in seen:
            raise ConfigError(f"Duplicate startup defaults key '{raw_key.strip()}' in {path}:{line_number}")
        value = raw_value.strip()
        if not value:
            raise ConfigError(f"Startup defaults key '{raw_key.strip()}' requires a value in {path}:{line_number}")
        seen.add(key)
        values[key] = value

    company_id = values.get("company_id")
    company_root = values.get("company_root")
    if company_id and company_root:
        raise ConfigError(f"Startup defaults must not define both company-id and company-root: {path}")
    if company_root:
        company_root_path = Path(company_root)
        if not company_root_path.is_absolute() and not looks_like_windows_absolute_path(company_root):
            company_root = str((root / company_root_path).resolve())
    provider = values.get("provider")
    if provider:
        provider = normalize_provider_name(provider)
    return StartupDefaults(
        provider=provider,
        company_id=company_id,
        company_root=company_root,
    )


def _normalize_cli_argv(argv: Sequence[str] | None, *, default_to_console: bool) -> list[str]:
    tokens = [str(item) for item in (sys.argv[1:] if argv is None else argv)]
    if not tokens:
        return ["console"] if default_to_console else []
    if default_to_console and tokens[0].startswith("-") and tokens[0] not in {"-h", "--help"}:
        return ["console", *tokens]
    return tokens


def _prepare_argv(
    argv: Sequence[str] | None,
    *,
    parser: argparse.ArgumentParser,
    root: Path,
    apply_startup_defaults: bool,
) -> list[str]:
    command = _normalize_cli_argv(argv, default_to_console=apply_startup_defaults)
    if not apply_startup_defaults:
        return command

    defaults = _load_startup_defaults(root)
    if defaults == StartupDefaults() or not command:
        return command

    subparser = _subparser_map(parser).get(command[0])
    if subparser is None:
        return command

    options_by_dest = {
        str(action.dest): tuple(str(item) for item in action.option_strings)
        for action in subparser._actions
        if action.option_strings
    }

    if getattr(subparser, "_opentower_company_locator", False) and not any(
        _argv_has_option(command, options_by_dest.get(dest, ()))
        for dest in ("company_id", "company_root")
    ):
        company_value = defaults.company_root or defaults.company_id
        company_dest = "company_root" if defaults.company_root else "company_id"
        option_strings = options_by_dest.get(company_dest, ())
        preferred_option = _preferred_option_name(option_strings)
        if company_value and preferred_option:
            command.extend([preferred_option, company_value])

    provider_option_strings = set(options_by_dest.get("provider", ()))
    if defaults.provider and provider_option_strings and not _argv_has_option(command, provider_option_strings):
        command.extend([_preferred_option_name(options_by_dest["provider"]), defaults.provider])

    return command


def _normalized_shell_source_path(path: Path) -> str:
    text = str(path).replace("\\", "/")
    if len(text) > 2 and text[0].isalpha() and text[1] == ":":
        return text
    return str(path.resolve()).replace("\\", "/")


def _as_wsl_path(path: Path) -> str:
    text = _normalized_shell_source_path(path)
    if len(text) > 2 and text[1] == ":":
        return f"/mnt/{text[0].lower()}{text[2:]}"
    return text


def _as_gitbash_path(path: Path) -> str:
    text = _normalized_shell_source_path(path)
    if len(text) > 2 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:]}"
    return text


def _repo_relative(path_text: str, root: Path) -> str:
    candidate = Path(path_text)
    if candidate.is_absolute():
        return str(candidate.resolve().relative_to(root.resolve())).replace("\\", "/")
    return path_text.replace("\\", "/")


def _json_payload_from_arg(path_text: str, root: Path) -> dict[str, Any]:
    path = path_from_user_input(path_text, root=root)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"JSON payload must be an object: {path}")
    return payload


def _optional_user_path(path_text: str | None, root: Path) -> Path | None:
    if not path_text:
        return None
    return path_from_user_input(path_text, root=root)


def _skill_config(skills_cfg: dict[str, Any], *, department: str, skill_id: str) -> dict[str, Any]:
    return shared_skill_config(skills_cfg, department=department, skill_id=skill_id)


def _checkpoint_dispatch_context(checkpoint_record: dict[str, Any]) -> tuple[str, str, str, str]:
    return shared_checkpoint_dispatch_context(checkpoint_record)


def _department_ids(company_cfg: dict[str, Any]) -> set[str]:
    return {
        department["id"]
        for department in company_cfg.get("departments", [])
        if isinstance(department, dict) and isinstance(department.get("id"), str)
    }


def _ensure_known_department(company_cfg: dict[str, Any], department: str | None) -> None:
    if department and department not in _department_ids(company_cfg):
        raise ValueError(f"Unknown department: {department}")


def _load_repo_configs(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    return shared_load_repo_configs(root)


def _load_dispatch_runtime(
    *,
    root: Path,
    company_id: str | None,
    company_root: str | None,
) -> tuple[dict[str, Any], dict[str, Any], Path]:
    return shared_load_dispatch_runtime(
        root=root,
        company_id=company_id,
        company_root=company_root,
    )


def _add_company_locator_args(parser: argparse.ArgumentParser) -> None:
    setattr(parser, "_opentower_company_locator", True)
    parser.add_argument("--company-id")
    parser.add_argument("--company-root")


def _add_reference_library_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--library-root")
    parser.add_argument("--reference-file")


def _add_provider_override_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--provider", help="Temporary provider override for this command")
    parser.add_argument("--model", help="Temporary model override for this command")
    parser.add_argument("--api-base-url", dest="api_base_url", help="Temporary provider API endpoint or base URL")
    parser.add_argument("--api-key", help="Temporary provider API key or token")


def _has_company_locator(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "company_id", None) or getattr(args, "company_root", None))


def _stage_label(*, phase: str, stage_id: str) -> str:
    clean_phase = phase.strip()
    clean_stage = stage_id.strip()
    if clean_phase and clean_stage and clean_phase != clean_stage:
        return f"{clean_phase}/{clean_stage}"
    return clean_phase or clean_stage or "-"


def _make_execution_progress_callback() -> Any:
    def _callback(event: dict[str, Any]) -> None:
        event_name = str(event.get("event", "")).strip()
        phase = str(event.get("phase", "")).strip()
        stage_id = str(event.get("stage_id", "")).strip()
        stage = _stage_label(phase=phase, stage_id=stage_id)
        if event_name == "workflow_started":
            print(
                f"execution: stage={stage} provider={event.get('provider', '-')} turns={event.get('turn_count', 0)}",
                flush=True,
            )
            return
        if event_name == "turn_started":
            print(
                f"progress: [{event.get('turn_index', 0)}/{event.get('turn_count', 0)}] "
                f"{event.get('agent_id', '-')} 正在处理 {stage}",
                flush=True,
            )
            return
        if event_name == "turn_completed":
            print(
                f"progress: [{event.get('turn_index', 0)}/{event.get('turn_count', 0)}] "
                f"{event.get('agent_id', '-')} 已完成 {stage}",
                flush=True,
            )

    return _callback


def _provider_override_env(args: argparse.Namespace) -> dict[str, str]:
    provider_arg = str(getattr(args, "provider", "") or "").strip()
    model_arg = str(getattr(args, "model", "") or "").strip()
    api_base_url_arg = str(getattr(args, "api_base_url", "") or "").strip()
    api_key_arg = str(getattr(args, "api_key", "") or "").strip()
    if not any((provider_arg, model_arg, api_base_url_arg, api_key_arg)):
        return {}

    provider = normalize_provider_name(provider_arg) if provider_arg else normalize_provider_name()
    overrides: dict[str, str] = {"OPENTOWER_MODEL_PROVIDER": provider}

    if provider == "anthropic":
        if model_arg:
            overrides["OPENTOWER_CLAUDE_MODEL"] = model_arg
        if api_base_url_arg:
            overrides["OPENTOWER_ANTHROPIC_API_URL"] = api_base_url_arg
        if api_key_arg:
            overrides["OPENTOWER_ANTHROPIC_API_KEY"] = api_key_arg
            overrides["ANTHROPIC_API_KEY"] = api_key_arg
        return overrides

    if provider == "ollama":
        if model_arg:
            overrides["OPENTOWER_OLLAMA_MODEL"] = model_arg
        if api_base_url_arg:
            overrides["OPENTOWER_OLLAMA_BASE_URL"] = api_base_url_arg
        if api_key_arg:
            overrides["OLLAMA_API_KEY"] = api_key_arg
        return overrides

    if model_arg:
        overrides["OPENTOWER_OPENAI_MODEL"] = model_arg
    if api_base_url_arg:
        overrides["OPENTOWER_OPENAI_BASE_URL"] = api_base_url_arg
    if api_key_arg:
        overrides["OPENTOWER_OPENAI_API_KEY"] = api_key_arg
        overrides["OPENAI_API_KEY"] = api_key_arg
    return overrides


@contextmanager
def _temporary_env(overrides: dict[str, str]):
    if not overrides:
        yield
        return
    sentinel = object()
    previous: dict[str, object] = {}
    for key, value in overrides.items():
        previous[key] = os.environ.get(key, sentinel)
        os.environ[key] = value
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is sentinel:
                os.environ.pop(key, None)
            else:
                os.environ[key] = str(value)


def _print_provider_status(status: Any) -> None:
    print(f"provider: {status.provider}")
    print(f"api_url: {status.api_url}")
    print(f"api_version: {status.api_version}")
    print(f"api_key_present: {str(status.api_key_present).lower()}")
    print(f"configured_model: {status.configured_model}")
    print(f"configured_opus_model: {status.configured_opus_model}")
    print(f"execute_ready: {str(status.execute_ready).lower()}")
    if getattr(status, "model_available", None) is not None:
        print(f"model_available: {str(status.model_available).lower()}")
    available_models = getattr(status, "available_models", None)
    if isinstance(available_models, list) and available_models:
        print(f"available_models: {', '.join(available_models)}")
    if status.status_detail:
        print(f"status_detail: {status.status_detail}")


@dataclass(frozen=True)
class ShellRuntime:
    flavor: str
    launcher: list[str]


def _detect_wsl_home() -> str | None:
    wsl = shutil.which("wsl.exe")
    if not wsl:
        return None
    try:
        proc = subprocess.run(
            [wsl, "bash", "-lc", 'printf "%s" "$HOME"'],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    home = proc.stdout.strip()
    if proc.returncode == 0 and home.startswith("/"):
        return home
    return None


def _detect_gitbash_home(launcher: Sequence[str] | None = None) -> str | None:
    candidates: list[list[str]] = []
    if launcher:
        candidates.append(list(launcher))
    else:
        git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
        if git_bash.exists():
            candidates.append([str(git_bash), "-lc"])
        bash_on_path = shutil.which("bash")
        if bash_on_path:
            lowered = bash_on_path.replace("/", "\\").lower()
            if not lowered.endswith(r"\system32\bash.exe"):
                candidates.append([bash_on_path, "-lc"])
    seen: set[tuple[str, ...]] = set()
    for launcher_entry in candidates:
        key = tuple(launcher_entry)
        if key in seen:
            continue
        seen.add(key)
        try:
            proc = subprocess.run(
                [*launcher_entry, 'printf "%s" "$HOME"'],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        home = proc.stdout.strip()
        if proc.returncode == 0 and home.startswith("/"):
            return home
    return None


def _translate_posix_path_for_flavor(posix_path: str, flavor: str) -> str:
    path = posix_path.rstrip("/")
    if flavor == "wsl":
        if len(path) > 2 and path[0] == "/" and path[2] == "/" and path[1].isalpha():
            return f"/mnt/{path[1].lower()}/{path[3:]}" if len(path) > 3 else f"/mnt/{path[1].lower()}"
        return path
    if flavor == "gitbash":
        if path.startswith("/mnt/") and len(path) > 6 and path[5].isalpha() and path[6] == "/":
            return f"/{path[5].lower()}/{path[7:]}" if len(path) > 7 else f"/{path[5].lower()}"
        return path
    return path


def _resolve_humanize_root(flavor: str, launcher: Sequence[str] | None = None) -> Path | str:
    codex_home = os.environ.get("CODEX_HOME")
    if codex_home:
        codex_home = codex_home.strip()
        if codex_home.startswith("/") and flavor in {"wsl", "posix", "gitbash"}:
            return _translate_posix_path_for_flavor(codex_home, flavor)
        return Path(codex_home).expanduser()
    if flavor == "wsl":
        wsl_home = _detect_wsl_home()
        if wsl_home:
            return f"{wsl_home}/.codex"
    if flavor == "gitbash":
        gitbash_home = _detect_gitbash_home(launcher)
        if gitbash_home:
            return f"{gitbash_home}/.codex"
    return Path.home() / ".codex"


def _shell_path(path: Path, flavor: str) -> str:
    if flavor == "wsl":
        return _as_wsl_path(path)
    if flavor == "gitbash":
        return _as_gitbash_path(path)
    return str(path.resolve()).replace("\\", "/")


def _humanize_script_path(humanize_root: Path | str, script_name: str, flavor: str) -> str:
    if isinstance(humanize_root, str):
        return f"{humanize_root}/skills/humanize/scripts/{script_name}"
    return _shell_path(humanize_root / "skills" / "humanize" / "scripts" / script_name, flavor)


def _probe_runtime(runtime: ShellRuntime) -> bool:
    try:
        proc = subprocess.run(
            [
                *runtime.launcher,
                "command -v codex >/dev/null 2>&1 && command -v jq >/dev/null 2>&1 && command -v git >/dev/null 2>&1",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def _preferred_flavors_from_codex_home() -> list[str]:
    codex_home = os.environ.get("CODEX_HOME", "").strip()
    if not codex_home:
        return []
    lowered = codex_home.lower()
    if lowered.startswith("/"):
        if len(lowered) > 2 and lowered[2] == "/" and lowered[1].isalpha():
            return ["gitbash", "wsl", "posix"]
        return ["wsl", "posix", "gitbash"]
    return []


def _script_available_in_runtime(runtime: ShellRuntime, script_name: str) -> bool:
    humanize_root = _resolve_humanize_root(runtime.flavor, runtime.launcher)
    script_path = _humanize_script_path(humanize_root, script_name, runtime.flavor)
    try:
        proc = subprocess.run(
            [*runtime.launcher, f'test -f "{script_path}"'],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def _detect_shell_runtime(script_name: str, *, require_prereqs: bool) -> ShellRuntime:
    override = os.environ.get("OPENTOWER_HUMANIZE_SHELL", "").strip().lower()
    candidates: list[ShellRuntime] = []

    if os.name == "nt":
        git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
        if git_bash.exists():
            candidates.append(ShellRuntime("gitbash", [str(git_bash), "-lc"]))
        bash_on_path = shutil.which("bash")
        if bash_on_path:
            lowered = bash_on_path.replace("/", "\\").lower()
            flavor = "wsl" if lowered.endswith(r"\system32\bash.exe") else "gitbash"
            candidates.append(ShellRuntime(flavor, [bash_on_path, "-lc"]))
        wsl = shutil.which("wsl.exe")
        if wsl:
            candidates.append(ShellRuntime("wsl", [wsl, "bash", "-lc"]))
    else:
        bash = shutil.which("bash")
        if bash:
            candidates.append(ShellRuntime("posix", [bash, "-lc"]))

    deduped: list[ShellRuntime] = []
    seen: set[tuple[str, ...]] = set()
    for candidate in candidates:
        key = tuple(candidate.launcher)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(candidate)
    candidates = deduped

    preferred = _preferred_flavors_from_codex_home()
    if preferred:
        order = {flavor: index for index, flavor in enumerate(preferred)}
        candidates = sorted(candidates, key=lambda candidate: order.get(candidate.flavor, len(order)))

    if override:
        matching = [candidate for candidate in candidates if candidate.flavor == override]
        if not matching:
            raise RuntimeError(f"Unsupported OPENTOWER_HUMANIZE_SHELL value: {override}")
        if require_prereqs:
            for candidate in matching:
                if _script_available_in_runtime(candidate, script_name) and _probe_runtime(candidate):
                    return candidate
        else:
            for candidate in matching:
                if _script_available_in_runtime(candidate, script_name):
                    return candidate
        for candidate in matching:
            if _probe_runtime(candidate):
                return candidate
        return matching[0]

    ready_candidates: list[ShellRuntime] = []
    script_only_candidates: list[ShellRuntime] = []
    for candidate in candidates:
        if not _script_available_in_runtime(candidate, script_name):
            continue
        script_only_candidates.append(candidate)
        if _probe_runtime(candidate):
            ready_candidates.append(candidate)

    if require_prereqs and ready_candidates:
        return ready_candidates[0]
    if not require_prereqs and script_only_candidates:
        return script_only_candidates[0]
    if require_prereqs and script_only_candidates:
        return script_only_candidates[0]

    for candidate in candidates:
        if _probe_runtime(candidate):
            return candidate
    if candidates:
        return candidates[0]
    raise RuntimeError("No bash runtime found for humanize commands")


def _humanize_script_env(runtime: ShellRuntime) -> dict[str, str] | None:
    if os.name != "nt" or runtime.flavor != "gitbash":
        return None
    temp_root = Path.home() / ".codex" / "memories" / "tmp"
    temp_root.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    temp_root_text = str(temp_root)
    # Codex workspace-write sandboxes break Git Bash startup on Windows.
    env["HUMANIZE_CODEX_BYPASS_SANDBOX"] = "true"
    env["TMP"] = temp_root_text
    env["TEMP"] = temp_root_text
    env["TMPDIR"] = temp_root_text
    return env


def _shell_command_text(*parts: str) -> str:
    return " ".join(shlex.quote(part) for part in parts if part)


def _run_humanize_script(command_text: str, root: Path, runtime: ShellRuntime) -> int:
    cmd = [*runtime.launcher, command_text]
    proc = subprocess.run(
        cmd,
        cwd=str(root),
        env=_humanize_script_env(runtime),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    def _safe_print(message: str) -> None:
        encoding = sys.stdout.encoding or "utf-8"
        sys.stdout.write(message.encode(encoding, errors="replace").decode(encoding, errors="replace") + "\n")

    if proc.stdout:
        _safe_print(proc.stdout.strip())
    if proc.stderr:
        _safe_print(proc.stderr.strip())
    return proc.returncode


def _start_recovered_run(
    *,
    root: Path,
    layout,
    ctx,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    checkpoint_record: dict[str, Any],
    actor: str,
    lineage_kind: str,
    execute: bool,
    max_tokens: int,
    temperature: float,
    progress_callback: Any | None = None,
) -> tuple[Any, dict[str, Any], Any | None]:
    return shared_start_recovered_run(
        root=root,
        layout=layout,
        ctx=ctx,
        company_cfg=company_cfg,
        skills_cfg=skills_cfg,
        checkpoint_record=checkpoint_record,
        actor=actor,
        lineage_kind=lineage_kind,
        execute=execute,
        max_tokens=max_tokens,
        temperature=temperature,
        progress_callback=progress_callback,
        dispatch_impl=dispatch,
        execute_workflow_impl=execute_workflow,
        kernel_loader=load_or_init_kernel,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="opentower", description="OpenTower CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_hierarchy = sub.add_parser("hierarchy", help="Print company hierarchy")
    _add_company_locator_args(p_hierarchy)

    p_agents = sub.add_parser("agents", help="List agents")
    p_agents.add_argument("--department", "-d")
    _add_company_locator_args(p_agents)

    p_skills = sub.add_parser("skills", help="List skills")
    p_skills.add_argument("--department", "-d")
    _add_company_locator_args(p_skills)

    p_workflow = sub.add_parser("workflow", help="List workflow map by department")
    p_workflow.add_argument("--department", "-d", required=True)
    p_workflow.add_argument("--phase")
    _add_company_locator_args(p_workflow)

    p_budget = sub.add_parser("budget", help="Inspect budget ledgers")
    _add_company_locator_args(p_budget)

    p_performance = sub.add_parser("performance", help="Inspect materialized performance scorecards")
    p_performance.add_argument("--since-utc")
    p_performance.add_argument("--until-utc")
    p_performance.add_argument("--cycle-id")
    p_performance.add_argument("--workflow-type")
    p_performance.add_argument("--role-id")
    p_performance.add_argument("--skill-id")
    p_performance.add_argument("--agent-id")
    p_performance.add_argument("--org-version-id")
    _add_company_locator_args(p_performance)

    p_artifacts = sub.add_parser("artifacts", help="List registered artifacts")
    p_artifacts.add_argument("--type")
    p_artifacts.add_argument("--artifact-id")
    _add_company_locator_args(p_artifacts)

    p_memory = sub.add_parser("memory", help="List memory entries")
    p_memory.add_argument("--layer", choices=["working", "episodic", "semantic", "archive"], required=True)
    _add_company_locator_args(p_memory)

    p_checkpoints = sub.add_parser("checkpoints", help="Inspect authoritative run checkpoints")
    p_checkpoints.add_argument("--run-id")
    p_checkpoints.add_argument("--checkpoint-id")
    _add_company_locator_args(p_checkpoints)

    p_incidents = sub.add_parser("incidents", help="Inspect runtime incidents")
    p_incidents.add_argument("--run-id")
    p_incidents.add_argument("--status")
    p_incidents.add_argument("--severity")
    p_incidents.add_argument("--incident-id")
    _add_company_locator_args(p_incidents)

    p_inspect_run = sub.add_parser("inspect-run", help="Inspect a run outcome with related approvals, artifacts, checkpoints, and incidents")
    p_inspect_run.add_argument("--run-id", required=True)
    _add_company_locator_args(p_inspect_run)

    p_tooling = sub.add_parser("tooling", help="Inspect materialized tool runtime, gates, and resolver preview")
    p_tooling.add_argument("--skill-id")
    p_tooling.add_argument("--tool-id")
    p_tooling.add_argument("--include-definitions", action="store_true")
    _add_company_locator_args(p_tooling)

    p_tooling_remediation = sub.add_parser("tooling-remediation", help="Refresh and inspect governed tooling remediation candidates")
    p_tooling_remediation.add_argument("--actor", required=True)
    p_tooling_remediation.add_argument("--scope-type", choices=["company", "workflow", "skill", "role", "agent"], default="company")
    p_tooling_remediation.add_argument("--scope-id")
    p_tooling_remediation.add_argument("--skill-id")
    p_tooling_remediation.add_argument("--candidate-type")
    p_tooling_remediation.add_argument("--include-proposals", action="store_true")
    _add_company_locator_args(p_tooling_remediation)

    p_review_evidence = sub.add_parser("review-evidence", help="Approve or reject required run evidence")
    p_review_evidence.add_argument("--run-id", required=True)
    p_review_evidence.add_argument("--review-kind", required=True)
    p_review_evidence.add_argument("--reviewer", required=True)
    p_review_evidence.add_argument("--rationale", required=True)
    p_review_evidence.add_argument("--artifact-id", action="append", dest="artifact_ids")
    evidence_group = p_review_evidence.add_mutually_exclusive_group(required=True)
    evidence_group.add_argument("--approve", action="store_true")
    evidence_group.add_argument("--reject", action="store_true")
    _add_company_locator_args(p_review_evidence)

    p_governance = sub.add_parser("governance", help="List governed-write proposals")
    p_governance.add_argument("--status")
    _add_company_locator_args(p_governance)

    p_propose_reorg = sub.add_parser("propose-reorg", help="Create a governed reorg proposal")
    p_propose_reorg.add_argument("--actor", required=True)
    p_propose_reorg.add_argument("--change-type", required=True)
    p_propose_reorg.add_argument("--rationale", required=True)
    p_propose_reorg.add_argument("--changes-file", required=True)
    p_propose_reorg.add_argument("--expected-kpi-impact-file", required=True)
    p_propose_reorg.add_argument("--rollback-plan-file", required=True)
    p_propose_reorg.add_argument("--evidence-scope-type", choices=["company", "workflow", "skill", "role", "agent"], required=True)
    p_propose_reorg.add_argument("--evidence-scope-id")
    p_propose_reorg.add_argument("--since-utc")
    p_propose_reorg.add_argument("--until-utc")
    p_propose_reorg.add_argument("--cycle-id")
    p_propose_reorg.add_argument("--workflow-type")
    p_propose_reorg.add_argument("--role-id")
    p_propose_reorg.add_argument("--skill-id")
    p_propose_reorg.add_argument("--agent-id")
    p_propose_reorg.add_argument("--org-version-id")
    _add_company_locator_args(p_propose_reorg)

    p_approve_reorg = sub.add_parser("approve-reorg", help="Approve or reject a reorg proposal")
    p_approve_reorg.add_argument("--proposal-id", required=True)
    p_approve_reorg.add_argument("--reviewer", required=True)
    p_approve_reorg.add_argument("--rationale", required=True)
    p_approve_reorg.add_argument("--artifact-id", action="append", dest="artifact_ids")
    approve_group = p_approve_reorg.add_mutually_exclusive_group(required=True)
    approve_group.add_argument("--approve", action="store_true")
    approve_group.add_argument("--reject", action="store_true")
    _add_company_locator_args(p_approve_reorg)

    p_apply_reorg = sub.add_parser("apply-reorg", help="Apply an approved reorg proposal")
    p_apply_reorg.add_argument("--proposal-id", required=True)
    p_apply_reorg.add_argument("--actor", required=True)
    _add_company_locator_args(p_apply_reorg)

    p_rollback_reorg = sub.add_parser("rollback-reorg", help="Rollback an applied reorg proposal")
    p_rollback_reorg.add_argument("--proposal-id", required=True)
    p_rollback_reorg.add_argument("--actor", required=True)
    p_rollback_reorg.add_argument("--rationale", required=True)
    _add_company_locator_args(p_rollback_reorg)

    p_org_history = sub.add_parser("org-history", help="Inspect org-version history and reorg proposals")
    p_org_history.add_argument("--include-proposals", action="store_true")
    _add_company_locator_args(p_org_history)

    p_replay = sub.add_parser("replay-checkpoint", help="Dispatch a new run from a stable checkpoint")
    p_replay.add_argument("--checkpoint-id", required=True)
    p_replay.add_argument("--actor", required=True)
    p_replay.add_argument("--execute", action="store_true")
    p_replay.add_argument("--max-tokens", type=int, default=1400)
    p_replay.add_argument("--temperature", type=float, default=0.2)
    _add_provider_override_args(p_replay)
    _add_company_locator_args(p_replay)

    p_resume = sub.add_parser("resume-run", help="Resume from the last recoverable checkpoint of a run")
    p_resume.add_argument("--run-id", required=True)
    p_resume.add_argument("--actor", required=True)
    p_resume.add_argument("--execute", action="store_true")
    p_resume.add_argument("--max-tokens", type=int, default=1400)
    p_resume.add_argument("--temperature", type=float, default=0.2)
    _add_provider_override_args(p_resume)
    _add_company_locator_args(p_resume)

    p_propose = sub.add_parser("propose-write", help="Create a governed write proposal")
    p_propose.add_argument("--subject-type", choices=["policy_record", "budget_record"], required=True)
    p_propose.add_argument("--subject-id", required=True)
    p_propose.add_argument("--actor", required=True)
    p_propose.add_argument("--rationale", required=True)
    p_propose.add_argument("--data-file", required=True)
    p_propose.add_argument("--state")
    _add_company_locator_args(p_propose)

    p_review_write = sub.add_parser("review-write", help="Approve or reject a governed write proposal")
    p_review_write.add_argument("--proposal-id", required=True)
    p_review_write.add_argument("--reviewer", required=True)
    p_review_write.add_argument("--rationale", required=True)
    review_group = p_review_write.add_mutually_exclusive_group(required=True)
    review_group.add_argument("--approve", action="store_true")
    review_group.add_argument("--reject", action="store_true")
    _add_company_locator_args(p_review_write)

    p_apply_write = sub.add_parser("apply-write", help="Apply an approved governed write proposal")
    p_apply_write.add_argument("--proposal-id", required=True)
    p_apply_write.add_argument("--actor", required=True)
    _add_company_locator_args(p_apply_write)

    p_discover = sub.add_parser("discover-architecture", help="Discover the operating-model family for a company brief")
    p_discover.add_argument("--brief-file", required=True)
    p_discover.add_argument("--output")

    p_create = sub.add_parser("create-company", help="Create a company blueprint from a brief")
    p_create.add_argument("--brief-file", required=True)
    p_create.add_argument("--dry-run", action="store_true")
    p_create.add_argument("--output")

    p_instantiate = sub.add_parser("instantiate-company", help="Instantiate a company runtime from a blueprint")
    p_instantiate.add_argument("--blueprint", required=True)
    p_instantiate.add_argument("--company-id")
    p_instantiate.add_argument("--output-dir")

    p_audit = sub.add_parser("platform-audit", help="Write a migration audit for the current repo-global demo runtime")
    p_audit.add_argument("--output")

    p_seeds = sub.add_parser("extract-reference-seeds", help="Extract provisional reference seed packages from current demos")
    p_seeds.add_argument("--output-dir")

    p_fixtures = sub.add_parser("export-reference-fixtures", help="Export deterministic bootstrap fixtures for current demo seeds")
    p_fixtures.add_argument("--output-dir")

    p_run_simulations = sub.add_parser("run-simulations", help="Run the deterministic rollout simulation suite")
    p_run_simulations.add_argument("--family")
    p_run_simulations.add_argument("--manifest-path")

    p_show_rollout = sub.add_parser("show-rollout-gates", help="Inspect rollout activation state and required simulation coverage")
    p_show_rollout.add_argument("--family")
    p_show_rollout.add_argument("--manifest-path")

    p_activate_family = sub.add_parser("activate-family", help="Activate a family after deterministic simulation coverage passes")
    p_activate_family.add_argument("--family", required=True)
    p_activate_family.add_argument("--manifest-path")

    p_refs = sub.add_parser("references", help="List reference packages from the authoritative and bootstrap libraries")
    _add_reference_library_args(p_refs)
    p_refs.add_argument("--level")
    p_refs.add_argument("--family")
    p_refs.add_argument("--include-superseded", action="store_true")
    p_refs.add_argument("--authoritative-only", action="store_true")

    p_show_ref = sub.add_parser("show-reference", help="Show a single reference package")
    p_show_ref.add_argument("--reference-id", required=True)
    p_show_ref.add_argument("--version", type=int)
    _add_reference_library_args(p_show_ref)
    p_show_ref.add_argument("--include-superseded", action="store_true")
    p_show_ref.add_argument("--authoritative-only", action="store_true")

    p_promote_ref = sub.add_parser("promote-reference", help="Store a provisional or promoted reference package from a materialized company")
    p_promote_ref.add_argument("--level", required=True)
    p_promote_ref.add_argument("--reference-id")
    p_promote_ref.add_argument("--signoff-by")
    p_promote_ref.add_argument("--signoff-rationale")
    p_promote_ref.add_argument("--reusable-trait", action="append", dest="reusable_traits")
    p_promote_ref.add_argument("--boundary", action="append", dest="applicability_boundaries")
    p_promote_ref.add_argument("--run-id", action="append", dest="run_ids")
    _add_reference_library_args(p_promote_ref)
    _add_company_locator_args(p_promote_ref)

    p_instance = sub.add_parser("materialize-seed-instance", help="Materialize an instance-scoped company root from a legacy department seed")
    p_instance.add_argument("--department", "-d", required=True)
    p_instance.add_argument("--company-id", required=True)
    p_instance.add_argument("--output-dir")

    p_verify = sub.add_parser("verify-migration-adapter", help="Materialize two seeded companies and verify their roots remain isolated")
    p_verify.add_argument("--department", action="append", dest="departments", required=True)
    p_verify.add_argument("--output-dir")

    p_dispatch = sub.add_parser("dispatch", help="Dispatch a task")
    p_dispatch.add_argument("--department", "-d", required=True)
    p_dispatch.add_argument("--skill", "-s", required=True)
    p_dispatch.add_argument("--objective", "-o", required=True)
    _add_company_locator_args(p_dispatch)
    p_dispatch.add_argument("--execute", action="store_true", help="Execute the workflow via the configured model provider")
    p_dispatch.add_argument("--max-tokens", type=int, default=1400)
    p_dispatch.add_argument("--temperature", type=float, default=0.2)
    _add_provider_override_args(p_dispatch)

    p_console = sub.add_parser("console", help="Start an interactive console with slash commands and natural-language routing")
    _add_company_locator_args(p_console)
    _add_provider_override_args(p_console)

    p_serve_api = sub.add_parser("serve-api", help="Start the JSON control-plane API server")
    p_serve_api.add_argument("--host", default="127.0.0.1")
    p_serve_api.add_argument("--port", type=int, default=8765)

    p_provider_status = sub.add_parser("provider-status", help="Show active model provider execution readiness")
    _add_provider_override_args(p_provider_status)

    p_hv = sub.add_parser("humanize-validate-plan", help="Run humanize plan IO validation")
    p_hv.add_argument("--draft", required=True)
    p_hv.add_argument("--plan", required=True)

    p_hr = sub.add_parser("humanize-setup-rlcr", help="Run humanize RLCR setup")
    p_hr.add_argument("--plan", required=True)
    p_hr.add_argument("--track-plan-file", action="store_true")
    p_hr.add_argument("--skip-impl", action="store_true")
    p_hr.add_argument("--skip-quiz", action="store_true")

    sub.add_parser("humanize-gate", help="Run humanize stop gate")

    return parser


def main(argv: Sequence[str] | None = None, *, apply_startup_defaults: bool = True) -> int:
    root = _repo_root()
    parser = build_parser()
    try:
        args = parser.parse_args(
            _prepare_argv(
                argv,
                parser=parser,
                root=root,
                apply_startup_defaults=apply_startup_defaults,
            )
        )
        if args.command == "provider-status":
            with _temporary_env(_provider_override_env(args)):
                status = provider_status()
            _print_provider_status(status)
            return 0

        if args.command == "console":
            from .interactive_console import ConsoleDefaults, run_console

            return run_console(
                parser=parser,
                command_runner=lambda inner_argv: main(inner_argv, apply_startup_defaults=False),
                defaults=ConsoleDefaults(
                    company_id=str(args.company_id or "").strip() or None,
                    company_root=str(args.company_root or "").strip() or None,
                    provider=str(args.provider or "").strip() or None,
                    model=str(args.model or "").strip() or None,
                    api_base_url=str(args.api_base_url or "").strip() or None,
                    api_key=str(args.api_key or "").strip() or None,
                ),
            )

        if args.command == "serve-api":
            from . import api_server as api_server_mod

            return api_server_mod.main(
                [
                    "--host",
                    str(args.host),
                    "--port",
                    str(args.port),
                    "--repo-root",
                    str(root),
                ]
            )

        if args.command == "humanize-validate-plan":
            try:
                runtime = _detect_shell_runtime("validate-gen-plan-io.sh", require_prereqs=False)
            except RuntimeError as exc:
                print(f"Humanize runtime error: {exc}")
                return 2
            humanize_root = _resolve_humanize_root(runtime.flavor, runtime.launcher)
            script = _humanize_script_path(humanize_root, "validate-gen-plan-io.sh", runtime.flavor)
            draft = _shell_path(root / args.draft, runtime.flavor)
            plan = _shell_path(root / args.plan, runtime.flavor)
            return _run_humanize_script(
                _shell_command_text(script, "--input", draft, "--output", plan),
                root,
                runtime,
            )

        if args.command == "humanize-setup-rlcr":
            if os.name == "nt":
                from .humanize_runtime import HumanizeSetupOptions, setup_rlcr

                return setup_rlcr(
                    root,
                    HumanizeSetupOptions(
                        plan=_repo_relative(args.plan, root),
                        track_plan_file=bool(args.track_plan_file),
                        skip_impl=bool(args.skip_impl),
                        skip_quiz=bool(args.skip_quiz),
                    ),
                )
            try:
                runtime = _detect_shell_runtime("setup-rlcr-loop.sh", require_prereqs=True)
            except RuntimeError as exc:
                print(f"Humanize runtime error: {exc}")
                return 2
            humanize_root = _resolve_humanize_root(runtime.flavor, runtime.launcher)
            script = _humanize_script_path(humanize_root, "setup-rlcr-loop.sh", runtime.flavor)
            plan = _repo_relative(args.plan, root)
            tail = []
            if args.track_plan_file:
                tail.append("--track-plan-file")
            if args.skip_impl:
                tail.append("--skip-impl")
            if args.skip_quiz:
                tail.append("--skip-quiz")
            return _run_humanize_script(_shell_command_text(script, plan, *tail), root, runtime)

        if args.command == "humanize-gate":
            if os.name == "nt":
                from .humanize_runtime import gate_rlcr

                return gate_rlcr(root)
            try:
                runtime = _detect_shell_runtime("rlcr-stop-gate.sh", require_prereqs=True)
            except RuntimeError as exc:
                print(f"Humanize runtime error: {exc}")
                return 2
            humanize_root = _resolve_humanize_root(runtime.flavor, runtime.launcher)
            script = _humanize_script_path(humanize_root, "rlcr-stop-gate.sh", runtime.flavor)
            return _run_humanize_script(_shell_command_text(script), root, runtime)

        company: dict[str, Any] | None = None
        skills_cfg: dict[str, Any] | None = None
        company_runtime_root: Path | None = None
        instance_scoped_commands = {
            "hierarchy",
            "agents",
            "skills",
            "workflow",
            "dispatch",
            "budget",
            "performance",
            "artifacts",
            "memory",
            "checkpoints",
            "incidents",
            "inspect-run",
            "tooling",
            "tooling-remediation",
            "review-evidence",
            "governance",
            "propose-reorg",
            "approve-reorg",
            "apply-reorg",
            "rollback-reorg",
            "org-history",
            "replay-checkpoint",
            "resume-run",
            "propose-write",
            "review-write",
            "apply-write",
            "promote-reference",
        }
        repo_config_commands = instance_scoped_commands | {
            "discover-architecture",
            "create-company",
            "platform-audit",
            "extract-reference-seeds",
            "export-reference-fixtures",
            "run-simulations",
            "show-rollout-gates",
            "activate-family",
            "references",
            "show-reference",
            "materialize-seed-instance",
            "verify-migration-adapter",
        }
        if args.command in instance_scoped_commands and _has_company_locator(args):
            company, skills_cfg, company_runtime_root = _load_dispatch_runtime(
                root=root,
                company_id=args.company_id,
                company_root=args.company_root,
            )
        elif args.command in repo_config_commands:
            company, skills_cfg = _load_repo_configs(root)

        if args.command == "hierarchy":
            print(format_hierarchy(company))
            return 0

        if args.command == "agents":
            _ensure_known_department(company, args.department)
            for agent in list_agents(company, args.department):
                print(agent)
            return 0

        if args.command == "skills":
            _ensure_known_department(company, args.department)
            rows = list_skills(skills_cfg, args.department)
            for row in rows:
                phase = row.get("phase", "-")
                print(f"{row['id']} [{row['department']}/{phase}] -> {row['command']}")
            return 0

        if args.command == "workflow":
            _ensure_known_department(company, args.department)
            rows = list_workflows(skills_cfg, department=args.department, phase=args.phase)
            if not rows:
                print("No workflow entries found.")
                return 0
            for row in rows:
                handoff = " -> ".join(row.get("handoff_chain", [])) or "-"
                escalation = " -> ".join(row.get("escalation_path", [])) or "-"
                checks = ", ".join(row.get("acceptance_checks", [])) or "-"
                print(f"{row['id']} [{row.get('phase', '-')}]")
                print(f"  summary: {row.get('summary', '-')}")
                print(f"  command: {row.get('command', '-')}")
                print(f"  handoff: {handoff}")
                print(f"  escalation: {escalation}")
                print(f"  checks: {checks}")
            return 0

        if args.command == "budget":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            rows = budget_report(ctx)
            if not rows:
                print("No budget records found.")
                return 0
            for row in rows:
                print(
                    f"{row['scope']}:{row['scope_id']} {row['resource_type']}: "
                    f"usage={row['current_usage']}/{row['limit']} state={row['state']} tier={row['policy_tier']}"
                )
            return 0

        if args.command == "performance":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            rows = performance_report(
                ctx,
                since_utc=args.since_utc,
                until_utc=args.until_utc,
                cycle_id=args.cycle_id,
                workflow_type=args.workflow_type,
                role_id=args.role_id,
                skill_id=args.skill_id,
                agent_id=args.agent_id,
                org_version_id=args.org_version_id,
            )
            if not rows:
                print("No performance scorecards found.")
                return 0
            for row in rows:
                print(
                    f"scope={row['scope_type']} id={row['scope_id']} "
                    f"throughput={row['throughput']:.1f} "
                    f"evidence={row['evidence_completion_rate']:.2f} "
                    f"quality={row['quality_pass_rate']:.2f} "
                    f"budget_burn={row['budget_burn']:.2f} "
                    f"handoff={row['handoff_quality']:.2f} "
                    f"confidence={row['confidence']:.2f}"
                )
                kpi_contribution = row.get("kpi_contribution", {})
                print(
                    "  kpi="
                    f"runs={kpi_contribution.get('run_count', 0)} "
                    f"tokens={kpi_contribution.get('token_usage', 0.0)} "
                    f"turns={kpi_contribution.get('turn_count', 0)} "
                    f"artifacts={kpi_contribution.get('artifact_count', 0)} "
                    f"checks={kpi_contribution.get('acceptance_check_count', 0)}"
                )
                source_runs = ", ".join(row.get("source_run_ids", [])) or "-"
                source_artifacts = ", ".join(row.get("source_artifact_ids", [])) or "-"
                print(f"  source_runs={source_runs}")
                print(f"  source_artifacts={source_artifacts}")
            return 0

        if args.command == "artifacts":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            if args.artifact_id:
                print(json.dumps(inspect_artifact_lifecycle(ctx, artifact_id=args.artifact_id), ensure_ascii=False, indent=2, sort_keys=True))
                return 0
            rows = list_registered_artifacts(ctx)
            if args.type:
                rows = [row for row in rows if row.get("artifact_type") == args.type]
            if not rows:
                print("No artifacts found.")
                return 0
            for row in rows:
                print(f"{row['artifact_id']} [{row['artifact_type']}/{row['state']}] -> {row['storage_path']}")
            return 0

        if args.command == "memory":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            rows = list_memory_entries(ctx, layer=args.layer)
            if not rows:
                print("No memory entries found.")
                return 0
            for row in rows:
                source_ids = ", ".join(row.get("source_record_ids", [])) or "-"
                print(f"{row['memory_id']} [{row['state']}] -> sources: {source_ids}")
            return 0

        if args.command == "checkpoints":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            if args.checkpoint_id:
                print(json.dumps(inspect_checkpoint(ctx, checkpoint_id=args.checkpoint_id), ensure_ascii=False, indent=2, sort_keys=True))
                return 0
            rows = list_checkpoints(ctx, run_id=args.run_id)
            if not rows:
                print("No checkpoints found.")
                return 0
            for row in rows:
                data = row.get("data", {})
                print(
                    f"{data['checkpoint_id']} [{data['checkpoint_kind']}] "
                    f"run={data['run_id']} recoverable={str(bool(data['recoverable'])).lower()} "
                    f"completion={data['completion_state']}"
                )
            return 0

        if args.command == "incidents":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            if args.incident_id:
                print(json.dumps(inspect_incident(ctx, incident_id=args.incident_id), ensure_ascii=False, indent=2, sort_keys=True))
                return 0
            rows = list_incidents(ctx, run_id=args.run_id, status=args.status, severity=args.severity)
            if not rows:
                print("No incidents found.")
                return 0
            for row in rows:
                data = row.get("data", {})
                print(
                    f"{data['incident_id']} [{data['severity']}/{data['category']}/{data['status']}] "
                    f"run={data.get('run_id') or '-'} checkpoint={data.get('checkpoint_id') or '-'} "
                    f"root_cause={data['root_cause']}"
                )
            return 0

        if args.command == "inspect-run":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            print(json.dumps(inspect_run(ctx, run_id=args.run_id), ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "tooling":
            if not _has_company_locator(args):
                raise ValueError("tooling requires --company-id or --company-root")
            runtime_bundle = RuntimeBundle(
                company_cfg=company,
                skills_cfg=skills_cfg,
                runtime_root=company_runtime_root,
                tooling=company.get("tooling") if isinstance(company.get("tooling"), dict) else None,
            )
            print(
                json.dumps(
                    shared_inspect_tooling(
                        root=root,
                        runtime=runtime_bundle,
                        skill_id=str(args.skill_id or "").strip() or None,
                        tool_id=str(args.tool_id or "").strip() or None,
                        include_definitions=bool(args.include_definitions),
                    ),
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "tooling-remediation":
            if not _has_company_locator(args):
                raise ValueError("tooling-remediation requires --company-id or --company-root")
            runtime_bundle = RuntimeBundle(
                company_cfg=company,
                skills_cfg=skills_cfg,
                runtime_root=company_runtime_root,
            )
            print(
                json.dumps(
                    shared_inspect_tooling_remediation(
                        root=root,
                        actor=str(args.actor).strip(),
                        runtime=runtime_bundle,
                        scope_type=str(args.scope_type or "").strip() or "company",
                        scope_id=str(args.scope_id or "").strip() or None,
                        skill_id=str(args.skill_id or "").strip() or None,
                        candidate_type=str(args.candidate_type or "").strip() or None,
                        include_proposals=bool(args.include_proposals),
                    ),
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "review-evidence":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            payload = review_run_outcome(
                ctx,
                run_id=args.run_id,
                reviewer=args.reviewer,
                rationale=args.rationale,
                review_kind=args.review_kind,
                reviewed_artifact_ids=args.artifact_ids or [],
                approve=bool(args.approve),
            )
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "governance":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            rows = list_governance_proposals(ctx)
            if args.status:
                rows = [row for row in rows if str(row.get("status", "")) == args.status]
            if not rows:
                print("No governance proposals found.")
                return 0
            for row in rows:
                print(
                    f"{row['proposal_id']} [{row['status']}] "
                    f"{row['subject_type']}:{row['subject_id']} proposer={row['actor']}"
                )
            return 0

        if args.command == "propose-reorg":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            proposal = propose_reorg(
                ctx,
                actor=args.actor,
                change_type=args.change_type,
                rationale=args.rationale,
                expected_kpi_impact=_json_payload_from_arg(args.expected_kpi_impact_file, root),
                rollback_plan=_json_payload_from_arg(args.rollback_plan_file, root),
                changes=_json_payload_from_arg(args.changes_file, root),
                evidence_scope_type=args.evidence_scope_type,
                evidence_scope_id=args.evidence_scope_id,
                since_utc=args.since_utc,
                until_utc=args.until_utc,
                cycle_id=args.cycle_id,
                workflow_type=args.workflow_type,
                role_id=args.role_id,
                skill_id=args.skill_id,
                agent_id=args.agent_id,
                org_version_id=args.org_version_id,
            )
            print(f"proposal_id: {proposal['proposal_id']}")
            print(f"approval_state: {proposal['approval_state']}")
            print(f"confidence: {proposal['confidence']}")
            print(f"proposed_org_version_id: {proposal['proposed_org_version_id']}")
            return 0

        if args.command == "approve-reorg":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            proposal = review_reorg_proposal(
                ctx,
                proposal_id=args.proposal_id,
                reviewer=args.reviewer,
                rationale=args.rationale,
                approve=bool(args.approve),
                reviewed_artifact_ids=args.artifact_ids or [],
            )
            print(f"proposal_id: {proposal['proposal_id']}")
            print(f"approval_state: {proposal['approval_state']}")
            return 0

        if args.command == "apply-reorg":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            proposal = apply_reorg(
                ctx,
                proposal_id=args.proposal_id,
                actor=args.actor,
            )
            print(f"proposal_id: {proposal['proposal_id']}")
            print(f"status: {proposal['status']}")
            print(f"proposed_org_version_id: {proposal['proposed_org_version_id']}")
            return 0

        if args.command == "rollback-reorg":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            proposal = rollback_reorg(
                ctx,
                proposal_id=args.proposal_id,
                actor=args.actor,
                rationale=args.rationale,
            )
            print(f"proposal_id: {proposal['proposal_id']}")
            print(f"status: {proposal['status']}")
            print(f"rollback_org_version_id: {proposal['rollback_org_version_id']}")
            return 0

        if args.command == "org-history":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            if args.include_proposals:
                rows = list_reorg_proposals(ctx)
                if not rows:
                    print("No reorg proposals found.")
                    return 0
                for row in rows:
                    print(
                        f"{row['proposal_id']} [{row['status']}] "
                        f"{row['current_org_version_id']} -> {row['proposed_org_version_id']} "
                        f"type={row['change_type']} confidence={row.get('confidence', 0.0)}"
                    )
                return 0
            rows = list_org_history(ctx)
            if not rows:
                print("No org history found.")
                return 0
            for row in rows:
                print(
                    f"{row['org_version_id']} [{row['status']}] "
                    f"parent={row.get('parent_org_version_id') or '-'} "
                    f"change={row.get('change_type', '-')}"
                )
            return 0

        if args.command == "replay-checkpoint":
            if not company_runtime_root:
                raise ValueError("replay-checkpoint requires --company-root or --company-id for a materialized company runtime")
            layout = instance_runtime_layout(company_runtime_root)
            ctx = load_or_init_kernel(layout, company)
            checkpoint_record = inspect_checkpoint(ctx, checkpoint_id=args.checkpoint_id)
            provider_overrides = _provider_override_env(args)
            with _temporary_env(provider_overrides):
                result, lineage, execution = _start_recovered_run(
                    root=root,
                    layout=layout,
                    ctx=ctx,
                    company_cfg=company,
                    skills_cfg=skills_cfg,
                    checkpoint_record=checkpoint_record,
                    actor=args.actor,
                    lineage_kind="replay",
                    execute=bool(args.execute),
                    max_tokens=args.max_tokens,
                    temperature=args.temperature,
                    progress_callback=_make_execution_progress_callback() if args.execute else None,
                )
            checkpoint_data = checkpoint_record.get("data", {})
            print(f"source_checkpoint_id: {checkpoint_data.get('checkpoint_id')}")
            print(f"source_run_id: {checkpoint_data.get('run_id')}")
            print(f"replay_lineage_id: {lineage.get('record_id') or lineage.get('data', {}).get('lineage_id')}")
            print(f"new_run_id: {result.run_id}")
            if execution is not None:
                with _temporary_env(provider_overrides):
                    status = provider_status()
                print(f"execution_provider: {status.provider}")
                print(f"execution_model: {status.configured_model}")
                print(f"transcript_file: {execution.transcript_file}")
                print(f"final_output_file: {execution.final_output_file}")
                print(f"group_chat_file: {execution.group_chat_file}")
            return 0

        if args.command == "resume-run":
            if not company_runtime_root:
                raise ValueError("resume-run requires --company-root or --company-id for a materialized company runtime")
            layout = instance_runtime_layout(company_runtime_root)
            ctx = load_or_init_kernel(layout, company)
            checkpoint_record = latest_recoverable_checkpoint(ctx, run_id=args.run_id)
            provider_overrides = _provider_override_env(args)
            with _temporary_env(provider_overrides):
                result, lineage, execution = _start_recovered_run(
                    root=root,
                    layout=layout,
                    ctx=ctx,
                    company_cfg=company,
                    skills_cfg=skills_cfg,
                    checkpoint_record=checkpoint_record,
                    actor=args.actor,
                    lineage_kind="resume",
                    execute=bool(args.execute),
                    max_tokens=args.max_tokens,
                    temperature=args.temperature,
                    progress_callback=_make_execution_progress_callback() if args.execute else None,
                )
            checkpoint_data = checkpoint_record.get("data", {})
            print(f"source_checkpoint_id: {checkpoint_data.get('checkpoint_id')}")
            print(f"source_run_id: {checkpoint_data.get('run_id')}")
            print(f"resume_lineage_id: {lineage.get('record_id') or lineage.get('data', {}).get('lineage_id')}")
            print(f"new_run_id: {result.run_id}")
            if execution is not None:
                with _temporary_env(provider_overrides):
                    status = provider_status()
                print(f"execution_provider: {status.provider}")
                print(f"execution_model: {status.configured_model}")
                print(f"transcript_file: {execution.transcript_file}")
                print(f"final_output_file: {execution.final_output_file}")
                print(f"group_chat_file: {execution.group_chat_file}")
            return 0

        if args.command == "propose-write":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            proposal = propose_governance_change(
                ctx,
                subject_type=args.subject_type,
                subject_id=args.subject_id,
                actor=args.actor,
                rationale=args.rationale,
                data=_json_payload_from_arg(args.data_file, root),
                proposed_state=args.state,
            )
            print(f"proposal_id: {proposal['proposal_id']}")
            print(f"status: {proposal['status']}")
            return 0

        if args.command == "review-write":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            proposal = review_governance_proposal(
                ctx,
                proposal_id=args.proposal_id,
                reviewer=args.reviewer,
                rationale=args.rationale,
                approve=bool(args.approve),
                reviewed_artifact_ids=[],
            )
            print(f"proposal_id: {proposal['proposal_id']}")
            print(f"status: {proposal['status']}")
            return 0

        if args.command == "apply-write":
            layout = instance_runtime_layout(company_runtime_root) if company_runtime_root else repo_runtime_layout(root)
            ctx = load_or_init_kernel(layout, company)
            proposal = apply_governance_proposal(
                ctx,
                proposal_id=args.proposal_id,
                actor=args.actor,
            )
            print(f"proposal_id: {proposal['proposal_id']}")
            print(f"status: {proposal['status']}")
            return 0

        if args.command == "discover-architecture":
            brief = load_brief(path_from_user_input(args.brief_file, root=root))
            payload = discover_company_architecture(
                root=root,
                brief=brief,
                company_cfg=company,
                skills_cfg=skills_cfg,
            )
            if args.output:
                output_path = path_from_user_input(args.output, root=root)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "create-company":
            if not args.dry_run:
                raise ValueError("create-company currently requires --dry-run")
            brief = load_brief(path_from_user_input(args.brief_file, root=root))
            payload = build_company_blueprint(
                root=root,
                brief=brief,
                company_cfg=company,
                skills_cfg=skills_cfg,
            )
            if args.output:
                output_path = path_from_user_input(args.output, root=root)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "instantiate-company":
            blueprint_path = path_from_user_input(args.blueprint, root=root)
            blueprint = json.loads(blueprint_path.read_text(encoding="utf-8"))
            output_root = _optional_user_path(args.output_dir, root)
            company_root = instantiate_company_from_blueprint(
                root=root,
                blueprint=blueprint,
                output_root=output_root,
                company_id=args.company_id,
            )
            print(f"instance_root: {company_root.as_posix()}")
            return 0

        if args.command == "platform-audit":
            output_path = _optional_user_path(args.output, root)
            written = write_migration_audit(
                root=root,
                company_cfg=company,
                skills_cfg=skills_cfg,
                output_path=output_path,
            )
            print(f"migration_audit: {written.as_posix()}")
            return 0

        if args.command == "extract-reference-seeds":
            output_dir = _optional_user_path(args.output_dir, root)
            written = write_reference_seed_packages(
                root=root,
                company_cfg=company,
                skills_cfg=skills_cfg,
                output_dir=output_dir,
            )
            print(f"reference_seed_count: {len(written) - 1}")
            for path in written:
                print(path.as_posix())
            return 0

        if args.command == "export-reference-fixtures":
            output_dir = _optional_user_path(args.output_dir, root)
            written = write_reference_fixtures(
                root=root,
                company_cfg=company,
                skills_cfg=skills_cfg,
                output_dir=output_dir,
            )
            print(f"reference_fixture_count: {len([path for path in written if path.name == 'fixture-manifest.json'])}")
            for path in written:
                print(path.as_posix())
            return 0

        if args.command == "run-simulations":
            payload = run_simulations(
                root,
                family_id=args.family,
                manifest_path=args.manifest_path,
            )
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "show-rollout-gates":
            payload = show_rollout_gates(
                root,
                manifest_path=args.manifest_path,
                family_id=args.family,
            )
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "activate-family":
            payload = activate_family(
                root,
                family_id=args.family,
                manifest_path=args.manifest_path,
            )
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "references":
            entries = combined_reference_entries(
                root=root,
                company_cfg=company,
                skills_cfg=skills_cfg,
                library_root=args.library_root,
                reference_file=args.reference_file,
                include_superseded=args.include_superseded,
            )
            if args.authoritative_only:
                entries = [entry for entry in entries if str(entry.get("source_kind", "")).strip() == "authoritative_library"]
            if args.level:
                normalized_level = normalize_reference_level(args.level)
                entries = [entry for entry in entries if str(entry.get("reference_level", "")).strip() == normalized_level]
            if args.family:
                entries = [entry for entry in entries if str(entry.get("proposed_family", "")).strip() == str(args.family).strip()]
            print(
                json.dumps(
                    {
                        "library_root": reference_library_root(root, args.library_root).as_posix(),
                        "reference_count": len(entries),
                        "references": entries,
                    },
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "show-reference":
            payload = find_reference_entry(
                root=root,
                reference_id=args.reference_id,
                version=args.version,
                library_root=args.library_root,
                reference_file=args.reference_file,
                include_bootstrap=not args.authoritative_only,
                include_reference_file=not args.authoritative_only,
                company_cfg=company,
                skills_cfg=skills_cfg,
                include_superseded=args.include_superseded,
            )
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "promote-reference":
            if not _has_company_locator(args):
                raise ValueError("promote-reference requires --company-id or --company-root")
            resolved_company_root = resolve_materialized_company_root(
                root=root,
                company_id=args.company_id,
                company_root=Path(args.company_root) if args.company_root else None,
            )
            payload = build_reference_package_from_company(
                root=root,
                company_root=resolved_company_root,
                reference_id=args.reference_id,
                level=args.level,
                signoff_by=args.signoff_by,
                signoff_rationale=args.signoff_rationale,
                reusable_traits=args.reusable_traits,
                applicability_boundaries=args.applicability_boundaries,
                run_ids=args.run_ids,
            )
            stored = store_reference_snapshot(
                root=root,
                reference_payload=payload,
                library_root=args.library_root,
            )
            print(
                json.dumps(
                    {
                        "library_root": reference_library_root(root, args.library_root).as_posix(),
                        "reference": stored,
                    },
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "materialize-seed-instance":
            _ensure_known_department(company, args.department)
            output_root = _optional_user_path(args.output_dir, root)
            instance_root = materialize_legacy_department_instance(
                root=root,
                company_cfg=company,
                skills_cfg=skills_cfg,
                department_id=args.department,
                company_id=args.company_id,
                output_root=output_root,
            )
            print(f"instance_root: {instance_root.as_posix()}")
            return 0

        if args.command == "verify-migration-adapter":
            output_root = _optional_user_path(args.output_dir, root)
            instance_roots = []
            for department_id in args.departments:
                _ensure_known_department(company, department_id)
                instance_roots.append(
                    materialize_legacy_department_instance(
                        root=root,
                        company_cfg=company,
                        skills_cfg=skills_cfg,
                        department_id=department_id,
                        company_id=f"verify-{department_id}",
                        output_root=output_root,
                    )
                )
            payload = verify_materialized_instances(instance_roots)
            print(f"instance_count: {payload['instance_count']}")
            print(f"unique_roots: {str(payload['unique_roots']).lower()}")
            print(f"required_dirs_present: {str(payload['required_dirs_present']).lower()}")
            for path in payload["roots"]:
                print(path)
            return 0

        if args.command == "dispatch":
            _ensure_known_department(company, args.department)
            runtime_bundle = RuntimeBundle(
                company_cfg=company,
                skills_cfg=skills_cfg,
                runtime_root=company_runtime_root,
            )
            if args.execute:
                provider_overrides = _provider_override_env(args)
                with _temporary_env(provider_overrides):
                    status = provider_status()
                    print(f"execution_provider: {status.provider}")
                    print(f"execution_model: {status.configured_model}")
                    dispatch_bundle = dispatch_and_maybe_execute(
                        root=root,
                        department=args.department,
                        skill_id=args.skill,
                        objective=args.objective,
                        runtime=runtime_bundle,
                        execute=True,
                        max_tokens=args.max_tokens,
                        temperature=args.temperature,
                        progress_callback=_make_execution_progress_callback(),
                        dispatch_impl=dispatch,
                        execute_workflow_impl=execute_workflow,
                        kernel_loader=load_or_init_kernel,
                    )
            else:
                dispatch_bundle = dispatch_and_maybe_execute(
                    root=root,
                    department=args.department,
                    skill_id=args.skill,
                    objective=args.objective,
                    runtime=runtime_bundle,
                    execute=False,
                    dispatch_impl=dispatch,
                    execute_workflow_impl=execute_workflow,
                    kernel_loader=load_or_init_kernel,
                )
            result = dispatch_bundle.dispatch_result
            print(f"run_id: {result.run_id}")
            print(f"department: {result.department}")
            print(f"skill: {result.skill_id}")
            print(f"phase: {result.phase}")
            if result.selected_family:
                print(f"selected_family: {result.selected_family}")
                print(f"loop_id: {result.loop_id}")
                print(f"stage_id: {result.stage_id}")
                print(f"cycle_id: {result.cycle_id}")
            print(f"agents: {', '.join(result.agents)}")
            print(f"handoff: {' -> '.join(result.handoff_chain)}")
            print(f"escalation: {' -> '.join(result.escalation_path)}")
            print(f"checks: {', '.join(result.acceptance_checks)}")
            print(f"log_file: {result.log_file}")
            if args.execute:
                execution = dispatch_bundle.execution_result
                if execution is None:
                    raise RuntimeError("Dispatch execution did not return workflow outputs.")
                print(f"transcript_file: {execution.transcript_file}")
                print(f"final_output_file: {execution.final_output_file}")
                print(f"group_chat_file: {execution.group_chat_file}")
            return 0
    except ValueError as exc:
        print(f"Input error: {exc}")
        return 2
    except ConfigError as exc:
        print(f"Config error: {exc}")
        return 2
    except ProviderError as exc:
        print(f"Provider error: {exc}")
        return 2
    except OSError as exc:
        print(f"Runtime error: {exc}")
        return 1

    print(f"Unknown command: {args.command}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
