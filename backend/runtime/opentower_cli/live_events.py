from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import time
from typing import Any

from .runtime_layout import RuntimeLayout


TERMINAL_EVENTS = {"run_completed", "run_failed"}
EVENT_STATUS = {
    "dispatch_completed": "queued",
    "run_started": "running",
    "workflow_started": "running",
    "turn_started": "running",
    "tool_action_started": "running",
    "tool_action_completed": "running",
    "tool_action_failed": "running",
    "turn_completed": "running",
    "run_completed": "completed",
    "workflow_completed": "completed",
    "run_failed": "failed",
}
MAX_OUTPUT_PREVIEW_CHARS = 1200


@dataclass(frozen=True)
class RunEventSnapshot:
    run_id: str
    status: str
    events: list[dict[str, Any]]
    totals: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "events": self.events,
            "totals": self.totals,
        }


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_events_dir(layout: RuntimeLayout) -> Path:
    return layout.root / "agent_runtime" / "events"


def run_event_file(layout: RuntimeLayout, run_id: str) -> Path:
    return run_events_dir(layout) / f"{run_id}.jsonl"


def output_preview(text: Any, *, limit: int = MAX_OUTPUT_PREVIEW_CHARS) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    return f"{value[:limit].rstrip()}..."


def token_delta(usage: Any) -> int | None:
    if not isinstance(usage, dict):
        return None
    total = 0
    found = False
    for key in ("input_tokens", "output_tokens"):
        try:
            total += int(usage.get(key, 0))
            found = found or key in usage
        except (TypeError, ValueError):
            return None
    return total if found else None


def _json_default(value: Any) -> str:
    if isinstance(value, Path):
        return value.as_posix()
    return str(value)


def _compact_payload(payload: dict[str, Any]) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    for key, value in payload.items():
        if value is None:
            continue
        if isinstance(value, str) and not value:
            continue
        compact[key] = value
    return compact


class RunEventStore:
    def __init__(self, *, max_memory_runs: int = 80) -> None:
        self._max_memory_runs = max_memory_runs
        self._events_by_run: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self._paths_by_run: dict[str, Path] = {}
        self._condition = threading.Condition(threading.RLock())

    def register_run(self, *, run_id: str, layout: RuntimeLayout) -> Path:
        event_file = run_event_file(layout, run_id)
        with self._condition:
            self._paths_by_run[run_id] = event_file
            self._ensure_loaded_locked(run_id)
        return event_file

    def append(
        self,
        *,
        run_id: str,
        event: str,
        payload: dict[str, Any] | None = None,
        layout: RuntimeLayout | None = None,
    ) -> dict[str, Any]:
        if layout is not None:
            self.register_run(run_id=run_id, layout=layout)
        with self._condition:
            self._ensure_loaded_locked(run_id)
            events = self._events_by_run.setdefault(run_id, [])
            sequence = len(events) + 1
            record = {
                "event_id": f"{run_id}:{sequence}",
                "sequence": sequence,
                "run_id": run_id,
                "event": event,
                "timestamp_utc": utc_now_iso(),
                "status": EVENT_STATUS.get(event, "running"),
            }
            record.update(_compact_payload(payload or {}))
            events.append(record)
            self._events_by_run.move_to_end(run_id)
            self._trim_memory_locked()
            self._write_event_locked(run_id, record)
            self._condition.notify_all()
            return dict(record)

    def snapshot(self, *, run_id: str, layout: RuntimeLayout | None = None) -> RunEventSnapshot:
        if layout is not None:
            self.register_run(run_id=run_id, layout=layout)
        with self._condition:
            self._ensure_loaded_locked(run_id)
            events = [dict(event) for event in self._events_by_run.get(run_id, [])]
        return RunEventSnapshot(
            run_id=run_id,
            status=self._status_for(events),
            events=events,
            totals=self._totals_for(events),
        )

    def wait_for_events(
        self,
        *,
        run_id: str,
        after_sequence: int = 0,
        timeout: float = 15.0,
    ) -> list[dict[str, Any]]:
        deadline = time.monotonic() + timeout
        with self._condition:
            self._ensure_loaded_locked(run_id)
            while True:
                events = [
                    dict(event)
                    for event in self._events_by_run.get(run_id, [])
                    if int(event.get("sequence", 0) or 0) > after_sequence
                ]
                if events:
                    return events
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                self._condition.wait(timeout=remaining)

    def has_terminal_event(self, *, run_id: str) -> bool:
        with self._condition:
            self._ensure_loaded_locked(run_id)
            return any(str(event.get("event", "")).strip() in TERMINAL_EVENTS for event in self._events_by_run.get(run_id, []))

    def _ensure_loaded_locked(self, run_id: str) -> None:
        if run_id in self._events_by_run:
            self._events_by_run.move_to_end(run_id)
            return
        events: list[dict[str, Any]] = []
        event_file = self._paths_by_run.get(run_id)
        if event_file is not None and event_file.exists():
            for line in event_file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(payload, dict):
                    events.append(payload)
        self._events_by_run[run_id] = events
        self._trim_memory_locked()

    def _trim_memory_locked(self) -> None:
        while len(self._events_by_run) > self._max_memory_runs:
            self._events_by_run.popitem(last=False)

    def _write_event_locked(self, run_id: str, event: dict[str, Any]) -> None:
        event_file = self._paths_by_run.get(run_id)
        if event_file is None:
            return
        event_file.parent.mkdir(parents=True, exist_ok=True)
        with event_file.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, default=_json_default, sort_keys=True) + "\n")

    @staticmethod
    def _status_for(events: list[dict[str, Any]]) -> str:
        if not events:
            return "empty"
        for event in reversed(events):
            event_name = str(event.get("event", "")).strip()
            if event_name in TERMINAL_EVENTS:
                return str(event.get("status", EVENT_STATUS.get(event_name, "completed"))).strip()
        return str(events[-1].get("status", EVENT_STATUS.get(str(events[-1].get("event", "")), "running"))).strip()

    @staticmethod
    def _totals_for(events: list[dict[str, Any]]) -> dict[str, Any]:
        tokens = 0
        known_token_events = 0
        agent_ids: set[str] = set()
        turns = 0
        for event in events:
            agent_id = str(event.get("agent_id", "")).strip()
            if agent_id:
                agent_ids.add(agent_id)
            if event.get("event") == "turn_completed":
                turns += 1
            delta = event.get("token_delta")
            if isinstance(delta, (int, float)):
                tokens += int(delta)
                known_token_events += 1
        return {
            "tokens": tokens,
            "token_usage_known": known_token_events > 0,
            "turns": turns,
            "agents": len(agent_ids),
        }


