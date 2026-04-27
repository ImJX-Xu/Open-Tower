from __future__ import annotations

import json
from typing import Any

from opentower_cli import cli as cli_mod
from opentower_cli import interactive_console as console_mod
from opentower_cli.anthropic_client import AnthropicMessageResponse
from opentower_cli.interactive_console import ConsoleDefaults, InteractiveConsole


class RecordingRunner:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, argv):
        self.calls.append(list(argv or []))
        return 0


class FakeRouterClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def create_message(
        self,
        *,
        system: str,
        user_text: str,
        model: str | None = None,
        max_tokens: int = 1400,
        temperature: float = 0.2,
    ) -> AnthropicMessageResponse:
        return AnthropicMessageResponse(
            id="msg-console-route",
            model=model or "gpt-4o-mini",
            text=json.dumps(self.payload),
            stop_reason="end_turn",
            usage={"input_tokens": 80, "output_tokens": 20},
            raw={},
        )


def build_console(
    *,
    defaults: ConsoleDefaults | None = None,
    router_payload: dict[str, Any] | None = None,
) -> tuple[InteractiveConsole, RecordingRunner, list[str]]:
    runner = RecordingRunner()
    output: list[str] = []

    def _router_factory(_defaults: ConsoleDefaults):
        payload = router_payload or {"action": "answer", "message": "noop"}
        return FakeRouterClient(payload), "gpt-4o-mini"

    console = InteractiveConsole(
        parser=cli_mod.build_parser(),
        command_runner=runner,
        defaults=defaults,
        emit=output.append,
        router_factory=_router_factory,
    )
    return console, runner, output


def test_console_direct_slash_command_applies_company_defaults() -> None:
    console, runner, _output = build_console(
        defaults=ConsoleDefaults(
            company_root="D:/companies/demo",
            provider="ollama",
            model="qwen3:8b",
        )
    )

    assert console.handle_line("/hierarchy") is True
    assert runner.calls == [["hierarchy", "--company-root", "D:/companies/demo"]]


def test_console_slash_command_preserves_windows_backslashes() -> None:
    console, runner, _output = build_console()

    assert console.handle_line(r"/hierarchy --company-root D:\companies\demo") is True
    assert runner.calls == [["hierarchy", "--company-root", r"D:\companies\demo"]]


def test_console_provider_defaults_apply_to_supported_commands() -> None:
    console, runner, _output = build_console(
        defaults=ConsoleDefaults(
            provider="openai-compatible",
            model="gpt-4o-mini",
            api_base_url="https://example.com/v1",
            api_key="sk-test-secret",
        )
    )

    assert console.handle_line("/provider-status") is True
    assert runner.calls == [
        [
            "provider-status",
            "--provider",
            "openai-compatible",
            "--model",
            "gpt-4o-mini",
            "--api-base-url",
            "https://example.com/v1",
            "--api-key",
            "sk-test-secret",
        ]
    ]


def test_console_inline_provider_override_beats_session_default() -> None:
    console, runner, _output = build_console(
        defaults=ConsoleDefaults(
            provider="openai-compatible",
            model="gpt-4o-mini",
            api_base_url="https://example.com/v1",
            api_key="sk-test-secret",
        )
    )

    assert console.handle_line("/provider-status --provider=ollama") is True
    assert runner.calls == [["provider-status", "--provider=ollama"]]


def test_console_explicit_provider_without_session_provider_skips_model_api_defaults() -> None:
    console, runner, _output = build_console(
        defaults=ConsoleDefaults(
            model="gpt-4o-mini",
            api_base_url="https://example.com/v1",
            api_key="sk-test-secret",
        )
    )

    assert console.handle_line("/provider-status --provider=ollama") is True
    assert runner.calls == [["provider-status", "--provider=ollama"]]


def test_console_inline_company_root_override_beats_session_default() -> None:
    console, runner, _output = build_console(
        defaults=ConsoleDefaults(
            company_root="D:/companies/default",
        )
    )

    assert console.handle_line("/hierarchy --company-root=D:/companies/explicit") is True
    assert runner.calls == [["hierarchy", "--company-root=D:/companies/explicit"]]


def test_console_partial_provider_override_keeps_compatible_session_defaults() -> None:
    console, runner, _output = build_console(
        defaults=ConsoleDefaults(
            provider="ollama",
            api_base_url="http://localhost:11434",
        )
    )

    assert console.handle_line("/dispatch --department game --skill game-core-loop-spec --objective test --model qwen3:32b") is True
    assert runner.calls == [
        [
            "dispatch",
            "--department",
            "game",
            "--skill",
            "game-core-loop-spec",
            "--objective",
            "test",
            "--model",
            "qwen3:32b",
            "--provider",
            "ollama",
            "--api-base-url",
            "http://localhost:11434",
        ]
    ]


