from __future__ import annotations

from opentower_cli.collaboration_kernel import list_memory_entries, load_or_init_kernel
from opentower_cli.company_operator import list_company_instances, operator_chat, operator_status
from opentower_cli.operator_contract import resolve_company_operator_agent_id
from opentower_cli.runtime_layout import instance_runtime_layout
from opentower_cli.runtime_service import load_dispatch_runtime
from tests.cli_runtime_helpers import create_generated_instance, repo_root


def test_generated_instance_has_default_company_operator(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Forge",
    )

    company_cfg, _skills_cfg, runtime_root = load_dispatch_runtime(
        root=root,
        company_id=None,
        company_root=str(instance_root),
    )
    operator_id = resolve_company_operator_agent_id(company_cfg)

    assert runtime_root == instance_root.resolve()
    assert any(
        operator_id in layer.get("agents", [])
        for layer in company_cfg["layers"]
    )
    assert all(
        operator_id in department.get("agents", [])
        for department in company_cfg["departments"]
    )
    assert operator_id.startswith("operator-forge-")


def test_operator_natural_language_respects_llm_selected_workflow(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_operator as company_operator_mod
    from opentower_cli.operator_brain import fallback_operator_decision

    root = repo_root()
    instance_root, _instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator LLM Route Forge",
    )
    workflow = next(row for row in instance_skills["skills"] if row.get("phase") != "build")

    def fake_decide(**kwargs):
        return fallback_operator_decision(
            reply="我选择这个 workflow，并让你确认执行。",
            actions=[
                {
                    "type": "dispatch_workflow",
                    "department": workflow["department"],
                    "skill_id": workflow["id"],
                    "objective": "做一个可玩的浏览器小游戏，并产出代码",
                    "requires_confirmation": True,
                }
            ],
            reason="test",
            routing_rationale="The LLM-selected workflow is preserved for auditability.",
        )

    monkeypatch.setattr(company_operator_mod, "decide_operator_actions", fake_decide)

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": "做一个可玩的浏览器小游戏，并产出代码",
        },
    )

    assert response["selected_workflow"]["skill_id"] == workflow["id"]
    assert response["brain"]["routing_rationale"] == "The LLM-selected workflow is preserved for auditability."
    assert response["action_results"][0]["status"] == "pending_confirmation"


def test_operator_ask_user_surfaces_output_choices(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_operator as company_operator_mod
    from opentower_cli.operator_brain import fallback_operator_decision

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Choices Forge",
    )

    def fake_decide(**kwargs):
        return fallback_operator_decision(
            reply="我需要先确认产出形态。",
            actions=[
                {
                    "type": "ask_user",
                    "question": "你希望这次产出是哪种形态？",
                    "choices": [
                        {"label": "HTML 游戏", "value": "html-game", "recommended": True},
                        {"label": "Python 游戏", "value": "python-game"},
                        {"label": "Markdown 方案", "value": "markdown-plan"},
                        {"label": "JSON 规格", "value": "json-spec"},
                    ],
                }
            ],
            reason="test",
        )

    monkeypatch.setattr(company_operator_mod, "decide_operator_actions", fake_decide)

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": "做一个小游戏",
        },
    )

    assert response["dispatch_request"] is None
    assert response["action_results"][0]["status"] == "needs_user_input"
    assert response["action_results"][0]["choices"][0]["label"] == "HTML 游戏"
    assert "HTML 游戏" in response["reply"]


def test_operator_chat_builds_intake_and_writes_memory(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Memory Forge",
    )
    workflow = instance_skills["skills"][0]

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": f"/dispatch {workflow['department']}/{workflow['id']} 开发一个可运行的像素风原型，并给出验收标准",
        },
    )

    assert response["operator"]["agent_id"].startswith("operator-memory-forge-")
    assert response["selected_workflow"]["department"] == workflow["department"]
    assert response["dispatch_request"]["skill_id"] == response["selected_workflow"]["skill_id"]
    assert response["dispatch_response"] is None

    company_cfg, _skills_cfg, _runtime_root = load_dispatch_runtime(
        root=root,
        company_id=None,
        company_root=str(instance_root),
    )
    ctx = load_or_init_kernel(instance_runtime_layout(instance_root), company_cfg)
    memories = list_memory_entries(ctx, layer="episodic")
    assert any(row.get("memory_type") == "operator_conversation_turn" for row in memories)


