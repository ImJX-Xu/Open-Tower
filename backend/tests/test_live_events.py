from __future__ import annotations

from types import SimpleNamespace

from opentower_cli import api_server as api_server_mod
from opentower_cli.live_events import RunEventStore, make_run_progress_callback
from opentower_cli.runtime_layout import repo_runtime_layout


def test_run_event_store_persists_and_replays_events(tmp_path) -> None:
    layout = repo_runtime_layout(tmp_path)
    store = RunEventStore()
    store.append(
        run_id="run-live",
        event="turn_completed",
        payload={
            "agent_id": "designer",
            "usage": {"input_tokens": 12, "output_tokens": 8},
            "token_delta": 20,
            "output_preview": "done",
        },
        layout=layout,
    )

    snapshot = store.snapshot(run_id="run-live", layout=layout).as_dict()

    assert snapshot["status"] == "running"
    assert snapshot["totals"]["tokens"] == 20
    assert snapshot["totals"]["turns"] == 1
    assert (layout.root / "agent_runtime" / "events" / "run-live.jsonl").exists()

    replayed = RunEventStore().snapshot(run_id="run-live", layout=layout).as_dict()
    assert replayed["events"][0]["agent_id"] == "designer"
    assert replayed["totals"]["tokens"] == 20


def test_progress_callback_maps_workflow_events(tmp_path) -> None:
    layout = repo_runtime_layout(tmp_path)
    store = RunEventStore()
    callback = make_run_progress_callback(store=store, layout=layout, run_id="run-progress")

    callback(
        {
            "event": "workflow_started",
            "run_id": "run-progress",
            "department": "game",
            "skill_id": "game-core-loop-spec",
            "turn_count": 2,
        }
    )
    callback(
        {
            "event": "turn_completed",
            "run_id": "run-progress",
            "agent_id": "designer",
            "display_name": "Designer",
            "model": "test-model",
            "code_tool_profile": "reader",
            "allowed_code_tools": ["read_file", "grep"],
            "usage": {"input_tokens": 5, "output_tokens": 7},
            "output_text": "x" * 1300,
        }
    )
    callback({"event": "workflow_completed", "run_id": "run-progress"})

    snapshot = store.snapshot(run_id="run-progress", layout=layout).as_dict()

    assert [event["event"] for event in snapshot["events"]] == ["run_started", "turn_completed", "run_completed"]
    assert snapshot["status"] == "completed"
    assert snapshot["events"][1]["token_delta"] == 12
    assert snapshot["events"][1]["code_tool_profile"] == "reader"
    assert snapshot["events"][1]["allowed_code_tools"] == ["read_file", "grep"]
    assert len(snapshot["events"][1]["output_preview"]) < 1300


def test_progress_callback_maps_tool_action_events(tmp_path) -> None:
    layout = repo_runtime_layout(tmp_path)
    store = RunEventStore()
    callback = make_run_progress_callback(store=store, layout=layout, run_id="run-tools")

    callback(
        {
            "event": "tool_action_completed",
            "run_id": "run-tools",
            "agent_id": "coder",
            "display_name": "Coder",
            "tool_iteration": 1,
            "action_index": 1,
            "tool_name": "write_file",
            "tool_status": "success",
            "tool_summary": "Created src/example.ts.",
            "path": "src/example.ts",
            "changed_files": ["src/example.ts"],
            "duration_ms": 12,
            "output_text": "Created src/example.ts.",
        }
    )

    event = store.snapshot(run_id="run-tools", layout=layout).as_dict()["events"][0]

    assert event["event"] == "tool_action_completed"
    assert event["tool_name"] == "write_file"
    assert event["tool_status"] == "success"
    assert event["changed_files"] == ["src/example.ts"]
    assert event["duration_ms"] == 12


def test_async_dispatch_response_starts_job_and_exposes_event_urls(monkeypatch, tmp_path) -> None:
    layout = repo_runtime_layout(tmp_path)
    result = SimpleNamespace(
        run_id="run-async",
        department="game",
        skill_id="game-core-loop-spec",
        phase="design",
        selected_family="game-family",
        loop_id="game:design",
        stage_id="design",
        cycle_id="game:design:run-async",
        agents=["designer"],
        handoff_chain=["designer"],
        escalation_path=[],
        acceptance_checks=[],
        log_file=tmp_path / "run-async.json",
    )
    bundle = SimpleNamespace(
        runtime=SimpleNamespace(runtime_root=None, company_cfg={}, skills_cfg={}),
        dispatch_result=result,
        execution_result=None,
        runtime_layout=layout,
        kernel_ctx=None,
    )

    def fake_dispatch_and_maybe_execute(**kwargs):
        assert kwargs["execute"] is False
        return bundle

    class FakeJobRegistry:
        def start_execution(self, **kwargs):
            assert kwargs["execution_bundle"] is bundle
            return {
                "job_id": "job-async",
                "run_id": "run-async",
                "status": "queued",
                "created_at_utc": "2026-01-01T00:00:00+00:00",
                "updated_at_utc": "2026-01-01T00:00:00+00:00",
            }

    monkeypatch.setattr(api_server_mod, "dispatch_and_maybe_execute", fake_dispatch_and_maybe_execute)
    store = RunEventStore()

    response = api_server_mod._prepare_dispatch_result(
        root=tmp_path,
        payload={
            "department": "game",
            "skill_id": "game-core-loop-spec",
            "objective": "test",
            "execute": True,
            "async": True,
        },
        event_store=store,
        job_registry=FakeJobRegistry(),
    )

    snapshot = store.snapshot(run_id="run-async", layout=layout).as_dict()
    assert response["status"] == "queued"
    assert response["events_url"] == "/runs/run-async/events"
    assert response["snapshot_url"] == "/runs/run-async/events/snapshot"
    assert snapshot["events"][0]["event"] == "dispatch_completed"