def test_console_slash_command_preserves_quoted_flag_values() -> None:
    console, runner, _output = build_console()

    assert console.handle_line('/dispatch --department game --skill game-core-loop-spec --objective="Define loop spec"') is True
    assert runner.calls == [
        [
            "dispatch",
            "--department",
            "game",
            "--skill",
            "game-core-loop-spec",
            "--objective=Define loop spec",
        ]
    ]


def test_console_show_command_prints_subcommand_help() -> None:
    console, _runner, output = build_console()

    assert console.handle_line("/show workflow") is True
    rendered = "\n".join(output)
    assert "usage: opentower workflow" in rendered
    assert "--department" in rendered


def test_console_set_and_clear_defaults_keep_company_locator_exclusive() -> None:
    console, _runner, _output = build_console()

    assert console.handle_line("/set company-root D:/companies/demo") is True
    assert console.defaults.company_root == "D:/companies/demo"
    assert console.defaults.company_id is None

    assert console.handle_line("/set company-id demo-company") is True
    assert console.defaults.company_id == "demo-company"
    assert console.defaults.company_root is None

    assert console.handle_line("/clear company-id") is True
    assert console.defaults.company_id is None


def test_console_natural_language_routes_to_existing_cli_command() -> None:
    console, runner, output = build_console(
        defaults=ConsoleDefaults(
            company_root="D:/companies/demo",
            provider="openai-compatible",
            model="gpt-4o-mini",
        ),
        router_payload={
            "action": "run_command",
            "command": [
                "dispatch",
                "--department",
                "game",
                "--skill",
                "game-core-loop-spec",
                "--objective",
                "Define loop spec",
                "--execute",
            ],
        },
    )

    assert console.handle_line("Run the game core loop spec workflow.") is True
    assert runner.calls == [
        [
            "dispatch",
            "--department",
            "game",
            "--skill",
            "game-core-loop-spec",
            "--objective",
            "Define loop spec",
            "--execute",
            "--company-root",
            "D:/companies/demo",
            "--provider",
            "openai-compatible",
            "--model",
            "gpt-4o-mini",
        ]
    ]
    assert any(message.startswith("route: dispatch") for message in output)


def test_console_routed_string_command_preserves_windows_backslashes() -> None:
    console, runner, output = build_console(
        router_payload={
            "action": "run_command",
            "command": r"/hierarchy --company-root D:\companies\demo",
        },
    )

    assert console.handle_line("Show the hierarchy for my Windows company root.") is True
    assert runner.calls == [["hierarchy", "--company-root", r"D:\companies\demo"]]
    assert any(message.startswith("route: hierarchy") for message in output)


def test_console_routed_command_redacts_inline_api_keys() -> None:
    console, runner, output = build_console(
        router_payload={
            "action": "run_command",
            "command": [
                "dispatch",
                "--department",
                "game",
                "--skill",
                "game-core-loop-spec",
                "--objective",
                "Define loop spec",
                "--provider=openai-compatible",
                "--api-key=sk-secret-token",
            ],
        }
    )

    assert console.handle_line("Route a provider-backed dispatch.") is True
    assert runner.calls == [
        [
            "dispatch",
            "--department",
            "game",
            "--skill",
            "game-core-loop-spec",
            "--objective",
            "Define loop spec",
            "--provider=openai-compatible",
            "--api-key=sk-secret-token",
        ]
    ]
    assert any("--api-key=" in message and "sk-secret-token" not in message for message in output)


def test_console_run_command_input_errors_keep_session_alive() -> None:
    console, runner, output = build_console()

    assert console.handle_line("/run nope") is True
    assert runner.calls == []
    assert output == ["Input error: Unknown command: nope"]


def test_console_routed_unknown_command_reports_input_error() -> None:
    console, runner, output = build_console(
        router_payload={
            "action": "run_command",
            "command": ["nope"],
        }
    )

    assert console.handle_line("Run an unsupported command.") is True
    assert runner.calls == []
    assert output == ["Input error: Unknown command: nope"]


def test_cli_console_command_forwards_session_defaults(monkeypatch) -> None:
    observed: dict[str, Any] = {}

    def fake_run_console(*, parser, command_runner, defaults, emit=None, input_fn=None, router_factory=None):
        observed["parser"] = parser
        observed["command_runner"] = command_runner
        observed["defaults"] = defaults
        return 0

    monkeypatch.setattr(console_mod, "run_console", fake_run_console)

    rc = cli_mod.main(
        [
            "console",
            "--company-root",
            "D:/companies/demo",
            "--provider",
            "ollama",
            "--model",
            "qwen3:8b",
        ]
    )

    assert rc == 0
    defaults = observed["defaults"]
    assert defaults.company_root == "D:/companies/demo"
    assert defaults.provider == "ollama"
    assert defaults.model == "qwen3:8b"
