from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .collaboration_kernel import (
    KernelContext,
    enforce_budget_preflight,
    load_or_init_kernel,
    record_tooling_incident,
    register_artifact,
    retrieve_memory_entries,
    update_budget_usage,
    upsert_authoritative_record,
)
from .path_compat import path_from_user_input
from .runtime_layout import RuntimeLayout
from .tool_registry import build_tool_registry
from .tool_resolver import resolve_tooling

_GIT_PROBE_TIMEOUT_SECONDS = 10


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stable_unique_strings(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        text = str(value).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        ordered.append(text)
    return ordered


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return _stable_unique_strings(value)


def _slug(value: str) -> str:
    parts = [ch.lower() if ch.isalnum() else "-" for ch in str(value).strip()]
    text = "".join(parts).strip("-")
    compact = "-".join(part for part in text.split("-") if part)
    return compact or "tooling"


def _should_prefilter_allowed_tool_ids(rows: list[dict[str, Any]], *, allowed_tool_ids: list[str]) -> bool:
    if not allowed_tool_ids:
        return False
    available_tool_ids = {
        str(row.get("tool_id", "")).strip()
        for row in rows
        if isinstance(row, dict) and str(row.get("tool_id", "")).strip()
    }
    return bool(available_tool_ids.intersection(allowed_tool_ids))


def _read_run_record(ctx: KernelContext, run_id: str) -> dict[str, Any]:
    payload = json.loads(ctx.view_path("run_outcome").read_text(encoding="utf-8"))
    records = payload.get("records", {}) if isinstance(payload, dict) else {}
    record = records.get(f"run-{run_id}")
    if not isinstance(record, dict):
        raise ValueError(f"Run outcome not found for tooling broker: {run_id}")
    return record


def _tool_line(row: dict[str, Any]) -> str:
    capabilities = ", ".join(_string_list(row.get("capabilities"))) or "-"
    reasons = ", ".join(_string_list(row.get("reasons"))) or "none"
    return (
        f"- {row.get('tool_id')}: kind={row.get('kind', '-')}, readiness={row.get('readiness', '-')}, "
        f"binding_state={row.get('binding_state', '-')}, capabilities={capabilities}, reasons={reasons}"
    )


def _tool_result_line(row: dict[str, Any]) -> str:
    summary = str(row.get("summary", "")).strip() or str(row.get("status", "")).strip() or "no summary"
    result = row.get("result", {})
    if isinstance(result, dict) and result:
        return f"- {row.get('tool_id')}: {summary}; payload={json.dumps(result, ensure_ascii=False, sort_keys=True)}"
    return f"- {row.get('tool_id')}: {summary}"


def _workspace_probe(path: Path) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    if path.exists() and path.is_dir():
        for child in sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))[:12]:
            entry = {
                "name": child.name,
                "kind": "dir" if child.is_dir() else "file",
            }
            if child.is_file():
                try:
                    entry["size_bytes"] = int(child.stat().st_size)
                except OSError:
                    entry["size_bytes"] = None
            entries.append(entry)
    return {
        "path": path.as_posix(),
        "exists": path.exists(),
        "is_dir": path.is_dir(),
        "entries": entries,
        "entry_count": len(entries),
    }


