from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from . import llm_gateway as llm_gateway_mod
from .llm_gateway import ProviderError
from .auth_runtime import RUNTIME_OVERRIDE_ENV, RUNTIME_OVERRIDE_KEYS_ENV
from .collaboration_kernel import (
    DEFAULT_BUDGET_LIMITS,
    PerformanceFilters,
    apply_reorg,
    apply_governance_proposal,
    budget_report,
    inspect_artifact_lifecycle,
    inspect_checkpoint,
    inspect_incident,
    inspect_run,
    latest_recoverable_checkpoint,
    list_checkpoints,
    list_incidents,
    list_org_history,
    list_governance_proposals,
    list_reorg_proposals,
    list_memory_entries,
    list_registered_artifacts,
    load_kernel,
    load_or_init_kernel,
    materialize_performance_ledger,
    performance_report,
    propose_reorg,
    propose_governance_change,
    review_reorg_proposal,
    review_governance_proposal,
    review_run_outcome,
    rollback_reorg,
    update_budget_definition,
)
from .company_builder import build_company_blueprint, discover_company_architecture, instantiate_company_from_blueprint
from .company_operator import list_company_instances, operator_chat, operator_status
from .config_loader import ConfigError, validate_repository_integrity
from .engine import list_skills
from .path_compat import path_from_user_input
from .reference_library import (
    build_reference_package_from_company,
    combined_reference_entries,
    find_reference_entry,
    normalize_reference_level,
    reference_library_root,
    store_reference_snapshot,
)
from .live_events import RunEventStore
from .live_runs import AsyncRunRegistry, bundle_runtime_layout
from .rollout_control import activate_family, show_rollout_gates
from .runtime_layout import instance_runtime_layout, repo_runtime_layout
from .runtime_service import (
    dispatch_and_maybe_execute,
    inspect_tooling,
    inspect_tooling_remediation,
    load_dispatch_runtime,
    load_repo_configs,
    skill_config,
    start_recovered_run,
)
from .simulation_suite import run_simulations


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


AGENT_ACTIVE_COMPLETION_STATES = {"queued", "running", "in_progress", "active"}
AGENT_BLOCKED_COMPLETION_STATES = {"blocked", "failed", "error", "cancelled"}
AGENT_WARNING_REVIEW_STATES = {"changes_requested", "rejected", "pending", "needs_review", "escalated"}
AGENT_RECENT_ACTIVITY_WINDOW = timedelta(hours=36)


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _normalize_query(params: dict[str, list[str]]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for key, values in params.items():
        cleaned = [value for value in values if value != ""]
        if not cleaned:
            continue
        normalized[key] = cleaned[0] if len(cleaned) == 1 else cleaned
    return normalized


def _string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None:
        return []
    text = str(value).strip()
    return [text] if text else []


def _bool_value(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _required_bool_value(payload: dict[str, Any], field: str) -> bool:
    if field not in payload or payload.get(field) is None:
        raise ValueError(f"Missing required boolean field: {field}")
    value = payload.get(field)
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean field: {field}")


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


def _parse_utc_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _path_is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def _open_folder(path: Path) -> None:
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
        return
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
        return
    subprocess.Popen(["xdg-open", str(path)])


PROVIDER_OVERRIDE_FIELDS = ("provider", "model", "api_base_url", "api_key")


def _reject_provider_override_fields(payload: dict[str, Any]) -> None:
    supplied = [field for field in PROVIDER_OVERRIDE_FIELDS if str(payload.get(field, "") or "").strip()]
    if supplied:
        raise ValueError(
            "HTTP API provider/model/API-key overrides are not accepted. "
            "Configure model access in the monorepo root auth.json."
        )


@contextmanager
def _temporary_env(overrides: dict[str, str]):
    if not overrides:
        yield
        return
    sentinel = object()
    previous: dict[str, object] = {}
    active_overrides = {
        **overrides,
        RUNTIME_OVERRIDE_ENV: "1",
        RUNTIME_OVERRIDE_KEYS_ENV: ",".join(sorted(overrides)),
    }
    for key, value in active_overrides.items():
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

def _optional_path(root: Path, value: Any) -> Path | None:
    if value in (None, ""):
        return None
    return path_from_user_input(str(value), root=root)


def _company_locator(data: dict[str, Any]) -> tuple[str | None, str | None]:
    company_id = str(data.get("company_id", "")).strip() or None
    company_root = str(data.get("company_root", "")).strip() or None
    return company_id, company_root


def _require_instance_runtime(root: Path, data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], Path]:
    company_id, company_root = _company_locator(data)
    if not company_id and not company_root:
        raise ValueError("company_id or company_root is required for instance-scoped API calls")
    return load_dispatch_runtime(root=root, company_id=company_id, company_root=company_root)


def _load_kernel_runtime(
    root: Path,
    data: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], Path | None]:
    company_id, company_root = _company_locator(data)
    if company_id or company_root:
        return load_dispatch_runtime(root=root, company_id=company_id, company_root=company_root)
    company_cfg, skills_cfg = load_repo_configs(root)
    return company_cfg, skills_cfg, None


def _load_kernel_context(
    root: Path,
    data: dict[str, Any],
    *,
    initialize: bool = True,
) -> tuple[Any, dict[str, Any], dict[str, Any], Path | None]:
    company_cfg, skills_cfg, runtime_root = _load_kernel_runtime(root, data)
    kernel_loader = load_or_init_kernel if initialize else load_kernel
    if runtime_root is not None:
        ctx = kernel_loader(instance_runtime_layout(runtime_root), company_cfg)
    else:
        ctx = kernel_loader(repo_runtime_layout(root), company_cfg)
    return ctx, company_cfg, skills_cfg, runtime_root


def _scope_metadata(
    *,
    repo_root: Path,
    ctx: Any,
    company_cfg: dict[str, Any],
    runtime_root: Path | None,
) -> dict[str, Any]:
    company = company_cfg.get("company", {})
    return {
        "repo_root": repo_root.as_posix(),
        "mode": "instance" if runtime_root is not None else "repo-global",
        "company_root": runtime_root.as_posix() if runtime_root is not None else None,
        "company_id": str(company.get("company_id", "")).strip() or str(ctx.company_id).strip(),
        "org_version_id": str(ctx.org_version_id).strip(),
    }


def _department_name_map(company_cfg: dict[str, Any]) -> dict[str, str]:
    rows = company_cfg.get("departments", [])
    if not isinstance(rows, list):
        return {}
    return {
        str(row.get("id", "")).strip(): str(row.get("name", "")).strip()
        for row in rows
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }


def _workflow_entries(
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    *,
    department: str | None = None,
    phase: str | None = None,
) -> list[dict[str, Any]]:
    department_names = _department_name_map(company_cfg)
    rows = list_skills(skills_cfg, department=department)
    if phase:
        rows = [row for row in rows if str(row.get("phase", "")).strip() == phase]
    entries: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        department_id = str(row.get("department", "")).strip()
        phase_id = str(row.get("phase", "")).strip()
        skill_id = str(row.get("id", "")).strip()
        default_agents = _string_list(row.get("default_agents"))
        handoff_chain = _string_list(row.get("handoff_chain"))
        escalation_path = _string_list(row.get("escalation_path"))
        stage_id = str(row.get("stage_id", "")).strip() or phase_id or "dispatch"
        entries.append(
            {
                "skill_id": skill_id,
                "department": department_id,
                "department_name": department_names.get(department_id, department_id),
                "phase": phase_id,
                "summary": str(row.get("summary", "")).strip(),
                "command": str(row.get("command", "")).strip(),
                "default_agents": default_agents,
                "handoff_chain": handoff_chain,
                "escalation_path": escalation_path,
                "agent_count": len(set(default_agents + handoff_chain + escalation_path)),
                "acceptance_checks": _string_list(row.get("acceptance_checks")),
                "output": _string_list(row.get("output")),
                "selected_family": str(row.get("selected_family", "")).strip() or None,
                "loop_id": str(row.get("loop_id", "")).strip() or f"{department_id}:{stage_id}",
                "stage_id": stage_id,
                "stage_required_artifacts": _string_list(row.get("stage_required_artifacts")),
                "stage_required_reviews": _string_list(row.get("stage_required_reviews")),
            }
        )
    return entries


