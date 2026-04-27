from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
import threading
from typing import Any
from uuid import uuid4

from .live_events import RunEventStore, make_run_progress_callback
from .runtime_layout import repo_runtime_layout
from .runtime_service import skill_config
from .workflow_executor import execute_workflow


def bundle_runtime_layout(repo_root: Path, execution_bundle: Any) -> Any:
    if execution_bundle.runtime_layout is not None:
        return execution_bundle.runtime_layout
    return repo_runtime_layout(repo_root)


class AsyncRunRegistry:
    def __init__(
        self,
        *,
        event_store: RunEventStore,
        temporary_env: Callable[[dict[str, str]], Any],
    ) -> None:
        self._event_store = event_store
        self._temporary_env = temporary_env
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._execution_lock = threading.Lock()

    def start_execution(
        self,
        *,
        repo_root: Path,
        execution_bundle: Any,
        env_overrides: dict[str, str],
        max_tokens: int,
        temperature: float,
    ) -> dict[str, Any]:
        result = execution_bundle.dispatch_result
        layout = bundle_runtime_layout(repo_root, execution_bundle)
        job_id = f"job-{uuid4().hex[:12]}"
        job = {
            "job_id": job_id,
            "run_id": result.run_id,
            "status": "queued",
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self._jobs[job_id] = dict(job)
        thread = threading.Thread(
            target=self._execute_job,
            kwargs={
                "job_id": job_id,
                "repo_root": repo_root,
                "execution_bundle": execution_bundle,
                "layout": layout,
                "env_overrides": dict(env_overrides),
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            name=f"opentower-run-{result.run_id}",
            daemon=True,
        )
        thread.start()
        return job

    def _update_job(self, job_id: str, **updates: Any) -> None:
        with self._lock:
            current = self._jobs.get(job_id, {})
            current.update(updates)
            current["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
            self._jobs[job_id] = current

    def _execute_job(
        self,
        *,
        job_id: str,
        repo_root: Path,
        execution_bundle: Any,
        layout: Any,
        env_overrides: dict[str, str],
        max_tokens: int,
        temperature: float,
    ) -> None:
        result = execution_bundle.dispatch_result
        run_id = result.run_id
        try:
            with self._execution_lock:
                self._update_job(job_id, status="running")
                progress_callback = make_run_progress_callback(
                    store=self._event_store,
                    layout=layout,
                    run_id=run_id,
                )
                with self._temporary_env(env_overrides):
                    execution = execute_workflow(
                        repo_root=repo_root,
                        company_cfg=execution_bundle.runtime.company_cfg,
                        skill_cfg=skill_config(
                            execution_bundle.runtime.skills_cfg,
                            department=result.department,
                            skill_id=result.skill_id,
                        ),
                        department=result.department,
                        objective=result.objective,
                        run_id=run_id,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        runtime_layout=execution_bundle.runtime_layout,
                        kernel_ctx=execution_bundle.kernel_ctx,
                        progress_callback=progress_callback,
                    )
                if not self._event_store.has_terminal_event(run_id=run_id):
                    self._event_store.append(
                        run_id=run_id,
                        event="run_completed",
                        payload={
                            "department": result.department,
                            "skill_id": result.skill_id,
                            "phase": result.phase,
                            "stage_id": result.stage_id,
                            "loop_id": result.loop_id,
                            "turn_count": len(execution.turns),
                            "transcript_file": execution.transcript_file.as_posix(),
                            "final_output_file": execution.final_output_file.as_posix(),
                            "group_chat_file": execution.group_chat_file.as_posix(),
                        },
                        layout=layout,
                    )
            self._update_job(job_id, status="completed")
        except Exception as exc:
            self._event_store.append(
                run_id=run_id,
                event="run_failed",
                payload={
                    "department": result.department,
                    "skill_id": result.skill_id,
                    "phase": result.phase,
                    "stage_id": result.stage_id,
                    "loop_id": result.loop_id,
                    "error": str(exc),
                },
                layout=layout,
            )
            self._update_job(job_id, status="failed", error=str(exc))