def _is_path_within_root(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _git_probe(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "path": path.as_posix(),
            "exists": False,
            "branch": None,
            "head": None,
            "status_lines": [],
        }
    branch_proc = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_GIT_PROBE_TIMEOUT_SECONDS,
        check=False,
    )
    head_proc = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_GIT_PROBE_TIMEOUT_SECONDS,
        check=False,
    )
    status_proc: subprocess.CompletedProcess[str] | None = None
    status_timed_out = False
    try:
        status_proc = subprocess.run(
            ["git", "status", "--short", "--branch"],
            cwd=path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_GIT_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        status_timed_out = True
    if branch_proc.returncode != 0 or head_proc.returncode != 0 or (status_proc is not None and status_proc.returncode != 0):
        raise RuntimeError(
            "git_probe_failed:"
            f" branch={branch_proc.returncode}"
            f" head={head_proc.returncode}"
            f" status={(status_proc.returncode if status_proc is not None else 'timeout')}"
        )
    status_lines: list[str] = []
    if status_proc is not None:
        status_lines = [
            line.strip()
            for line in str(status_proc.stdout or "").splitlines()
            if line.strip()
        ][:12]
    payload = {
        "path": path.as_posix(),
        "exists": True,
        "branch": str(branch_proc.stdout or "").strip() or None,
        "head": str(head_proc.stdout or "").strip() or None,
        "status_lines": status_lines,
    }
    if status_timed_out:
        payload["status_timed_out"] = True
        payload["status_timeout_seconds"] = _GIT_PROBE_TIMEOUT_SECONDS
    return payload


def _execute_live_tool_result(
    row: dict[str, Any],
    *,
    root: Path | None = None,
    allowed_roots: list[Path] | None = None,
) -> dict[str, Any]:
    tool_id = str(row.get("tool_id", "")).strip()
    kind = str(row.get("kind", "")).strip()
    binding_target = str(row.get("binding_target", "")).strip()
    if not tool_id:
        return {}
    if not binding_target:
        if kind in {"workspace_io", "vcs"}:
            return {
                "tool_id": tool_id,
                "kind": kind,
                "status": "error",
                "reason": "binding_target_missing",
                "summary": "Live probe failed because the bound local target is missing.",
            }
        return {
            "tool_id": tool_id,
            "kind": kind,
            "status": "skipped",
            "reason": "binding_target_missing",
            "summary": "Skipped live probe because the binding target is missing.",
        }
    target_path: Path | None = None
    resolved_root = root.expanduser().resolve() if root is not None else None
    resolved_allowed_roots: list[Path] = []
    for candidate_root in allowed_roots or []:
        resolved_candidate = candidate_root.expanduser().resolve()
        if not any(existing == resolved_candidate for existing in resolved_allowed_roots):
            resolved_allowed_roots.append(resolved_candidate)
    if not resolved_allowed_roots and resolved_root is not None:
        resolved_allowed_roots.append(resolved_root)
    if kind in {"workspace_io", "vcs"}:
        target_path = path_from_user_input(binding_target, root=resolved_root).expanduser().resolve()
        if resolved_allowed_roots and not any(_is_path_within_root(target_path, allowed_root) for allowed_root in resolved_allowed_roots):
            return {
                "tool_id": tool_id,
                "kind": kind,
                "status": "error",
                "reason": "binding_target_outside_runtime_root",
                "binding_target": target_path.as_posix(),
                "allowed_root": resolved_allowed_roots[0].as_posix(),
                "allowed_roots": [allowed_root.as_posix() for allowed_root in resolved_allowed_roots],
                "summary": "Live probe failed because the bound local path resolves outside the materialized runtime root.",
            }
    if kind == "workspace_io":
        assert target_path is not None
        if not target_path.exists():
            return {
                "tool_id": tool_id,
                "kind": kind,
                "status": "error",
                "reason": "binding_target_missing",
                "binding_target": target_path.as_posix(),
                "summary": "Live probe failed because the bound workspace path does not exist.",
            }
        if not target_path.is_dir():
            return {
                "tool_id": tool_id,
                "kind": kind,
                "status": "error",
                "reason": "binding_target_unusable",
                "binding_target": target_path.as_posix(),
                "summary": "Live probe failed because the bound workspace path is not a directory.",
            }
        result = _workspace_probe(target_path)
        return {
            "tool_id": tool_id,
            "kind": kind,
            "status": "executed",
            "execution_kind": "workspace_probe",
            "binding_target": target_path.as_posix(),
            "summary": f"Captured {result['entry_count']} workspace entries from the bound local path.",
            "result": result,
        }
    if kind == "vcs":
        assert target_path is not None
        if not target_path.exists():
            return {
                "tool_id": tool_id,
                "kind": kind,
                "status": "error",
                "reason": "binding_target_missing",
                "binding_target": target_path.as_posix(),
                "summary": "Live probe failed because the bound repository path does not exist.",
            }
        if not target_path.is_dir():
            return {
                "tool_id": tool_id,
                "kind": kind,
                "status": "error",
                "reason": "binding_target_unusable",
                "binding_target": target_path.as_posix(),
                "summary": "Live probe failed because the bound repository path is not a directory.",
            }
        try:
            result = _git_probe(target_path)
        except FileNotFoundError:
            return {
                "tool_id": tool_id,
                "kind": kind,
                "status": "skipped",
                "reason": "unsupported_live_probe_runtime",
                "binding_target": target_path.as_posix(),
                "summary": "Skipped live probe because the git binary is unavailable on PATH.",
            }
        return {
            "tool_id": tool_id,
            "kind": kind,
            "status": "executed",
            "execution_kind": "git_probe",
            "binding_target": target_path.as_posix(),
            "summary": (
                "Captured git branch and head from the bound repository; skipped status because the live probe timed out."
                if result.get("status_timed_out")
                else "Captured git branch, head, and status from the bound repository."
            ),
            "result": result,
        }
    return {
        "tool_id": tool_id,
        "kind": kind,
        "status": "skipped",
        "reason": "unsupported_live_probe_kind",
        "binding_target": binding_target,
        "summary": "No live probe adapter is registered for this ready tool kind.",
    }


def _live_tool_results(
    resolution: dict[str, Any],
    *,
    root: Path | None = None,
    allowed_roots: list[Path] | None = None,
) -> list[dict[str, Any]]:
    rows = resolution.get("allowed_tools", [])
    if not isinstance(rows, list):
        return []
    results: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        tool_id = str(row.get("tool_id", "")).strip()
        disposition = str(row.get("disposition", "")).strip()
        if disposition == "allowed_degraded" and tool_id:
            skipped_result = {
                "tool_id": tool_id,
                "kind": str(row.get("kind", "")).strip(),
                "status": "skipped",
                "reason": "degraded_tool_not_executed",
                "summary": "Skipped live probe because the tool is only allowed in degraded mode.",
            }
            binding_target = str(row.get("binding_target", "")).strip()
            if binding_target:
                skipped_result["binding_target"] = binding_target
            results.append(skipped_result)
            continue
        try:
            live_result = _execute_live_tool_result(row, root=root, allowed_roots=allowed_roots)
        except Exception as exc:
            live_result = {
                "tool_id": tool_id,
                "kind": str(row.get("kind", "")).strip(),
                "status": "error",
                "summary": f"Live probe failed: {exc}",
            }
        if live_result:
            results.append(live_result)
    return results


def _live_execution_status(results: list[dict[str, Any]]) -> str:
    statuses = {str(row.get("status", "")).strip() for row in results if isinstance(row, dict)}
    if "error" in statuses:
        return "degraded"
    if "executed" in statuses:
        return "executed"
    if "skipped" in statuses:
        return "skipped"
    return "not_applicable"


def _prompt_context(
    *,
    resolution: dict[str, Any],
    run_id: str,
    agent_id: str,
    turn_index: int,
    total_turns: int,
) -> str:
    lines = [
        "Execution-time tool broker:",
        f"- run_id: {run_id}",
        f"- agent_id: {agent_id}",
        f"- turn_index: {turn_index}/{total_turns}",
        f"- selected_family: {resolution.get('selected_family', '-')}",
        f"- status: {resolution.get('status', '-')}",
        f"- summary: {resolution.get('summary', '-')}",
        f"- external_tool_quota_decision: {resolution.get('quota_decision', 'not_applicable')}",
        f"- available_capabilities: {', '.join(_string_list(resolution.get('available_capabilities'))) or '-'}",
        f"- missing_required_capabilities: {', '.join(_string_list(resolution.get('missing_required_capabilities'))) or '-'}",
        "Ready tools:",
    ]
    ready_tools = resolution.get("allowed_tools", [])
    if isinstance(ready_tools, list) and ready_tools:
        lines.extend(_tool_line(row) for row in ready_tools if isinstance(row, dict))
    else:
        lines.append("- none")
    lines.append("Degraded tools:")
    degraded_tools = resolution.get("degraded_tools", [])
    if isinstance(degraded_tools, list) and degraded_tools:
        lines.extend(_tool_line(row) for row in degraded_tools if isinstance(row, dict))
    else:
        lines.append("- none")
    lines.append("Blocked tools:")
    blocked_tools = resolution.get("blocked_tools", [])
    if isinstance(blocked_tools, list) and blocked_tools:
        lines.extend(_tool_line(row) for row in blocked_tools if isinstance(row, dict))
    else:
        lines.append("- none")
    lines.append("Live tool results:")
    live_tool_results = resolution.get("live_tool_results", [])
    if isinstance(live_tool_results, list) and live_tool_results:
        lines.extend(_tool_result_line(row) for row in live_tool_results if isinstance(row, dict))
    else:
        lines.append("- none")
    lines.extend(
        [
            "Broker constraints:",
            (
                "- This broker step executed live read-only probes for supported ready local tools and registered the outputs below."
                if _string_list(resolution.get("executed_tool_ids"))
                else "- This broker step resolved availability and found no supported live probe targets to execute."
            ),
            "- Do not fabricate additional tool outputs. If more concrete tool results are still needed, state the dependency and evidence requirement explicitly.",
        ]
    )
    return "\n".join(lines)


def _remediation_actions(resolution: dict[str, Any]) -> list[str]:
    actions: list[str] = []
    quota_decision = str(resolution.get("quota_decision", "")).strip()
    if quota_decision in {"degrade", "block"}:
        actions.append("Narrow external tool usage or increase external_tool_quota.")
    missing_requirements = [
        requirement
        for row in resolution.get("blocked_tools", [])
        if isinstance(row, dict)
        for requirement in _string_list(row.get("missing_requirements"))
    ]
    if any(requirement.startswith("missing_credential:") for requirement in missing_requirements):
        actions.append("Bind the missing tool credentials before the next run.")
    if "network_access_disabled" in missing_requirements:
        actions.append("Enable network access or bind a local/offline replacement tool.")
    if resolution.get("missing_required_capabilities"):
        actions.append("Relax the tool policy or switch to a family that exposes the required capabilities.")
    if resolution.get("blocked_tool_ids") and not actions:
        actions.append("Resolve blocked tool bindings or choose a local fallback path.")
    if resolution.get("degraded_tool_ids") and not actions:
        actions.append("Repair degraded tool bindings and re-run the affected stage.")
    return _stable_unique_strings(actions)


def _refresh_requirement_blockers(resolution: dict[str, Any]) -> bool:
    required_tool_ids = _string_list(resolution.get("required_tool_ids"))
    required_capabilities = _string_list(resolution.get("required_capabilities"))
    allowed_tool_ids = _string_list(resolution.get("allowed_tool_ids"))
    available_capabilities = _string_list(resolution.get("available_capabilities"))
    missing_required_tool_ids = sorted(
        tool_id
        for tool_id in required_tool_ids
        if tool_id not in allowed_tool_ids
    )
    missing_required_capabilities = sorted(
        capability
        for capability in required_capabilities
        if capability not in available_capabilities
    )
    resolution["missing_required_tool_ids"] = missing_required_tool_ids
    resolution["missing_required_capabilities"] = missing_required_capabilities
    blocking_reasons = [
        reason
        for reason in _string_list(resolution.get("blocking_reasons"))
        if (
            not reason.startswith("missing_required_tool_ids:")
            and not reason.startswith("missing_required_capabilities:")
            and reason != "no_allowed_tools_remaining"
        )
    ]
    if missing_required_tool_ids:
        blocking_reasons.append(f"missing_required_tool_ids:{', '.join(missing_required_tool_ids)}")
    if missing_required_capabilities:
        blocking_reasons.append(f"missing_required_capabilities:{', '.join(missing_required_capabilities)}")
    requires_tooling = bool(resolution.get("requires_tooling"))
    if requires_tooling and not allowed_tool_ids:
        blocking_reasons.append("no_allowed_tools_remaining")
    resolution["blocking_reasons"] = _stable_unique_strings(blocking_reasons)
    return bool(
        missing_required_tool_ids
        or missing_required_capabilities
        or (requires_tooling and not allowed_tool_ids)
    )


def _session_file(layout: RuntimeLayout, *, run_id: str, turn_index: int, agent_id: str) -> Path:
    return layout.output_dir / f"{run_id}-tooling-{turn_index:02d}-{_slug(agent_id)}.json"


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _aggregate_tooling_sessions(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = [str(row.get("status", "")).strip() for row in sessions if isinstance(row, dict)]
    if any(status == "blocked" for status in statuses):
        tooling_status = "blocked"
    elif any(status == "degraded" for status in statuses):
        tooling_status = "degraded"
    else:
        tooling_status = "ready"
    return {
        "tooling_status": tooling_status,
        "tooling_artifact_ids": _stable_unique_strings(
            [row.get("artifact_id") for row in sessions if isinstance(row, dict)]
        ),
        "tooling_incident_ids": _stable_unique_strings(
            [row.get("incident_id") for row in sessions if isinstance(row, dict)]
        ),
        "tooling_resolution_record_ids": _stable_unique_strings(
            [row.get("tool_resolution_record_id") for row in sessions if isinstance(row, dict)]
        ),
        "tooling_output_record_ids": _stable_unique_strings(
            [row.get("tool_output_record_id") for row in sessions if isinstance(row, dict)]
        ),
        "tooling_session_count": len([row for row in sessions if isinstance(row, dict)]),
        "tooling_degraded_turn_count": len(
            [row for row in sessions if isinstance(row, dict) and str(row.get("status", "")).strip() == "degraded"]
        ),
        "tooling_blocked_turn_count": len(
            [row for row in sessions if isinstance(row, dict) and str(row.get("status", "")).strip() == "blocked"]
        ),
        "tooling_external_usage": round(
            sum(float(row.get("external_tool_usage", 0.0) or 0.0) for row in sessions if isinstance(row, dict)),
            4,
        ),
        "tooling_blocking_reasons": _stable_unique_strings(
            [
                reason
                for row in sessions
                if isinstance(row, dict)
                for reason in _string_list(row.get("blocking_reasons"))
            ]
        ),
    }


def _update_run_tooling_state(
    *,
    ctx: KernelContext,
    run_record: dict[str, Any],
    skill_cfg: dict[str, Any],
    session_summary: dict[str, Any],
    owner_role: str,
) -> dict[str, Any]:
    run_id = str(session_summary.get("run_id", "")).strip()
    existing_data = run_record.get("data", {}) if isinstance(run_record.get("data", {}), dict) else {}
    existing_provenance = run_record.get("provenance", {}) if isinstance(run_record.get("provenance", {}), dict) else {}
    existing_sessions = list(existing_data.get("tooling_sessions", [])) if isinstance(existing_data.get("tooling_sessions", []), list) else []
    merged_sessions: list[dict[str, Any]] = []
    replaced = False
    current_artifact_id = str(session_summary.get("artifact_id", "")).strip()
    current_agent_id = str(session_summary.get("agent_id", "")).strip()
    current_turn_index = int(session_summary.get("turn_index", 0) or 0)
    for row in existing_sessions:
        if not isinstance(row, dict):
            continue
        row_artifact_id = str(row.get("artifact_id", "")).strip()
        row_agent_id = str(row.get("agent_id", "")).strip()
        row_turn_index = int(row.get("turn_index", 0) or 0)
        if row_artifact_id and current_artifact_id and row_artifact_id == current_artifact_id:
            if not replaced:
                merged_sessions.append(session_summary)
                replaced = True
            continue
        if row_agent_id == current_agent_id and row_turn_index == current_turn_index:
            if not replaced:
                merged_sessions.append(session_summary)
                replaced = True
            continue
        merged_sessions.append(row)
    if not replaced:
        merged_sessions.append(session_summary)
    aggregate = _aggregate_tooling_sessions(merged_sessions)
    attached_artifact_ids = _stable_unique_strings(
        _string_list(existing_data.get("attached_artifact_ids")) + [session_summary["artifact_id"]]
    )
    retrieval = retrieve_memory_entries(
        ctx,
        layer="semantic",
        reason=f"tooling_session:{run_id}:{session_summary.get('turn_index')}",
        workflow_type=str(skill_cfg.get("phase", "")).strip() or None,
        skill_id=str(skill_cfg.get("id", "")).strip() or None,
    )
    completion_state = "blocked" if aggregate["tooling_status"] == "blocked" else str(existing_data.get("completion_state", "")).strip()
    review_status = "blocked" if aggregate["tooling_status"] == "blocked" else str(existing_data.get("review_status", "")).strip()
    updated = upsert_authoritative_record(
        ctx,
        record_type="run_outcome",
        record_id=str(run_record.get("record_id", f"run-{run_id}")).strip() or f"run-{run_id}",
        owner_role=owner_role,
        actor=owner_role,
        state=completion_state or str(run_record.get("state", "active")).strip() or "active",
        provenance={
            **existing_provenance,
            "run_id": run_id,
            "skill_id": str(skill_cfg.get("id", "")).strip(),
            "workflow_type": str(skill_cfg.get("phase", "")).strip(),
            "semantic_retrieval_id": retrieval["retrieval"]["retrieval_id"],
            "artifact_ids": attached_artifact_ids,
        },
        data={
            **existing_data,
            "completion_state": completion_state or existing_data.get("completion_state"),
            "review_status": review_status or existing_data.get("review_status"),
            "attached_artifact_ids": attached_artifact_ids,
            "tooling_sessions": merged_sessions,
            "tooling_status": aggregate["tooling_status"],
            "tooling_artifact_ids": aggregate["tooling_artifact_ids"],
            "tooling_incident_ids": aggregate["tooling_incident_ids"],
            "tooling_resolution_record_ids": aggregate["tooling_resolution_record_ids"],
            "tooling_output_record_ids": aggregate["tooling_output_record_ids"],
            "tooling_session_count": aggregate["tooling_session_count"],
            "tooling_degraded_turn_count": aggregate["tooling_degraded_turn_count"],
            "tooling_blocked_turn_count": aggregate["tooling_blocked_turn_count"],
            "tooling_external_usage": aggregate["tooling_external_usage"],
            "tooling_blocking_reasons": aggregate["tooling_blocking_reasons"],
        },
    )
    return updated


class ToolBrokerBlockedError(RuntimeError):
    def __init__(self, message: str, *, session: dict[str, Any]) -> None:
        super().__init__(message)
        self.session = session


def broker_tooling_turn(
    *,
    repo_root: Path,
    layout: RuntimeLayout,
    company_cfg: dict[str, Any],
    skill_cfg: dict[str, Any],
    department: str,
    run_id: str,
    agent_id: str,
    turn_index: int,
    total_turns: int,
    ctx: KernelContext | None = None,
) -> dict[str, Any]:
    ctx = ctx or load_or_init_kernel(layout, company_cfg)
    run_record = _read_run_record(ctx, run_id)
    owner_role = str(run_record.get("owner_role", ctx.owner_role)).strip() or ctx.owner_role
    selected_family = str(skill_cfg.get("selected_family", "")).strip()
    registry_rows = build_tool_registry(company_cfg, selected_family=selected_family)
    policy_inputs = skill_cfg
    policy_payload = policy_inputs.get("tool_policy", policy_inputs) if isinstance(policy_inputs, dict) else {}
    allowed_tool_ids = (
        _string_list(policy_payload.get("allowed_tool_ids"))
        if isinstance(policy_payload, dict)
        else []
    )
    if _should_prefilter_allowed_tool_ids(registry_rows, allowed_tool_ids=allowed_tool_ids):
        allowed_tool_id_set = set(allowed_tool_ids)
        registry_rows = [
            row
            for row in registry_rows
            if isinstance(row, dict) and str(row.get("tool_id", "")).strip() in allowed_tool_id_set
        ]
    resolution = resolve_tooling(
        selected_family=selected_family,
        policy_inputs=policy_inputs,
        registry_rows=registry_rows,
    )

    quota_decision = "not_applicable"
    quota_reason = ""
    allowed_external_tool_ids = list(resolution.get("allowed_external_tool_ids", []))
    if allowed_external_tool_ids:
        try:
            quota_preview = enforce_budget_preflight(
                ctx,
                {"external_tool_quota": float(len(allowed_external_tool_ids))},
                actor=agent_id,
                action=f"tooling_turn:{run_id}:{agent_id}:{turn_index}",
                workflow_id=run_id,
                agent_id=agent_id,
            )
            quota_decision = str(quota_preview.get("decision", "allow")).strip() or "allow"
        except ValueError as exc:
            quota_decision = "block"
            quota_reason = str(exc)

        if quota_decision in {"degrade", "block"}:
            keep_external = allowed_external_tool_ids[:1] if quota_decision == "degrade" else []
            prohibit_external = [tool_id for tool_id in allowed_external_tool_ids if tool_id not in keep_external]
            adjusted_policy = {
                **resolution.get("policy", {}),
                "prohibited_tool_ids": _stable_unique_strings(
                    _string_list(resolution.get("policy", {}).get("prohibited_tool_ids")) + prohibit_external
                ),
            }
            resolution = resolve_tooling(
                selected_family=selected_family,
                policy_inputs=adjusted_policy,
                registry_rows=registry_rows,
            )

    resolution["quota_decision"] = quota_decision
    if quota_reason:
        resolution["quota_reason"] = quota_reason
    live_tool_results: list[dict[str, Any]] = []
    if str(resolution.get("status", "")).strip() != "blocked":
        live_probe_root = layout.company_root or layout.root
        allowed_roots = [repo_root, live_probe_root]
        live_tool_results = _live_tool_results(
            resolution,
            root=live_probe_root,
            allowed_roots=allowed_roots,
        )
    resolution["live_tool_results"] = live_tool_results
    resolution["live_execution_status"] = (
        "not_applicable"
        if str(resolution.get("status", "")).strip() == "blocked"
        else _live_execution_status(live_tool_results)
    )
    resolution["executed_tool_ids"] = [
        str(row.get("tool_id", "")).strip()
        for row in live_tool_results
        if isinstance(row, dict) and str(row.get("status", "")).strip() == "executed" and str(row.get("tool_id", "")).strip()
    ]
    live_probe_error_tool_ids = [
        str(row.get("tool_id", "")).strip()
        for row in live_tool_results
        if isinstance(row, dict) and str(row.get("status", "")).strip() == "error" and str(row.get("tool_id", "")).strip()
    ]
    live_probe_skipped_tool_ids = [
        str(row.get("tool_id", "")).strip()
        for row in live_tool_results
        if (
            isinstance(row, dict)
            and str(row.get("status", "")).strip() == "skipped"
            and str(row.get("reason", "")).strip() not in {
                "degraded_tool_not_executed",
                "unsupported_live_probe_runtime",
                "unsupported_live_probe_kind",
            }
            and str(row.get("tool_id", "")).strip()
        )
    ]
    live_probe_candidate_tool_ids = _stable_unique_strings(
        [
            str(row.get("tool_id", "")).strip()
            for row in live_tool_results
            if (
                isinstance(row, dict)
                and str(row.get("reason", "")).strip() not in {
                    "degraded_tool_not_executed",
                    "unsupported_live_probe_runtime",
                    "unsupported_live_probe_kind",
                }
                and str(row.get("tool_id", "")).strip()
            )
        ]
    )
    required_tool_ids = set(_string_list(resolution.get("required_tool_ids")))
    required_skipped_tool_ids = [
        str(row.get("tool_id", "")).strip()
        for row in live_tool_results
        if (
            isinstance(row, dict)
            and str(row.get("status", "")).strip() == "skipped"
            and str(row.get("reason", "")).strip() not in {
                "degraded_tool_not_executed",
                "unsupported_live_probe_kind",
            }
            and str(row.get("tool_id", "")).strip() in required_tool_ids
        )
    ]
    live_probe_failed_tool_ids = _stable_unique_strings(
        live_probe_error_tool_ids
        + required_skipped_tool_ids
    )
    if live_probe_failed_tool_ids:
        resolution["live_probe_error_tool_ids"] = live_probe_error_tool_ids
        if required_skipped_tool_ids:
            resolution["live_probe_skipped_tool_ids"] = required_skipped_tool_ids
        resolution["blocking_reasons"] = _stable_unique_strings(
            _string_list(resolution.get("blocking_reasons"))
            + [f"live_probe_failed:{tool_id}" for tool_id in live_probe_failed_tool_ids]
        )
        requires_successful_live_probe = bool(required_skipped_tool_ids) or (
            bool(live_probe_error_tool_ids)
            and any(tool_id in required_tool_ids for tool_id in live_probe_error_tool_ids)
        )
        failed_tool_id_set = set(live_probe_failed_tool_ids)
        allowed_tool_rows = [
            row
            for row in resolution.get("allowed_tools", [])
            if isinstance(row, dict)
        ]
        ready_tools = {
            str(row.get("tool_id", "")).strip(): row
            for row in allowed_tool_rows
            if str(row.get("tool_id", "")).strip()
        }
        allowed_tools = [
            row
            for row in allowed_tool_rows
            if str(row.get("tool_id", "")).strip() not in failed_tool_id_set
        ]
        resolution["allowed_tools"] = allowed_tools
        resolution["allowed_tool_ids"] = [
            tool_id
            for tool_id in _string_list(resolution.get("allowed_tool_ids"))
            if tool_id not in failed_tool_id_set
        ]
        resolution["ready_tool_ids"] = [
            tool_id
            for tool_id in _string_list(resolution.get("ready_tool_ids"))
            if tool_id not in failed_tool_id_set
        ]
        resolution["allowed_external_tool_ids"] = [
            tool_id
            for tool_id in _string_list(resolution.get("allowed_external_tool_ids"))
            if tool_id not in failed_tool_id_set
        ]
        resolution["available_capabilities"] = _stable_unique_strings(
            [
                capability
                for row in allowed_tools
                if isinstance(row, dict)
                for capability in _string_list(row.get("capabilities"))
            ]
        )
        requirements_blocked = _refresh_requirement_blockers(resolution)
        blocked_by_live_probe = requires_successful_live_probe or requirements_blocked
        degraded_tools = list(resolution.get("degraded_tools", [])) if isinstance(resolution.get("degraded_tools", []), list) else []
        blocked_tools = list(resolution.get("blocked_tools", [])) if isinstance(resolution.get("blocked_tools", []), list) else []
        for tool_id in live_probe_failed_tool_ids:
            target_rows = blocked_tools if blocked_by_live_probe else degraded_tools
            if any(isinstance(row, dict) and str(row.get("tool_id", "")).strip() == tool_id for row in target_rows):
                continue
            ready_row = ready_tools.get(tool_id, {})
            target_rows.append(
                {
                    **ready_row,
                    "tool_id": tool_id,
                    "disposition": "blocked" if requires_successful_live_probe else "degraded",
                    "reasons": ["live_probe_failed"],
                    "missing_requirements": _stable_unique_strings(
                        _string_list(ready_row.get("missing_requirements")) + ["live_probe_failed"]
                    ),
                }
            )
        if blocked_by_live_probe:
            resolution["blocked_tool_ids"] = _stable_unique_strings(
                _string_list(resolution.get("blocked_tool_ids")) + live_probe_failed_tool_ids
            )
            resolution["blocked_tools"] = blocked_tools
            resolution["status"] = "blocked"
            resolution["summary"] = (
                "Required tooling live probes failed for one or more ready tools."
                if requires_successful_live_probe
                else "Required tooling became unavailable after live probes failed."
            )
        else:
            resolution["degraded_tool_ids"] = _stable_unique_strings(
                _string_list(resolution.get("degraded_tool_ids")) + live_probe_failed_tool_ids
            )
            resolution["degraded_tools"] = degraded_tools
        if not blocked_by_live_probe and str(resolution.get("status", "")).strip() != "blocked":
            resolution["status"] = "degraded"
            resolution["summary"] = "Tooling resolved, but live tool probes failed for one or more ready tools."
    resolution["remediation_actions"] = _remediation_actions(resolution)
    prompt_context = _prompt_context(
        resolution=resolution,
        run_id=run_id,
        agent_id=agent_id,
        turn_index=turn_index,
        total_turns=total_turns,
    )
    artifact_payload = {
        "session_id": f"{run_id}:tooling:{turn_index:02d}:{agent_id}",
        "recorded_at_utc": _utc_now_iso(),
        "run_id": run_id,
        "department": department,
        "skill_id": str(skill_cfg.get("id", "")).strip(),
        "workflow_type": str(skill_cfg.get("phase", "")).strip(),
        "selected_family": selected_family,
        "agent_id": agent_id,
        "turn_index": turn_index,
        "turn_count": total_turns,
        "resolution": resolution,
        "prompt_context": prompt_context,
        "live_tool_results": live_tool_results,
    }
    artifact_file = _write_json(
        _session_file(layout, run_id=run_id, turn_index=turn_index, agent_id=agent_id),
        artifact_payload,
    )
    artifact = register_artifact(
        ctx,
        artifact_type="tool_session",
        storage_path=artifact_file,
        lineage={
            "run_id": run_id,
            "kind": "tool_broker_session",
            "turn_index": turn_index,
            "agent_id": agent_id,
            "selected_family": selected_family,
        },
        actor=owner_role,
    )
    resolution_record_id = f"tool-resolution-{run_id}-{turn_index:02d}-{_slug(agent_id)}"
    upsert_authoritative_record(
        ctx,
        record_type="tool_resolution_record",
        record_id=resolution_record_id,
        owner_role=owner_role,
        actor=owner_role,
        state=str(resolution.get("status", "ready")).strip() or "ready",
        provenance={
            "run_id": run_id,
            "skill_id": str(skill_cfg.get("id", "")).strip(),
            "workflow_type": str(skill_cfg.get("phase", "")).strip(),
            "artifact_ids": [artifact["artifact_id"]],
            "agent_id": agent_id,
        },
        data={
            "run_id": run_id,
            "department": department,
            "skill_id": str(skill_cfg.get("id", "")).strip(),
            "workflow_type": str(skill_cfg.get("phase", "")).strip(),
            "selected_family": selected_family,
            "agent_id": agent_id,
            "turn_index": turn_index,
            "status": resolution.get("status"),
            "allowed_tool_ids": list(resolution.get("allowed_tool_ids", [])),
            "ready_tool_ids": list(resolution.get("ready_tool_ids", [])),
            "degraded_tool_ids": list(resolution.get("degraded_tool_ids", [])),
            "blocked_tool_ids": list(resolution.get("blocked_tool_ids", [])),
            "required_tool_ids": list(resolution.get("required_tool_ids", [])),
            "required_capabilities": list(resolution.get("required_capabilities", [])),
            "missing_required_tool_ids": list(resolution.get("missing_required_tool_ids", [])),
            "missing_required_capabilities": list(resolution.get("missing_required_capabilities", [])),
            "available_capabilities": list(resolution.get("available_capabilities", [])),
            "external_tool_ids": list(resolution.get("external_tool_ids", [])),
            "allowed_external_tool_ids": list(resolution.get("allowed_external_tool_ids", [])),
            "quota_decision": resolution.get("quota_decision"),
            "live_execution_status": resolution.get("live_execution_status"),
            "executed_tool_ids": list(resolution.get("executed_tool_ids", [])),
            "artifact_id": artifact["artifact_id"],
        },
    )
    output_record_id = f"tool-output-{run_id}-{turn_index:02d}-{_slug(agent_id)}"
    upsert_authoritative_record(
        ctx,
        record_type="tool_output_record",
        record_id=output_record_id,
        owner_role=owner_role,
        actor=owner_role,
        state="active",
        provenance={
            "run_id": run_id,
            "skill_id": str(skill_cfg.get("id", "")).strip(),
            "workflow_type": str(skill_cfg.get("phase", "")).strip(),
            "artifact_ids": [artifact["artifact_id"]],
            "agent_id": agent_id,
        },
        data={
            "run_id": run_id,
            "department": department,
            "skill_id": str(skill_cfg.get("id", "")).strip(),
            "workflow_type": str(skill_cfg.get("phase", "")).strip(),
            "selected_family": selected_family,
            "agent_id": agent_id,
            "turn_index": turn_index,
            "status": resolution.get("status"),
            "summary": resolution.get("summary"),
            "remediation_actions": list(resolution.get("remediation_actions", [])),
            "quota_decision": resolution.get("quota_decision"),
            "live_execution_status": resolution.get("live_execution_status"),
            "executed_tool_ids": list(resolution.get("executed_tool_ids", [])),
            "live_tool_results": live_tool_results,
            "artifact_id": artifact["artifact_id"],
            "prompt_context": prompt_context,
        },
    )

    backlog_record_id: str | None = None
    if str(resolution.get("status", "")).strip() in {"degraded", "blocked"}:
        backlog_record_id = f"backlog-tooling-{run_id}-{turn_index:02d}-{_slug(agent_id)}"
        upsert_authoritative_record(
            ctx,
            record_type="backlog_item",
            record_id=backlog_record_id,
            owner_role=owner_role,
            actor=owner_role,
            state="active",
            provenance={"run_id": run_id, "tool_resolution_record_id": resolution_record_id},
            data={
                "run_id": run_id,
                "skill_id": str(skill_cfg.get("id", "")).strip(),
                "selected_family": selected_family,
                "agent_id": agent_id,
                "turn_index": turn_index,
                "status": resolution.get("status"),
                "summary": resolution.get("summary"),
                "blocked_tool_ids": list(resolution.get("blocked_tool_ids", [])),
                "degraded_tool_ids": list(resolution.get("degraded_tool_ids", [])),
                "missing_required_capabilities": list(resolution.get("missing_required_capabilities", [])),
                "remediation_actions": list(resolution.get("remediation_actions", [])),
            },
        )

    external_tool_usage = float(len(_string_list(resolution.get("allowed_external_tool_ids"))))
    if external_tool_usage > 0:
        update_budget_usage(
            ctx,
            {"external_tool_quota": external_tool_usage},
            actor=agent_id,
            workflow_id=run_id,
            agent_id=agent_id,
        )

    session_summary = {
        "run_id": run_id,
        "agent_id": agent_id,
        "turn_index": turn_index,
        "status": str(resolution.get("status", "ready")).strip() or "ready",
        "summary": str(resolution.get("summary", "")).strip(),
        "allowed_tool_ids": list(resolution.get("allowed_tool_ids", [])),
        "ready_tool_ids": list(resolution.get("ready_tool_ids", [])),
        "degraded_tool_ids": list(resolution.get("degraded_tool_ids", [])),
        "blocked_tool_ids": list(resolution.get("blocked_tool_ids", [])),
        "required_tool_ids": list(resolution.get("required_tool_ids", [])),
        "required_capabilities": list(resolution.get("required_capabilities", [])),
        "missing_required_tool_ids": list(resolution.get("missing_required_tool_ids", [])),
        "missing_required_capabilities": list(resolution.get("missing_required_capabilities", [])),
        "blocking_reasons": list(resolution.get("blocking_reasons", [])),
        "available_capabilities": list(resolution.get("available_capabilities", [])),
        "quota_decision": str(resolution.get("quota_decision", "not_applicable")).strip() or "not_applicable",
        "external_tool_usage": external_tool_usage,
        "live_execution_status": str(resolution.get("live_execution_status", "not_applicable")).strip() or "not_applicable",
        "executed_tool_ids": list(resolution.get("executed_tool_ids", [])),
        "live_tool_results": live_tool_results,
        "artifact_id": artifact["artifact_id"],
        "artifact_file": artifact_file.as_posix(),
        "tool_resolution_record_id": resolution_record_id,
        "tool_output_record_id": output_record_id,
        "backlog_record_id": backlog_record_id,
        "incident_id": None,
        "prompt_context": prompt_context,
    }
    updated_run = _update_run_tooling_state(
        ctx=ctx,
        run_record=_read_run_record(ctx, run_id),
        skill_cfg=skill_cfg,
        session_summary=session_summary,
        owner_role=owner_role,
    )

    if str(resolution.get("status", "")).strip() in {"degraded", "blocked"}:
        incident = record_tooling_incident(
            ctx,
            run_id=run_id,
            actor=agent_id,
            resolution={
                **resolution,
                "agent_id": agent_id,
                "turn_index": turn_index,
            },
            related_record_ids=_stable_unique_strings(
                [resolution_record_id, output_record_id, backlog_record_id or "", str(updated_run.get("record_id", "")).strip()]
            ),
            related_artifact_ids=[artifact["artifact_id"]],
        )
        session_summary["incident_id"] = str(incident.get("record_id", "")).strip() or str(incident.get("data", {}).get("incident_id", "")).strip()
        updated_run = _update_run_tooling_state(
            ctx=ctx,
            run_record=_read_run_record(ctx, run_id),
            skill_cfg=skill_cfg,
            session_summary=session_summary,
            owner_role=owner_role,
        )

    session = {
        **session_summary,
        "prompt_context": prompt_context,
        "resolution": resolution,
        "artifact_file": artifact_file.as_posix(),
    }
    if str(resolution.get("status", "")).strip() == "blocked":
        raise ToolBrokerBlockedError(
            f"Tooling blocked run '{run_id}' on turn {turn_index} for agent '{agent_id}'",
            session=session,
        )
    return session


__all__ = [
    "ToolBrokerBlockedError",
    "broker_tooling_turn",
]