def test_operator_chat_can_auto_dispatch_through_handler(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Dispatch Forge",
    )
    workflow = instance_skills["skills"][0]
    captured: dict = {}

    def fake_dispatch(payload: dict) -> dict:
        captured.update(payload)
        return {"run_id": "run-operator-fake", "status": "queued"}

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": f"/dispatch {workflow['department']}/{workflow['id']} 开始做一个测试任务",
            "auto_dispatch": True,
        },
        dispatch_handler=fake_dispatch,
    )

    assert captured["department"] == response["selected_workflow"]["department"]
    assert captured["skill_id"] == response["selected_workflow"]["skill_id"]
    assert captured["async"] is True
    assert response["dispatch_response"]["run_id"] == "run-operator-fake"


def test_operator_status_lists_companies(tmp_path) -> None:
    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Status Forge",
    )

    status = operator_status(root, {"company_root": str(instance_root)}, initialize=True)

    assert status["operator"]["agent_id"].startswith("operator-status-forge-")
    assert status["company"]["company_root"] == instance_root.resolve().as_posix()
    assert status["workflows"]


def test_company_instance_list_can_hide_reference_group(tmp_path) -> None:
    root = repo_root()
    create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Instance List Forge",
    )

    all_rows = list_company_instances(root)
    instance_rows = list_company_instances(root, include_reference=False)

    assert any(row["company_id"] == "repo-global" for row in all_rows)
    assert instance_rows
    assert all(row["company_id"] != "repo-global" for row in instance_rows)
    assert all(row["company_root"] for row in instance_rows)


def test_operator_llm_brain_can_inspect_agent_without_dispatch(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_operator as company_operator_mod
    from opentower_cli.operator_brain import fallback_operator_decision

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Brain Inspect Forge",
    )

    def fake_decide(**kwargs):
        return fallback_operator_decision(
            reply="我先查 agent 状态。",
            actions=[{"type": "inspect_agent", "agent_id": "operator-brain-inspect-forge-operator"}],
            reason="test",
        )

    monkeypatch.setattr(company_operator_mod, "decide_operator_actions", fake_decide)

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": "看看总管 agent 状态",
        },
    )

    assert response["dispatch_response"] is None
    assert response["action_results"][0]["type"] == "inspect_agent"
    assert response["action_results"][0]["status"] == "ok"


def test_operator_llm_dispatch_respects_confirmation_gate(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_operator as company_operator_mod
    from opentower_cli.operator_brain import fallback_operator_decision

    root = repo_root()
    instance_root, _instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Brain Gate Forge",
    )
    workflow = instance_skills["skills"][0]
    called = False

    def fake_decide(**kwargs):
        return fallback_operator_decision(
            reply="我已准备下发。",
            actions=[
                {
                    "type": "dispatch_workflow",
                    "department": workflow["department"],
                    "skill_id": workflow["id"],
                    "objective": "做一个长程任务",
                    "requires_confirmation": True,
                }
            ],
            reason="test",
        )

    def fake_dispatch(payload: dict) -> dict:
        nonlocal called
        called = True
        return {"run_id": "run-should-not-start"}

    monkeypatch.setattr(company_operator_mod, "decide_operator_actions", fake_decide)

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": "做一个长程任务",
        },
        dispatch_handler=fake_dispatch,
    )

    assert called is False
    assert response["dispatch_response"] is None
    assert response["action_results"][0]["status"] == "pending_confirmation"


def test_operator_llm_dispatch_executes_when_user_allows(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_operator as company_operator_mod
    from opentower_cli.operator_brain import fallback_operator_decision

    root = repo_root()
    instance_root, _instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Brain Execute Forge",
    )
    workflow = instance_skills["skills"][0]

    def fake_decide(**kwargs):
        return fallback_operator_decision(
            reply="我会执行。",
            actions=[
                {
                    "type": "dispatch_workflow",
                    "department": workflow["department"],
                    "skill_id": workflow["id"],
                    "objective": "开始执行测试任务",
                    "requires_confirmation": True,
                }
            ],
            reason="test",
        )

    def fake_dispatch(payload: dict) -> dict:
        return {"run_id": "run-operator-brain", "status": "queued", "skill_id": payload["skill_id"]}

    monkeypatch.setattr(company_operator_mod, "decide_operator_actions", fake_decide)

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": "开始执行测试任务",
            "auto_dispatch": True,
        },
        dispatch_handler=fake_dispatch,
    )

    assert response["dispatch_response"]["run_id"] == "run-operator-brain"
    assert response["action_results"][0]["status"] == "executed"