def make_run_progress_callback(
    *,
    store: RunEventStore,
    layout: RuntimeLayout,
    run_id: str,
) -> Any:
    def callback(payload: dict[str, Any]) -> None:
        if not isinstance(payload, dict):
            return
        source_event = str(payload.get("event", "")).strip()
        if not source_event:
            return
        event_name = {
            "workflow_started": "run_started",
            "workflow_completed": "run_completed",
        }.get(source_event, source_event)
        usage = payload.get("usage")
        delta = token_delta(usage)
        event_payload = {
            "source_event": source_event,
            "department": payload.get("department"),
            "skill_id": payload.get("skill_id"),
            "phase": payload.get("phase"),
            "stage_id": payload.get("stage_id"),
            "loop_id": payload.get("loop_id"),
            "provider": payload.get("provider"),
            "turn_index": payload.get("turn_index"),
            "turn_count": payload.get("turn_count"),
            "agent_id": payload.get("agent_id"),
            "display_name": payload.get("display_name"),
            "model": payload.get("model"),
            "code_tool_profile": payload.get("code_tool_profile"),
            "allowed_code_tools": payload.get("allowed_code_tools") if isinstance(payload.get("allowed_code_tools"), list) else None,
            "stop_reason": payload.get("stop_reason"),
            "usage": usage if isinstance(usage, dict) else None,
            "token_delta": delta,
            "output_preview": output_preview(payload.get("output_text")),
            "tool_iteration": payload.get("tool_iteration"),
            "action_index": payload.get("action_index"),
            "tool_name": payload.get("tool_name"),
            "tool_action": payload.get("tool_action") if isinstance(payload.get("tool_action"), dict) else None,
            "tool_status": payload.get("tool_status"),
            "tool_summary": payload.get("tool_summary"),
            "path": payload.get("path"),
            "command": payload.get("command"),
            "changed_files": payload.get("changed_files") if isinstance(payload.get("changed_files"), list) else None,
            "returncode": payload.get("returncode"),
            "duration_ms": payload.get("duration_ms"),
            "transcript_file": payload.get("transcript_file"),
            "final_output_file": payload.get("final_output_file"),
            "group_chat_file": payload.get("group_chat_file"),
            "error": payload.get("error"),
        }
        store.append(run_id=run_id, event=event_name, payload=event_payload, layout=layout)

    return callback