def _department_entries(company_cfg: dict[str, Any], skills_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    workflows_by_department: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in _workflow_entries(company_cfg, skills_cfg):
        workflows_by_department[str(row.get("department", "")).strip()].append(row)
    rows = company_cfg.get("departments", [])
    if not isinstance(rows, list):
        return []
    entries: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        department_id = str(row.get("id", "")).strip()
        if not department_id:
            continue
        owner = str(row.get("owner", "")).strip()
        agents = _string_list(row.get("agents")) or ([owner] if owner else [])
        workflows = workflows_by_department.get(department_id, [])
        entries.append(
            {
                "department_id": department_id,
                "name": str(row.get("name", "")).strip() or department_id,
                "label": department_id.upper(),
                "owner": owner,
                "agents": agents,
                "agent_count": len(agents),
                "skills": [str(item.get("skill_id", "")).strip() for item in workflows if str(item.get("skill_id", "")).strip()],
                "workflow_count": len(workflows),
                "default_skill_id": str(workflows[0].get("skill_id", "")).strip() if workflows else None,
                "goals": _string_list(row.get("goals")),
                "interfaces": row.get("interfaces", {}) if isinstance(row.get("interfaces"), dict) else {},
            }
        )
    return entries


def _agent_entries(
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    *,
    department: str | None = None,
    performance_scorecards: list[dict[str, Any]] | None = None,
    activity_index: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    performance_index = {
        str(row.get("scope_id", "")).strip(): row
        for row in (performance_scorecards or [])
        if isinstance(row, dict) and str(row.get("scope_type", "")).strip() == "agent" and str(row.get("scope_id", "")).strip()
    }

    for department_row in company_cfg.get("departments", []):
        if not isinstance(department_row, dict):
            continue
        department_id = str(department_row.get("id", "")).strip()
        owner = str(department_row.get("owner", "")).strip()
        agents = _string_list(department_row.get("agents")) or ([owner] if owner else [])
        for agent_id in agents:
            bucket = entries.setdefault(
                agent_id,
                {
                    "agent_id": agent_id,
                    "departments": [],
                    "owner_departments": [],
                    "default_skill_ids": [],
                    "handoff_skill_ids": [],
                    "escalation_skill_ids": [],
                },
            )
            if department_id and department_id not in bucket["departments"]:
                bucket["departments"].append(department_id)
            if department_id and owner == agent_id and department_id not in bucket["owner_departments"]:
                bucket["owner_departments"].append(department_id)

    for skill_row in skills_cfg.get("skills", []):
        if not isinstance(skill_row, dict):
            continue
        department_id = str(skill_row.get("department", "")).strip()
        skill_id = str(skill_row.get("id", "")).strip()
        if department and department_id != department:
            continue
        for key, target_key in (
            ("default_agents", "default_skill_ids"),
            ("handoff_chain", "handoff_skill_ids"),
            ("escalation_path", "escalation_skill_ids"),
        ):
            for agent_id in _string_list(skill_row.get(key)):
                bucket = entries.setdefault(
                    agent_id,
                    {
                        "agent_id": agent_id,
                        "departments": [department_id] if department_id else [],
                        "owner_departments": [],
                        "default_skill_ids": [],
                        "handoff_skill_ids": [],
                        "escalation_skill_ids": [],
                    },
                )
                if department_id and department_id not in bucket["departments"]:
                    bucket["departments"].append(department_id)
                bucket[target_key].append(skill_id)

    output: list[dict[str, Any]] = []
    for agent_id, row in sorted(entries.items(), key=lambda item: item[0]):
        if department and department not in row["departments"]:
            continue
        workflow_ids = sorted(
            {
                skill_id
                for skill_id in (
                    list(row["default_skill_ids"])
                    + list(row["handoff_skill_ids"])
                    + list(row["escalation_skill_ids"])
                )
                if skill_id
            }
        )
        performance = performance_index.get(agent_id, {})
        activity = (activity_index or {}).get(agent_id, {})
        output.append(
            {
                "agent_id": agent_id,
                "departments": sorted(set(row["departments"])),
                "owner_departments": sorted(set(row["owner_departments"])),
                "is_department_owner": bool(row["owner_departments"]),
                "default_skill_ids": sorted(set(row["default_skill_ids"])),
                "handoff_skill_ids": sorted(set(row["handoff_skill_ids"])),
                "escalation_skill_ids": sorted(set(row["escalation_skill_ids"])),
                "workflow_ids": workflow_ids,
                "workflow_count": len(workflow_ids),
                "throughput": _float_value(performance.get("throughput"), 0.0),
                "quality_pass_rate": _float_value(performance.get("quality_pass_rate"), 0.0),
                "evidence_completion_rate": _float_value(performance.get("evidence_completion_rate"), 0.0),
                "budget_burn": _float_value(performance.get("budget_burn"), 0.0),
                "handoff_quality": _float_value(performance.get("handoff_quality"), 0.0),
                "confidence": _float_value(performance.get("confidence"), 0.0),
                "source_run_ids": _string_list(performance.get("source_run_ids")),
                "current_state": str(activity.get("current_state", "idle")).strip() or "idle",
                "last_seen_run_id": str(activity.get("last_seen_run_id", "")).strip() or None,
                "last_seen_at_utc": str(activity.get("last_seen_at_utc", "")).strip() or None,
                "last_seen_department_id": str(activity.get("last_seen_department_id", "")).strip() or None,
                "last_seen_department_name": str(activity.get("last_seen_department_name", "")).strip() or None,
                "last_seen_skill_id": str(activity.get("last_seen_skill_id", "")).strip() or None,
                "last_seen_phase": str(activity.get("last_seen_phase", "")).strip() or None,
                "recent_review_status": str(activity.get("recent_review_status", "")).strip() or None,
                "recent_completion_state": str(activity.get("recent_completion_state", "")).strip() or None,
            }
        )
    return output


def _artifact_run_id(artifact: dict[str, Any]) -> str:
    lineage = artifact.get("lineage", [])
    rows = lineage if isinstance(lineage, list) else [lineage]
    for row in rows:
        if not isinstance(row, dict):
            continue
        run_id = str(row.get("run_id", "")).strip()
        if run_id:
            return run_id
    return ""


def _run_entries(
    *,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    performance_entries: list[dict[str, Any]],
    incidents: list[dict[str, Any]],
    limit: int | None = None,
) -> list[dict[str, Any]]:
    skills_index = {
        str(row.get("id", "")).strip(): row
        for row in skills_cfg.get("skills", [])
        if isinstance(row, dict) and str(row.get("id", "")).strip()
    }
    department_names = _department_name_map(company_cfg)
    incident_counts: dict[str, int] = defaultdict(int)
    for row in incidents:
        if not isinstance(row, dict):
            continue
        run_id = str(row.get("data", {}).get("run_id", "")).strip()
        if run_id:
            incident_counts[run_id] += 1

    entries: list[dict[str, Any]] = []
    for row in performance_entries:
        if not isinstance(row, dict):
            continue
        run_id = str(row.get("run_id", "")).strip()
        if not run_id:
            continue
        skill_id = str(row.get("skill_id", "")).strip()
        skill_row = skills_index.get(skill_id, {})
        department_id = str(skill_row.get("department", "")).strip()
        phase = str(skill_row.get("phase", "")).strip() or str(row.get("workflow_type", "")).strip()
        entries.append(
            {
                "run_id": run_id,
                "department": department_id,
                "department_name": department_names.get(department_id, department_id),
                "skill_id": skill_id,
                "phase": phase,
                "completion_state": str(row.get("completion_state", "")).strip(),
                "review_status": str(row.get("review_status", "")).strip(),
                "created_at_utc": str(row.get("created_at_utc", "")).strip(),
                "updated_at_utc": str(row.get("updated_at_utc", "")).strip(),
                "artifact_count": _int_value(row.get("artifact_count"), 0),
                "incident_count": incident_counts.get(run_id, 0),
                "agent_ids": _string_list(row.get("agent_ids")),
                "turn_count": _int_value(row.get("turn_count"), 0),
                "token_usage": _float_value(row.get("token_usage"), 0.0),
            }
        )
    entries.sort(
        key=lambda row: (
            str(row.get("updated_at_utc", "")).strip(),
            str(row.get("created_at_utc", "")).strip(),
            str(row.get("run_id", "")).strip(),
        ),
        reverse=True,
    )
    if limit is not None and limit >= 0:
        return entries[:limit]
    return entries


def _artifact_summary(artifacts: list[dict[str, Any]], *, limit: int = 6) -> dict[str, Any]:
    by_type: dict[str, int] = defaultdict(int)
    recent: list[dict[str, Any]] = []
    sorted_rows = sorted(
        (row for row in artifacts if isinstance(row, dict)),
        key=lambda row: (
            str(row.get("registered_at_utc", "")).strip(),
            str(row.get("artifact_id", "")).strip(),
        ),
        reverse=True,
    )
    for row in sorted_rows:
        artifact_type = str(row.get("artifact_type", "")).strip() or "unknown"
        by_type[artifact_type] += 1
    for row in sorted_rows[:limit]:
        recent.append(
            {
                "artifact_id": str(row.get("artifact_id", "")).strip(),
                "artifact_type": str(row.get("artifact_type", "")).strip() or "unknown",
                "run_id": _artifact_run_id(row),
                "state": str(row.get("state", row.get("lifecycle_state", ""))).strip(),
                "registered_at_utc": str(row.get("registered_at_utc", "")).strip(),
            }
        )
    return {
        "count": len(sorted_rows),
        "by_type": dict(sorted(by_type.items())),
        "recent": recent,
    }


def _outputs_layout(repo_root: Path, data: dict[str, Any]) -> Any:
    company_id, company_root = _company_locator(data)
    if company_id == "repo-global":
        company_id = None
    if company_id or company_root:
        _company_cfg, _skills_cfg, runtime_root = load_dispatch_runtime(
            root=repo_root,
            company_id=company_id,
            company_root=company_root,
        )
        if runtime_root is not None:
            return instance_runtime_layout(runtime_root)
    return repo_runtime_layout(repo_root)


def _output_file_kind(path: Path) -> str:
    name = path.name
    if "-tooling-" in name:
        return "tool_evidence"
    if name.startswith("run-") and path.suffix.lower() == ".md":
        return "final_output"
    return "artifact"


def _output_run_id(path: Path) -> str | None:
    stem = path.stem
    if "-tooling-" in stem:
        stem = stem.split("-tooling-", 1)[0]
    match = re.match(r"^(run-\d{8}-\d{6}-[A-Za-z0-9]+)", stem)
    return match.group(1) if match else None


def _output_file_entry(path: Path, output_dir: Path) -> dict[str, Any]:
    stat = path.stat()
    modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
    return {
        "name": path.name,
        "path": path.as_posix(),
        "relative_path": path.relative_to(output_dir).as_posix(),
        "kind": _output_file_kind(path),
        "run_id": _output_run_id(path),
        "size_bytes": stat.st_size,
        "modified_at_utc": modified.isoformat(),
    }


def _output_file_entries(output_dir: Path, layout_root: Path) -> list[dict[str, Any]]:
    if not _path_is_relative_to(output_dir, layout_root):
        raise ValueError("Resolved output directory is outside the selected runtime root.")
    if not output_dir.exists():
        return []
    files = [
        path
        for path in output_dir.iterdir()
        if path.is_file() and not path.name.startswith(".")
    ]
    return sorted(
        (_output_file_entry(path, output_dir) for path in files),
        key=lambda row: str(row.get("modified_at_utc", "")),
        reverse=True,
    )


def _outputs_payload(repo_root: Path, data: dict[str, Any]) -> dict[str, Any]:
    layout = _outputs_layout(repo_root, data)
    output_dir = layout.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    if not _path_is_relative_to(output_dir, layout.root):
        raise ValueError("Resolved output directory is outside the selected runtime root.")
    limit = max(1, min(_int_value(data.get("limit"), 80), 300))
    entries = _output_file_entries(output_dir, layout.root)
    return {
        "mode": layout.mode,
        "company_root": layout.company_root.as_posix() if layout.company_root else None,
        "output_dir": output_dir.as_posix(),
        "entries": entries[:limit],
        "total_count": len(entries),
    }


def _outputs_summary_entry(repo_root: Path, company: dict[str, Any]) -> dict[str, Any]:
    entry = {
        "company_id": str(company.get("company_id", "")).strip() or "repo-global",
        "company_name": str(company.get("company_name", "")).strip() or "OpenTower",
        "company_root": str(company.get("company_root", "")).strip() or None,
        "mode": str(company.get("mode", "")).strip() or "instance",
        "output_dir": None,
        "total_count": 0,
        "latest_output_modified_at_utc": None,
        "latest_output_name": None,
        "error": None,
    }
    try:
        locator = {"company_root": entry["company_root"]} if entry["company_root"] else {"company_id": entry["company_id"]}
        layout = _outputs_layout(repo_root, locator)
        output_dir = layout.output_dir.resolve()
        if not _path_is_relative_to(output_dir, layout.root):
            raise ValueError("Resolved output directory is outside the selected runtime root.")
        entries = _output_file_entries(output_dir, layout.root)
        latest = entries[0] if entries else None
        entry.update(
            {
                "company_root": layout.company_root.as_posix() if layout.company_root else entry["company_root"],
                "output_dir": output_dir.as_posix(),
                "total_count": len(entries),
                "latest_output_modified_at_utc": latest.get("modified_at_utc") if latest else None,
                "latest_output_name": latest.get("name") if latest else None,
            }
        )
    except (ConfigError, OSError, ValueError) as exc:
        entry["error"] = str(exc)
    return entry


def _outputs_summary_payload(repo_root: Path, data: dict[str, Any]) -> dict[str, Any]:
    include_reference = _bool_value(data.get("include_reference"), False)
    companies = list_company_instances(repo_root, include_reference=include_reference)
    entries = [_outputs_summary_entry(repo_root, company) for company in companies]
    return {
        "entries": entries,
        "company_count": len(entries),
        "total_count": sum(_int_value(row.get("total_count"), 0) for row in entries),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def _open_outputs_folder_payload(repo_root: Path, data: dict[str, Any]) -> dict[str, Any]:
    payload = _outputs_payload(repo_root, data)
    output_dir = Path(str(payload["output_dir"])).resolve()
    _open_folder(output_dir)
    return {
        "opened": True,
        "output_dir": output_dir.as_posix(),
        "total_count": payload["total_count"],
    }


def _model_test_payload(data: dict[str, Any]) -> dict[str, Any]:
    _reject_provider_override_fields(data)
    status = llm_gateway_mod.model_status_payload()
    prompt = str(data.get("prompt", "")).strip() or "Reply with OK."
    response = llm_gateway_mod.chat_completion(
        system="You are an OpenTower model connectivity check. Reply briefly.",
        user_text=prompt,
        max_tokens=_int_value(data.get("max_tokens"), 64),
        temperature=_float_value(data.get("temperature"), 0.0),
    )
    return {
        "status": "ok",
        "provider": status["provider"],
        "configured_model": status["configured_model"],
        "response_model": response.model,
        "reply": response.text,
        "usage": response.usage,
    }


def _incident_summary(incidents: list[dict[str, Any]]) -> dict[str, Any]:
    by_severity: dict[str, int] = defaultdict(int)
    open_count = 0
    for row in incidents:
        if not isinstance(row, dict):
            continue
        data = row.get("data", {})
        if not isinstance(data, dict):
            data = {}
        severity = str(data.get("severity", "")).strip() or "unknown"
        status = str(data.get("status", "")).strip() or "open"
        by_severity[severity] += 1
        if status not in {"resolved", "closed"}:
            open_count += 1
    return {
        "count": len([row for row in incidents if isinstance(row, dict)]),
        "open_count": open_count,
        "by_severity": dict(sorted(by_severity.items())),
    }


def _budget_summary(budgets: list[dict[str, Any]]) -> dict[str, Any]:
    company_rows = [
        {
            "resource_type": str(row.get("resource_type", "")).strip(),
            "limit": _float_value(row.get("limit"), 0.0),
            "current_usage": _float_value(row.get("current_usage"), 0.0),
            "state": str(row.get("state", "")).strip(),
            "policy_tier": str(row.get("policy_tier", "")).strip(),
        }
        for row in budgets
        if isinstance(row, dict) and str(row.get("scope", "")).strip() == "company"
    ]
    blocking = [
        row
        for row in company_rows
        if str(row.get("state", "")).strip() in {"gated", "stopped"}
    ]
    return {
        "resources": sorted(company_rows, key=lambda row: str(row.get("resource_type", "")).strip()),
        "blocking_count": len(blocking),
    }


def _company_budget_entries(ctx: Any, *, persist: bool) -> list[dict[str, Any]]:
    return [
        row for row in budget_report(ctx, seed_defaults=True, persist=persist)
        if isinstance(row, dict) and str(row.get("scope", "")).strip() == "company"
    ]


def _require_budget_resource_type(payload: dict[str, Any]) -> str:
    resource_type = str(payload.get("resource_type", "")).strip()
    if not resource_type:
        raise ValueError("Missing required field: resource_type")
    if resource_type not in DEFAULT_BUDGET_LIMITS:
        allowed = ", ".join(sorted(DEFAULT_BUDGET_LIMITS))
        raise ValueError(f"Unsupported budget resource_type: {resource_type}. Allowed: {allowed}")
    return resource_type


def _find_company_budget_entry(ctx: Any, resource_type: str) -> dict[str, Any]:
    for row in _company_budget_entries(ctx, persist=True):
        if str(row.get("resource_type", "")).strip() == resource_type:
            return row
    raise ValueError(f"Missing company budget record for resource_type: {resource_type}")


def _budget_mutation_actor(ctx: Any, row: dict[str, Any], payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    owner_role = str(row.get("owner_role", "")).strip() or str(getattr(ctx, "owner_role", "")).strip()
    requested_by = str(payload.get("actor", "")).strip() or "frontend-budget-panel"
    provenance = {
        "source": "frontend_budget_panel",
        "requested_by": requested_by,
        "reason": str(payload.get("reason", "")).strip() or "Budget setting changed from the control panel.",
    }
    return owner_role, provenance


def _budget_response(
    *,
    repo_root: Path,
    ctx: Any,
    company_cfg: dict[str, Any],
    runtime_root: Path | None,
    updated: dict[str, Any] | None = None,
) -> dict[str, Any]:
    entries = budget_report(ctx, seed_defaults=True, persist=True)
    return {
        **_scope_metadata(repo_root=repo_root, ctx=ctx, company_cfg=company_cfg, runtime_root=runtime_root),
        "entries": entries,
        "company_entries": [
            row for row in entries
            if isinstance(row, dict) and str(row.get("scope", "")).strip() == "company"
        ],
        "defaults": dict(DEFAULT_BUDGET_LIMITS),
        "updated": updated,
    }


def _update_budget_from_api(repo_root: Path, body: dict[str, Any]) -> dict[str, Any]:
    ctx, company_cfg, _skills_cfg, runtime_root = _load_kernel_context(repo_root, body, initialize=True)
    resource_type = _require_budget_resource_type(body)
    current = _find_company_budget_entry(ctx, resource_type)
    changes: dict[str, Any] = {}
    if "limit" in body:
        limit = _float_value(body.get("limit"), 0.0)
        if limit <= 0:
            raise ValueError("Budget limit must be greater than zero.")
        changes["limit"] = round(limit, 4)
    if _bool_value(body.get("reset_usage"), False):
        changes["current_usage"] = 0.0
    if not changes:
        raise ValueError("Budget update requires limit and/or reset_usage.")
    actor, provenance = _budget_mutation_actor(ctx, current, body)
    updated = update_budget_definition(
        ctx,
        budget_id=str(current.get("budget_id", "")).strip(),
        actor=actor,
        changes=changes,
        provenance=provenance,
    )
    return _budget_response(repo_root=repo_root, ctx=ctx, company_cfg=company_cfg, runtime_root=runtime_root, updated=updated)


def _reset_budget_from_api(repo_root: Path, body: dict[str, Any]) -> dict[str, Any]:
    ctx, company_cfg, _skills_cfg, runtime_root = _load_kernel_context(repo_root, body, initialize=True)
    resource_type = _require_budget_resource_type(body)
    current = _find_company_budget_entry(ctx, resource_type)
    changes: dict[str, Any] = {"current_usage": 0.0}
    if _bool_value(body.get("reset_limit"), False):
        changes["limit"] = DEFAULT_BUDGET_LIMITS[resource_type]
    actor, provenance = _budget_mutation_actor(ctx, current, body)
    provenance["reset_limit"] = bool(changes.get("limit") is not None)
    updated = update_budget_definition(
        ctx,
        budget_id=str(current.get("budget_id", "")).strip(),
        actor=actor,
        changes=changes,
        provenance=provenance,
    )
    return _budget_response(repo_root=repo_root, ctx=ctx, company_cfg=company_cfg, runtime_root=runtime_root, updated=updated)


def _agent_activity_index(
    run_entries: list[dict[str, Any]],
    *,
    reference_time_utc: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    reference_time = reference_time_utc or datetime.now(timezone.utc)
    index: dict[str, dict[str, Any]] = {}
    for row in run_entries:
        if not isinstance(row, dict):
            continue
        run_id = str(row.get("run_id", "")).strip()
        department_id = str(row.get("department", "")).strip()
        department_name = str(row.get("department_name", "")).strip()
        skill_id = str(row.get("skill_id", "")).strip()
        phase = str(row.get("phase", "")).strip()
        review_status = str(row.get("review_status", "")).strip()
        completion_state = str(row.get("completion_state", "")).strip()
        incident_count = _int_value(row.get("incident_count"), 0)
        last_seen_at = str(row.get("updated_at_utc", "")).strip() or str(row.get("created_at_utc", "")).strip()
        last_seen_dt = _parse_utc_datetime(last_seen_at)
        is_recent = last_seen_dt is not None and (reference_time - last_seen_dt) <= AGENT_RECENT_ACTIVITY_WINDOW

        current_state = "idle"
        if incident_count > 0 or completion_state in AGENT_BLOCKED_COMPLETION_STATES:
            current_state = "blocked"
        elif completion_state in AGENT_ACTIVE_COMPLETION_STATES:
            current_state = "active"
        elif review_status in AGENT_WARNING_REVIEW_STATES:
            current_state = "warning"
        elif run_id and is_recent:
            current_state = "recent"

        for agent_id in _string_list(row.get("agent_ids")):
            if agent_id in index:
                continue
            index[agent_id] = {
                "current_state": current_state,
                "last_seen_run_id": run_id or None,
                "last_seen_at_utc": last_seen_at or None,
                "last_seen_department_id": department_id or None,
                "last_seen_department_name": department_name or None,
                "last_seen_skill_id": skill_id or None,
                "last_seen_phase": phase or None,
                "recent_review_status": review_status or None,
                "recent_completion_state": completion_state or None,
            }
    return index


def _scorecard_summary(row: dict[str, Any]) -> dict[str, Any]:
    time_window = row.get("time_window", {}) if isinstance(row.get("time_window"), dict) else {}
    return {
        "scope_id": str(row.get("scope_id", "")).strip(),
        "scope_type": str(row.get("scope_type", "")).strip(),
        "throughput": _float_value(row.get("throughput"), 0.0),
        "quality_pass_rate": _float_value(row.get("quality_pass_rate"), 0.0),
        "evidence_completion_rate": _float_value(row.get("evidence_completion_rate"), 0.0),
        "budget_burn": _float_value(row.get("budget_burn"), 0.0),
        "handoff_quality": _float_value(row.get("handoff_quality"), 0.0),
        "confidence": _float_value(row.get("confidence"), 0.0),
        "kpi_contribution": row.get("kpi_contribution", {}),
        "matched_run_count": _int_value(time_window.get("matched_run_count"), 0),
        "from_utc": str(time_window.get("from_utc", "")).strip() or None,
        "to_utc": str(time_window.get("to_utc", "")).strip() or None,
    }


def _performance_summary(
    scorecards: list[dict[str, Any]],
    *,
    agent_activity_index: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    company_row = next(
        (
            row for row in scorecards
            if isinstance(row, dict) and str(row.get("scope_type", "")).strip() == "company"
        ),
        None,
    )
    top_agents = sorted(
        [
            {
                **_scorecard_summary(row),
                **((agent_activity_index or {}).get(str(row.get("scope_id", "")).strip(), {})),
            }
            for row in scorecards
            if isinstance(row, dict) and str(row.get("scope_type", "")).strip() == "agent"
        ],
        key=lambda row: (
            _float_value(row.get("throughput"), 0.0),
            _float_value(row.get("quality_pass_rate"), 0.0),
            _float_value(row.get("confidence"), 0.0),
            str(row.get("scope_id", "")).strip(),
        ),
        reverse=True,
    )[:5]
    top_workflows = sorted(
        [
            _scorecard_summary(row)
            for row in scorecards
            if isinstance(row, dict) and str(row.get("scope_type", "")).strip() == "workflow"
        ],
        key=lambda row: (
            _float_value(row.get("throughput"), 0.0),
            _float_value(row.get("quality_pass_rate"), 0.0),
            _float_value(row.get("confidence"), 0.0),
            str(row.get("scope_id", "")).strip(),
        ),
        reverse=True,
    )[:5]
    return {
        "company": _scorecard_summary(company_row) if isinstance(company_row, dict) else None,
        "top_agents": top_agents,
        "top_workflows": top_workflows,
    }


def _company_payload(
    *,
    repo_root: Path,
    ctx: Any,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    runtime_root: Path | None,
) -> dict[str, Any]:
    company = company_cfg.get("company", {})
    return {
        **_scope_metadata(repo_root=repo_root, ctx=ctx, company_cfg=company_cfg, runtime_root=runtime_root),
        "company": {
            "name": str(company.get("name", "OpenTower")).strip() or "OpenTower",
            "mode": str(company.get("mode", "")).strip() or None,
            "family": str(company.get("family", "")).strip() or None,
        },
        "layers": company_cfg.get("layers", []) if isinstance(company_cfg.get("layers"), list) else [],
        "coordination": company_cfg.get("coordination", {}) if isinstance(company_cfg.get("coordination"), dict) else {},
        "departments": _department_entries(company_cfg, skills_cfg),
    }


def _overview_payload(repo_root: Path, query: dict[str, Any]) -> dict[str, Any]:
    ctx, company_cfg, skills_cfg, runtime_root = _load_kernel_context(repo_root, query, initialize=False)
    performance_payload = materialize_performance_ledger(
        ctx,
        filters=PerformanceFilters(),
        persist=False,
    )
    performance_entries = performance_payload.get("entries", [])
    if not isinstance(performance_entries, list):
        performance_entries = []
    performance_scorecards = performance_payload.get("scorecards", [])
    if not isinstance(performance_scorecards, list):
        performance_scorecards = []
    budgets = budget_report(ctx, seed_defaults=True, persist=False)
    incidents = list_incidents(ctx)
    artifacts = list_registered_artifacts(ctx)
    workflows = _workflow_entries(company_cfg, skills_cfg)
    departments = _department_entries(company_cfg, skills_cfg)
    run_limit = max(_int_value(query.get("limit"), 6), 0)
    all_runs = _run_entries(
        company_cfg=company_cfg,
        skills_cfg=skills_cfg,
        performance_entries=performance_entries,
        incidents=incidents,
        limit=None,
    )
    reference_time_utc = _parse_utc_datetime(performance_payload.get("generated_at_utc")) or datetime.now(timezone.utc)
    agent_activity_index = _agent_activity_index(all_runs, reference_time_utc=reference_time_utc)
    agents = _agent_entries(
        company_cfg,
        skills_cfg,
        performance_scorecards=performance_scorecards,
        activity_index=agent_activity_index,
    )
    department_run_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for run_row in all_runs:
        department_id = str(run_row.get("department", "")).strip()
        if department_id:
            department_run_index[department_id].append(run_row)
    enriched_departments: list[dict[str, Any]] = []
    for row in departments:
        department_id = str(row.get("department_id", "")).strip()
        runs = department_run_index.get(department_id, [])
        latest_run = runs[0] if runs else {}
        enriched_departments.append(
            {
                **row,
                "run_count": len(runs),
                "active_run_count": len(
                    [
                        run_row for run_row in runs
                        if str(run_row.get("completion_state", "")).strip() not in {"completed", "blocked"}
                    ]
                ),
                "artifact_count": sum(_int_value(run_row.get("artifact_count"), 0) for run_row in runs),
                "incident_count": sum(_int_value(run_row.get("incident_count"), 0) for run_row in runs),
                "latest_run_id": str(latest_run.get("run_id", "")).strip() or None,
            }
        )
    by_phase: dict[str, int] = defaultdict(int)
    for row in workflows:
        phase = str(row.get("phase", "")).strip() or "unknown"
        by_phase[phase] += 1
    artifact_summary = _artifact_summary(artifacts)
    incident_summary = _incident_summary(incidents)
    return {
        "status": "ok",
        **_scope_metadata(repo_root=repo_root, ctx=ctx, company_cfg=company_cfg, runtime_root=runtime_root),
        "generated_at_utc": str(performance_payload.get("generated_at_utc", "")).strip() or None,
        "company": _company_payload(
            repo_root=repo_root,
            ctx=ctx,
            company_cfg=company_cfg,
            skills_cfg=skills_cfg,
            runtime_root=runtime_root,
        )["company"],
        "departments": enriched_departments,
        "workflows": {
            "count": len(workflows),
            "by_phase": dict(sorted(by_phase.items())),
            "entries": workflows,
        },
        "latest_runs": all_runs[:run_limit],
        "budget": _budget_summary(budgets),
        "performance": _performance_summary(performance_scorecards, agent_activity_index=agent_activity_index),
        "artifacts": artifact_summary,
        "incidents": incident_summary,
        "counts": {
            "departments": len(departments),
            "workflows": len(workflows),
            "agents": len(agents),
            "runs": len(all_runs),
            "artifacts": _int_value(artifact_summary.get("count"), 0),
            "incidents": _int_value(incident_summary.get("count"), 0),
        },
    }


def _dispatch_response_payload(execution_bundle: Any) -> dict[str, Any]:
    result = execution_bundle.dispatch_result
    response: dict[str, Any] = {
        "run_id": result.run_id,
        "department": result.department,
        "skill_id": result.skill_id,
        "phase": result.phase,
        "selected_family": result.selected_family,
        "loop_id": result.loop_id,
        "stage_id": result.stage_id,
        "cycle_id": result.cycle_id,
        "agents": result.agents,
        "handoff_chain": result.handoff_chain,
        "escalation_path": result.escalation_path,
        "acceptance_checks": result.acceptance_checks,
        "log_file": str(result.log_file),
        "company_root": execution_bundle.runtime.runtime_root.as_posix() if execution_bundle.runtime.runtime_root else None,
    }
    if execution_bundle.execution_result is not None:
        execution = execution_bundle.execution_result
        response["execution"] = {
            "transcript_file": str(execution.transcript_file),
            "final_output_file": str(execution.final_output_file),
            "group_chat_file": str(execution.group_chat_file),
        }
    return response


def _event_layout_for_query(repo_root: Path, query: dict[str, Any]) -> Any:
    _company_cfg, _skills_cfg, runtime_root = _load_kernel_runtime(repo_root, query)
    if runtime_root is not None:
        return instance_runtime_layout(runtime_root)
    return repo_runtime_layout(repo_root)


def _parse_run_event_path(path: str) -> tuple[str, str] | None:
    parts = [part for part in path.strip("/").split("/") if part]
    if len(parts) == 3 and parts[0] == "runs" and parts[2] == "events":
        return unquote(parts[1]), "stream"
    if len(parts) == 4 and parts[0] == "runs" and parts[2] == "events" and parts[3] == "snapshot":
        return unquote(parts[1]), "snapshot"
    return None


def _last_sse_sequence(value: Any) -> int:
    text = str(value or "").strip()
    if not text:
        return 0
    if ":" in text:
        text = text.rsplit(":", 1)[-1]
    return _int_value(text, 0)


def _sse_event_bytes(event: dict[str, Any]) -> bytes:
    event_name = str(event.get("event", "message")).strip() or "message"
    event_id = str(event.get("event_id", "")).strip()
    payload = json.dumps(event, ensure_ascii=False, sort_keys=True)
    lines: list[str] = []
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_name}")
    for line in payload.splitlines() or ["{}"]:
        lines.append(f"data: {line}")
    return ("\n".join(lines) + "\n\n").encode("utf-8")


def _prepare_dispatch_result(
    *,
    root: Path,
    payload: dict[str, Any],
    event_store: RunEventStore | None = None,
    job_registry: AsyncRunRegistry | None = None,
) -> dict[str, Any]:
    company_id, company_root = _company_locator(payload)
    execute = _bool_value(payload.get("execute"), False)
    async_execute = execute and _bool_value(payload.get("async"), False)
    _reject_provider_override_fields(payload)
    env_overrides: dict[str, str] = {}
    if async_execute:
        if event_store is None or job_registry is None:
            raise ValueError("async dispatch is not available")
        with _temporary_env(env_overrides):
            execution_bundle = dispatch_and_maybe_execute(
                root=root,
                department=str(payload["department"]).strip(),
                skill_id=str(payload["skill_id"]).strip(),
                objective=str(payload["objective"]).strip(),
                company_id=company_id,
                company_root=company_root,
                execute=False,
                max_tokens=_int_value(payload.get("max_tokens"), 1400),
                temperature=_float_value(payload.get("temperature"), 0.2),
            )
        result = execution_bundle.dispatch_result
        layout = bundle_runtime_layout(root, execution_bundle)
        event_store.register_run(run_id=result.run_id, layout=layout)
        event_store.append(
            run_id=result.run_id,
            event="dispatch_completed",
            payload={
                "department": result.department,
                "skill_id": result.skill_id,
                "phase": result.phase,
                "stage_id": result.stage_id,
                "loop_id": result.loop_id,
                "turn_count": len(result.handoff_chain),
            },
            layout=layout,
        )
        job = job_registry.start_execution(
            repo_root=root,
            execution_bundle=execution_bundle,
            env_overrides=env_overrides,
            max_tokens=_int_value(payload.get("max_tokens"), 1400),
            temperature=_float_value(payload.get("temperature"), 0.2),
        )
        response = _dispatch_response_payload(execution_bundle)
        response["job"] = job
        response["status"] = job["status"]
        response["events_url"] = f"/runs/{result.run_id}/events"
        response["snapshot_url"] = f"/runs/{result.run_id}/events/snapshot"
        return response

    with _temporary_env(env_overrides):
        execution_bundle = dispatch_and_maybe_execute(
            root=root,
            department=str(payload["department"]).strip(),
            skill_id=str(payload["skill_id"]).strip(),
            objective=str(payload["objective"]).strip(),
            company_id=company_id,
            company_root=company_root,
            execute=execute,
            max_tokens=_int_value(payload.get("max_tokens"), 1400),
            temperature=_float_value(payload.get("temperature"), 0.2),
        )
    return _dispatch_response_payload(execution_bundle)


def _handler_factory(repo_root: Path) -> type[BaseHTTPRequestHandler]:
    event_store = RunEventStore()
    job_registry = AsyncRunRegistry(event_store=event_store, temporary_env=_temporary_env)

    class OpentowerApiHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def _read_body(self) -> dict[str, Any]:
            length = _int_value(self.headers.get("Content-Length"), 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            if not raw:
                return {}
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("JSON request body must be an object")
            return payload

        def _write(self, status: int, payload: dict[str, Any]) -> None:
            blob = _json_bytes(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(blob)))
            self.end_headers()
            self.wfile.write(blob)

        def _write_sse(self, *, run_id: str, query: dict[str, Any]) -> None:
            layout = _event_layout_for_query(repo_root, query)
            event_store.register_run(run_id=run_id, layout=layout)
            last_event_id = query.get("last_event_id") or self.headers.get("Last-Event-ID")
            after_sequence = _last_sse_sequence(last_event_id)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            while True:
                events = event_store.wait_for_events(
                    run_id=run_id,
                    after_sequence=after_sequence,
                    timeout=15.0,
                )
                if not events:
                    snapshot = event_store.snapshot(run_id=run_id)
                    if snapshot.status in {"completed", "failed"}:
                        return
                    heartbeat = {
                        "event_id": f"{run_id}:heartbeat:{after_sequence}",
                        "sequence": after_sequence,
                        "run_id": run_id,
                        "event": "heartbeat",
                        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                        "status": snapshot.status,
                    }
                    try:
                        self.wfile.write(_sse_event_bytes(heartbeat))
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        return
                    continue
                for event in events:
                    after_sequence = max(after_sequence, _int_value(event.get("sequence"), after_sequence))
                    try:
                        self.wfile.write(_sse_event_bytes(event))
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        return
                    if str(event.get("event", "")).strip() in {"run_completed", "run_failed"}:
                        return

        def _handle(self, method: str) -> None:
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = _normalize_query(parse_qs(parsed.query, keep_blank_values=False))
            try:
                event_route = _parse_run_event_path(path)
                if method == "GET" and event_route is not None and event_route[1] == "stream":
                    self._write_sse(run_id=event_route[0], query=query)
                    return
                body = self._read_body() if method == "POST" else {}
                payload = self._dispatch(method=method, path=path, query=query, body=body)
                self._write(200, payload)
            except KeyError as exc:
                missing = str(exc.args[0]).strip() if exc.args else "field"
                self._write(400, {"error": f"Missing required field: {missing}"})
            except ValueError as exc:
                self._write(400, {"error": str(exc)})
            except ConfigError as exc:
                self._write(400, {"error": str(exc)})
            except ProviderError as exc:
                self._write(502, {"error": str(exc)})
            except OSError as exc:
                self._write(500, {"error": str(exc)})

        def _dispatch(self, *, method: str, path: str, query: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
            if method == "GET" and path == "/health":
                return {"status": "ok", "repo_root": repo_root.as_posix()}

            if method == "GET" and path == "/overview":
                return _overview_payload(repo_root, query)

            if method == "GET" and path == "/companies":
                return {"entries": list_company_instances(repo_root, include_reference=not _bool_value(query.get("instances_only"), False))}

            if method == "GET" and path in {"/model/status", "/provider-status"}:
                return llm_gateway_mod.model_status_payload()

            if method == "POST" and path == "/model/test":
                return _model_test_payload(body)

            if method == "GET" and path == "/company":
                ctx, company_cfg, skills_cfg, runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                return _company_payload(
                    repo_root=repo_root,
                    ctx=ctx,
                    company_cfg=company_cfg,
                    skills_cfg=skills_cfg,
                    runtime_root=runtime_root,
                )

            if method == "GET" and path == "/operator":
                return operator_status(repo_root, query, initialize=True)

            if method == "POST" and path == "/operator/chat":
                _reject_provider_override_fields(body)

                def dispatch_handler(dispatch_payload: dict[str, Any]) -> dict[str, Any]:
                    return _prepare_dispatch_result(
                        root=repo_root,
                        payload=dispatch_payload,
                        event_store=event_store,
                        job_registry=job_registry,
                    )

                return operator_chat(
                    repo_root,
                    body,
                    dispatch_handler=dispatch_handler,
                )

            if method == "GET" and path == "/workflows":
                ctx, company_cfg, skills_cfg, runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                return {
                    **_scope_metadata(repo_root=repo_root, ctx=ctx, company_cfg=company_cfg, runtime_root=runtime_root),
                    "entries": _workflow_entries(
                        company_cfg,
                        skills_cfg,
                        department=str(query.get("department", "")).strip() or None,
                        phase=str(query.get("phase", "")).strip() or None,
                    ),
                }

            if method == "GET" and path == "/agents":
                ctx, company_cfg, skills_cfg, runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                performance_payload = materialize_performance_ledger(
                    ctx,
                    filters=PerformanceFilters(),
                    persist=False,
                )
                performance_entries = performance_payload.get("entries", [])
                if not isinstance(performance_entries, list):
                    performance_entries = []
                performance_scorecards = performance_payload.get("scorecards", [])
                if not isinstance(performance_scorecards, list):
                    performance_scorecards = []
                department_filter = str(query.get("department", "")).strip() or None
                incidents = list_incidents(ctx)
                run_entries = _run_entries(
                    company_cfg=company_cfg,
                    skills_cfg=skills_cfg,
                    performance_entries=performance_entries,
                    incidents=incidents,
                    limit=None,
                )
                if department_filter:
                    run_entries = [
                        row for row in run_entries
                        if str(row.get("department", "")).strip() == department_filter
                    ]
                reference_time_utc = _parse_utc_datetime(performance_payload.get("generated_at_utc")) or datetime.now(timezone.utc)
                activity_index = _agent_activity_index(run_entries, reference_time_utc=reference_time_utc)
                return {
                    **_scope_metadata(repo_root=repo_root, ctx=ctx, company_cfg=company_cfg, runtime_root=runtime_root),
                    "generated_at_utc": str(performance_payload.get("generated_at_utc", "")).strip() or None,
                    "entries": _agent_entries(
                        company_cfg,
                        skills_cfg,
                        department=department_filter,
                        performance_scorecards=performance_scorecards,
                        activity_index=activity_index,
                    ),
                }

            if method == "POST" and path == "/discover-architecture":
                company_cfg, skills_cfg = load_repo_configs(repo_root)
                brief = body.get("brief", body)
                if not isinstance(brief, dict):
                    raise ValueError("discover-architecture requires a brief object")
                return discover_company_architecture(root=repo_root, brief=brief, company_cfg=company_cfg, skills_cfg=skills_cfg)

            if method == "POST" and path == "/create-company":
                company_cfg, skills_cfg = load_repo_configs(repo_root)
                brief = body.get("brief", body)
                if not isinstance(brief, dict):
                    raise ValueError("create-company requires a brief object")
                return build_company_blueprint(root=repo_root, brief=brief, company_cfg=company_cfg, skills_cfg=skills_cfg)

            if method == "POST" and path == "/instantiate-company":
                blueprint = body.get("blueprint")
                if not isinstance(blueprint, dict):
                    raise ValueError("instantiate-company requires a blueprint object")
                output_root = _optional_path(repo_root, body.get("output_dir"))
                company_root = instantiate_company_from_blueprint(
                    root=repo_root,
                    blueprint=blueprint,
                    output_root=output_root,
                    company_id=str(body.get("company_id", "")).strip() or None,
                )
                return {"instance_root": company_root.as_posix()}

            if method == "POST" and path == "/run-simulations":
                return run_simulations(
                    repo_root,
                    family_id=str(body.get("family_id", "")).strip() or None,
                    manifest_path=body.get("manifest_path"),
                )

            if method == "GET" and path == "/rollout-gates":
                return show_rollout_gates(
                    repo_root,
                    manifest_path=query.get("manifest_path"),
                    family_id=str(query.get("family_id", "")).strip() or None,
                )

            if method == "POST" and path == "/activate-family":
                return activate_family(
                    repo_root,
                    family_id=str(body["family_id"]).strip(),
                    manifest_path=body.get("manifest_path"),
                )

            if method == "POST" and path == "/dispatch":
                return _prepare_dispatch_result(
                    root=repo_root,
                    payload=body,
                    event_store=event_store,
                    job_registry=job_registry,
                )

            event_route = _parse_run_event_path(path)
            if method == "GET" and event_route is not None and event_route[1] == "snapshot":
                run_id = event_route[0]
                layout = _event_layout_for_query(repo_root, query)
                return event_store.snapshot(run_id=run_id, layout=layout).as_dict()

            if method == "GET" and path.startswith("/runs/"):
                run_id = unquote(path.split("/", 2)[2])
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                return inspect_run(ctx, run_id=run_id)

            if method == "POST" and path == "/review-evidence":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, body)
                return review_run_outcome(
                    ctx,
                    run_id=str(body["run_id"]).strip(),
                    reviewer=str(body["reviewer"]).strip(),
                    rationale=str(body["rationale"]).strip(),
                    review_kind=str(body["review_kind"]).strip(),
                    reviewed_artifact_ids=_string_list(body.get("artifact_ids")),
                    approve=_required_bool_value(body, "approve"),
                )

            if method == "GET" and path == "/memory":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                return {
                    "entries": list_memory_entries(ctx, layer=str(query["layer"]).strip()),
                }

            if method == "GET" and path == "/budget":
                ctx, company_cfg, _skills_cfg, runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                entries = budget_report(ctx, seed_defaults=True, persist=False)
                return {
                    **_scope_metadata(repo_root=repo_root, ctx=ctx, company_cfg=company_cfg, runtime_root=runtime_root),
                    "entries": entries,
                    "company_entries": [
                        row for row in entries
                        if isinstance(row, dict) and str(row.get("scope", "")).strip() == "company"
                    ],
                    "defaults": dict(DEFAULT_BUDGET_LIMITS),
                    "updated": None,
                }

            if method == "POST" and path == "/budget/update":
                return _update_budget_from_api(repo_root, body)

            if method == "POST" and path == "/budget/reset":
                return _reset_budget_from_api(repo_root, body)

            if method == "GET" and path == "/artifacts":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                artifact_id = str(query.get("artifact_id", "")).strip()
                if artifact_id:
                    return inspect_artifact_lifecycle(ctx, artifact_id=artifact_id)
                rows = list_registered_artifacts(ctx)
                artifact_type = str(query.get("type", "")).strip()
                if artifact_type:
                    rows = [row for row in rows if str(row.get("artifact_type", "")).strip() == artifact_type]
                return {"entries": rows}

            if method == "GET" and path == "/outputs":
                return _outputs_payload(repo_root, query)

            if method == "GET" and path == "/outputs/summary":
                return _outputs_summary_payload(repo_root, query)

            if method == "POST" and path == "/outputs/open-folder":
                return _open_outputs_folder_payload(repo_root, body)

            if method == "GET" and path == "/performance":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                return {
                    "entries": performance_report(
                        ctx,
                        since_utc=str(query.get("since_utc", "")).strip() or None,
                        until_utc=str(query.get("until_utc", "")).strip() or None,
                        cycle_id=str(query.get("cycle_id", "")).strip() or None,
                        workflow_type=str(query.get("workflow_type", "")).strip() or None,
                        role_id=str(query.get("role_id", "")).strip() or None,
                        skill_id=str(query.get("skill_id", "")).strip() or None,
                        agent_id=str(query.get("agent_id", "")).strip() or None,
                        org_version_id=str(query.get("org_version_id", "")).strip() or None,
                        persist=False,
                    )
                }

            if method == "GET" and path == "/references":
                company_cfg, skills_cfg = load_repo_configs(repo_root)
                entries = combined_reference_entries(
                    root=repo_root,
                    company_cfg=company_cfg,
                    skills_cfg=skills_cfg,
                    library_root=query.get("library_root"),
                    reference_file=query.get("reference_file"),
                    include_superseded=_bool_value(query.get("include_superseded"), False),
                )
                if _bool_value(query.get("authoritative_only"), False):
                    entries = [entry for entry in entries if str(entry.get("source_kind", "")).strip() == "authoritative_library"]
                if query.get("level"):
                    level = normalize_reference_level(str(query["level"]))
                    entries = [entry for entry in entries if str(entry.get("reference_level", "")).strip() == level]
                if query.get("family"):
                    entries = [entry for entry in entries if str(entry.get("proposed_family", "")).strip() == str(query["family"]).strip()]
                return {
                    "library_root": reference_library_root(repo_root, query.get("library_root")).as_posix(),
                    "references": entries,
                }

            if method == "GET" and path.startswith("/references/"):
                reference_id = unquote(path.split("/", 2)[2])
                company_cfg, skills_cfg = load_repo_configs(repo_root)
                return find_reference_entry(
                    root=repo_root,
                    reference_id=reference_id,
                    version=_int_value(query.get("version"), 0) or None,
                    library_root=query.get("library_root"),
                    reference_file=query.get("reference_file"),
                    include_bootstrap=not _bool_value(query.get("authoritative_only"), False),
                    include_reference_file=not _bool_value(query.get("authoritative_only"), False),
                    company_cfg=company_cfg,
                    skills_cfg=skills_cfg,
                    include_superseded=_bool_value(query.get("include_superseded"), True),
                )

            if method == "POST" and path == "/promote-reference":
                _company_cfg, _skills_cfg, runtime_root = _require_instance_runtime(repo_root, body)
                payload = build_reference_package_from_company(
                    root=repo_root,
                    company_root=runtime_root,
                    reference_id=str(body.get("reference_id", "")).strip() or None,
                    level=str(body["level"]).strip(),
                    signoff_by=str(body.get("signoff_by", "")).strip() or None,
                    signoff_rationale=str(body.get("signoff_rationale", "")).strip() or None,
                    reusable_traits=_string_list(body.get("reusable_traits")),
                    applicability_boundaries=_string_list(body.get("applicability_boundaries")),
                    run_ids=_string_list(body.get("run_ids")),
                )
                stored = store_reference_snapshot(
                    root=repo_root,
                    reference_payload=payload,
                    library_root=body.get("library_root"),
                )
                return {
                    "library_root": reference_library_root(repo_root, body.get("library_root")).as_posix(),
                    "reference": stored,
                }

            if method == "GET" and path == "/checkpoints":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                checkpoint_id = str(query.get("checkpoint_id", "")).strip()
                if checkpoint_id:
                    return inspect_checkpoint(ctx, checkpoint_id=checkpoint_id)
                return {"entries": list_checkpoints(ctx, run_id=str(query.get("run_id", "")).strip() or None)}

            if method == "GET" and path == "/incidents":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                incident_id = str(query.get("incident_id", "")).strip()
                if incident_id:
                    return inspect_incident(ctx, incident_id=incident_id)
                return {
                    "entries": list_incidents(
                        ctx,
                        run_id=str(query.get("run_id", "")).strip() or None,
                        status=str(query.get("status", "")).strip() or None,
                        severity=str(query.get("severity", "")).strip() or None,
                    )
                }

            if method == "GET" and path == "/tooling":
                return inspect_tooling(
                    root=repo_root,
                    company_id=str(query.get("company_id", "")).strip() or None,
                    company_root=str(query.get("company_root", "")).strip() or None,
                    skill_id=str(query.get("skill_id", "")).strip() or None,
                    tool_id=str(query.get("tool_id", "")).strip() or None,
                    include_definitions=_bool_value(query.get("include_definitions"), False),
                )

            if method == "POST" and path == "/tooling/remediation":
                company_id = str(body.get("company_id", "")).strip() or None
                company_root = str(body.get("company_root", "")).strip() or None
                if not company_id and not company_root:
                    raise ValueError("/tooling/remediation requires company_id or company_root")
                return inspect_tooling_remediation(
                    root=repo_root,
                    actor=str(body["actor"]).strip(),
                    company_id=company_id,
                    company_root=company_root,
                    scope_type=str(body.get("scope_type", "")).strip() or "company",
                    scope_id=str(body.get("scope_id", "")).strip() or None,
                    skill_id=str(body.get("skill_id", "")).strip() or None,
                    candidate_type=str(body.get("candidate_type", "")).strip() or None,
                    include_proposals=_bool_value(body.get("include_proposals"), False),
                )

            if method == "GET" and path == "/governance":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, query, initialize=False)
                rows = list_governance_proposals(ctx)
                status = str(query.get("status", "")).strip()
                if status:
                    rows = [row for row in rows if str(row.get("status", "")).strip() == status]
                return {"entries": rows}

            if method == "POST" and path == "/governance/propose-write":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, body)
                return propose_governance_change(
                    ctx,
                    subject_type=str(body["subject_type"]).strip(),
                    subject_id=str(body["subject_id"]).strip(),
                    actor=str(body["actor"]).strip(),
                    rationale=str(body["rationale"]).strip(),
                    data=body.get("data", {}),
                    proposed_state=str(body.get("state", "")).strip() or None,
                )

            if method == "POST" and path == "/governance/review-write":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, body)
                return review_governance_proposal(
                    ctx,
                    proposal_id=str(body["proposal_id"]).strip(),
                    reviewer=str(body["reviewer"]).strip(),
                    rationale=str(body["rationale"]).strip(),
                    reviewed_artifact_ids=_string_list(body.get("artifact_ids")),
                    approve=_required_bool_value(body, "approve"),
                )

            if method == "POST" and path == "/governance/apply-write":
                ctx, _company_cfg, _skills_cfg, _runtime_root = _load_kernel_context(repo_root, body)
                return apply_governance_proposal(
                    ctx,
                    proposal_id=str(body["proposal_id"]).strip(),
                    actor=str(body["actor"]).strip(),
                )

            if method == "POST" and path == "/reorg/propose":
                company_cfg, _skills_cfg, runtime_root = _require_instance_runtime(repo_root, body)
                ctx = load_or_init_kernel(instance_runtime_layout(runtime_root), company_cfg)
                return propose_reorg(
                    ctx,
                    actor=str(body["actor"]).strip(),
                    change_type=str(body["change_type"]).strip(),
                    rationale=str(body["rationale"]).strip(),
                    expected_kpi_impact=body.get("expected_kpi_impact", {}),
                    rollback_plan=body.get("rollback_plan", {}),
                    changes=body.get("changes", {}),
                    evidence_scope_type=str(body["evidence_scope_type"]).strip(),
                    evidence_scope_id=str(body.get("evidence_scope_id", "")).strip() or None,
                    since_utc=str(body.get("since_utc", "")).strip() or None,
                    until_utc=str(body.get("until_utc", "")).strip() or None,
                    cycle_id=str(body.get("cycle_id", "")).strip() or None,
                    workflow_type=str(body.get("workflow_type", "")).strip() or None,
                    role_id=str(body.get("role_id", "")).strip() or None,
                    skill_id=str(body.get("skill_id", "")).strip() or None,
                    agent_id=str(body.get("agent_id", "")).strip() or None,
                    org_version_id=str(body.get("org_version_id", "")).strip() or None,
                )

            if method == "POST" and path == "/reorg/review":
                company_cfg, _skills_cfg, runtime_root = _require_instance_runtime(repo_root, body)
                ctx = load_or_init_kernel(instance_runtime_layout(runtime_root), company_cfg)
                return review_reorg_proposal(
                    ctx,
                    proposal_id=str(body["proposal_id"]).strip(),
                    reviewer=str(body["reviewer"]).strip(),
                    rationale=str(body["rationale"]).strip(),
                    approve=_required_bool_value(body, "approve"),
                    reviewed_artifact_ids=_string_list(body.get("artifact_ids")),
                )

            if method == "POST" and path == "/reorg/apply":
                company_cfg, _skills_cfg, runtime_root = _require_instance_runtime(repo_root, body)
                ctx = load_or_init_kernel(instance_runtime_layout(runtime_root), company_cfg)
                return apply_reorg(
                    ctx,
                    proposal_id=str(body["proposal_id"]).strip(),
                    actor=str(body["actor"]).strip(),
                )

            if method == "POST" and path == "/reorg/rollback":
                company_cfg, _skills_cfg, runtime_root = _require_instance_runtime(repo_root, body)
                ctx = load_or_init_kernel(instance_runtime_layout(runtime_root), company_cfg)
                return rollback_reorg(
                    ctx,
                    proposal_id=str(body["proposal_id"]).strip(),
                    actor=str(body["actor"]).strip(),
                    rationale=str(body["rationale"]).strip(),
                )

            if method == "GET" and path == "/org-history":
                company_cfg, _skills_cfg, runtime_root = _require_instance_runtime(repo_root, query)
                ctx = load_kernel(instance_runtime_layout(runtime_root), company_cfg)
                return {
                    "history": list_org_history(ctx, seed=True, persist=False),
                    "proposals": list_reorg_proposals(ctx) if _bool_value(query.get("include_proposals"), False) else [],
                }

            if method == "POST" and path == "/replay-checkpoint":
                _reject_provider_override_fields(body)
                company_cfg, skills_cfg, runtime_root = _require_instance_runtime(repo_root, body)
                layout = instance_runtime_layout(runtime_root)
                ctx = load_or_init_kernel(layout, company_cfg)
                checkpoint_record = inspect_checkpoint(ctx, checkpoint_id=str(body["checkpoint_id"]).strip())
                result, lineage, execution = start_recovered_run(
                    root=repo_root,
                    layout=layout,
                    ctx=ctx,
                    company_cfg=company_cfg,
                    skills_cfg=skills_cfg,
                    checkpoint_record=checkpoint_record,
                    actor=str(body["actor"]).strip(),
                    lineage_kind="replay",
                    execute=_bool_value(body.get("execute"), False),
                    max_tokens=_int_value(body.get("max_tokens"), 1400),
                    temperature=_float_value(body.get("temperature"), 0.2),
                )
                return {
                    "run_id": result.run_id,
                    "lineage": lineage,
                    "execution": {
                        "transcript_file": str(execution.transcript_file),
                        "final_output_file": str(execution.final_output_file),
                        "group_chat_file": str(execution.group_chat_file),
                    } if execution is not None else None,
                }

            if method == "POST" and path == "/resume-run":
                _reject_provider_override_fields(body)
                company_cfg, skills_cfg, runtime_root = _require_instance_runtime(repo_root, body)
                layout = instance_runtime_layout(runtime_root)
                ctx = load_or_init_kernel(layout, company_cfg)
                checkpoint_record = latest_recoverable_checkpoint(ctx, run_id=str(body["run_id"]).strip())
                result, lineage, execution = start_recovered_run(
                    root=repo_root,
                    layout=layout,
                    ctx=ctx,
                    company_cfg=company_cfg,
                    skills_cfg=skills_cfg,
                    checkpoint_record=checkpoint_record,
                    actor=str(body["actor"]).strip(),
                    lineage_kind="resume",
                    execute=_bool_value(body.get("execute"), False),
                    max_tokens=_int_value(body.get("max_tokens"), 1400),
                    temperature=_float_value(body.get("temperature"), 0.2),
                )
                return {
                    "run_id": result.run_id,
                    "lineage": lineage,
                    "execution": {
                        "transcript_file": str(execution.transcript_file),
                        "final_output_file": str(execution.final_output_file),
                        "group_chat_file": str(execution.group_chat_file),
                    } if execution is not None else None,
                }

            raise ValueError(f"Unsupported route: {method} {path}")

    return OpentowerApiHandler


def build_server(*, repo_root: Path | None = None, host: str = "127.0.0.1", port: int = 8765) -> HTTPServer:
    root = (repo_root or _repo_root()).resolve()
    company_cfg, skills_cfg = load_repo_configs(root)
    validate_repository_integrity(root, company_cfg, skills_cfg)
    return HTTPServer((host, port), _handler_factory(root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="opentower-api", description="OpenTower JSON API server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--repo-root")
    args = parser.parse_args(argv)

    resolved_repo_root = _optional_path(_repo_root(), args.repo_root)
    server = build_server(
        repo_root=resolved_repo_root,
        host=args.host,
        port=args.port,
    )
    print(
        json.dumps(
            {
                "host": args.host,
                "port": server.server_address[1],
                "repo_root": (resolved_repo_root or _repo_root()).resolve().as_posix(),
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