def test_operator_chat_does_not_accept_provider_payload_overrides(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_operator as company_operator_mod
    from opentower_cli.operator_brain import fallback_operator_decision

    root = repo_root()
    instance_root, _instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Auth Boundary Forge",
    )
    workflow = instance_skills["skills"][0]
    brain_kwargs: dict = {}
    dispatch_payload: dict = {}

    def fake_decide(**kwargs):
        brain_kwargs.update(kwargs)
        return fallback_operator_decision(
            reply="Prepared dispatch.",
            actions=[
                {
                    "type": "dispatch_workflow",
                    "department": workflow["department"],
                    "skill_id": workflow["id"],
                    "objective": "Auth boundary task",
                    "requires_confirmation": False,
                }
            ],
            reason="test",
        )

    def fake_dispatch(payload: dict) -> dict:
        dispatch_payload.update(payload)
        return {"run_id": "run-auth-boundary", "status": "queued"}

    monkeypatch.setattr(company_operator_mod, "decide_operator_actions", fake_decide)

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": "Start a small task.",
            "auto_dispatch": True,
            "provider": "openai-compatible",
            "model": "wrong-model",
            "api_base_url": "https://example.invalid/v1",
            "api_key": "sk-test",
        },
        dispatch_handler=fake_dispatch,
    )

    assert response["dispatch_response"]["run_id"] == "run-auth-boundary"
    assert all(key not in brain_kwargs for key in ("provider", "model", "api_base_url", "api_key"))
    assert all(key not in dispatch_payload for key in ("provider", "model", "api_base_url", "api_key"))


def test_operator_natural_language_does_not_rule_route_on_llm_failure(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_operator as company_operator_mod
    from opentower_cli.anthropic_client import ProviderError

    root = repo_root()
    instance_root, _instance_company, _instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator No Rule Fallback Forge",
    )

    def fake_decide(**kwargs):
        raise ProviderError("provider down")

    monkeypatch.setattr(company_operator_mod, "decide_operator_actions", fake_decide)

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": "开始做一个测试任务",
        },
    )

    assert response["dispatch_request"] is None
    assert response["action_results"] == [{"type": "reply", "status": "ok"}]
    assert response["brain"]["fallback_reason"] == "provider down"
    assert "自然语言不会切换到本地规则路由" in response["reply"]


def test_operator_slash_dispatch_uses_exact_workflow_without_llm(tmp_path, monkeypatch) -> None:
    from opentower_cli import company_operator as company_operator_mod

    root = repo_root()
    instance_root, _instance_company, instance_skills = create_generated_instance(
        root=root,
        tmp_path=tmp_path,
        company_name="Operator Slash Forge",
    )
    workflow = instance_skills["skills"][0]

    def fail_if_called(**kwargs):
        raise AssertionError("slash commands must not call the LLM brain")

    monkeypatch.setattr(company_operator_mod, "decide_operator_actions", fail_if_called)

    response = operator_chat(
        root,
        {
            "company_root": str(instance_root),
            "message": f"/dispatch {workflow['department']}/{workflow['id']} 做一个显式命令任务",
        },
    )

    assert response["brain"]["provider"] == "local-command"
    assert response["selected_workflow"]["skill_id"] == workflow["id"]
    assert response["action_results"][0]["status"] == "pending_confirmation"


def test_operator_brain_model_default_reads_root_auth_json(tmp_path, monkeypatch) -> None:
    from opentower_cli.operator_brain import _default_model_for_provider

    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "auth.json").write_text(
        '{"OPENTOWER_OPENAI_MODEL":"deepseek-chat"}',
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENTOWER_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(project_root))

    assert _default_model_for_provider("openai-compatible") == "deepseek-chat"


def test_workflow_executor_model_default_reads_root_auth_json(tmp_path, monkeypatch) -> None:
    from opentower_cli.workflow_executor import _resolve_model

    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "auth.json").write_text(
        '{"OPENTOWER_MODEL_PROVIDER":"openai-compatible","OPENTOWER_OPENAI_MODEL":"deepseek-v4-flash"}',
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENTOWER_MODEL_PROVIDER", raising=False)
    monkeypatch.setenv("OPENTOWER_OPENAI_MODEL", "gpt-4o-mini")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENTOWER_RUNTIME_OVERRIDE_ACTIVE", raising=False)
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(project_root))

    assert _resolve_model({"model": "sonnet"}) == "deepseek-v4-flash"


def test_operator_history_ignores_transient_health_replies() -> None:
    from opentower_cli.company_operator import _operator_history

    status = {
        "memory": {
            "recent": [
                {"created_at_utc": "1", "reply": "正常业务上文"},
                {"created_at_utc": "2", "reply": "LLM 总管暂时不可用，我已切换到本地规则模式处理。"},
            ]
        }
    }

    assert _operator_history(status) == [
        {"role": "operator", "created_at_utc": "1", "content": "正常业务上文"}
    ]
