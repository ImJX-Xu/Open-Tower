from __future__ import annotations

import argparse
import json
import os
import shlex
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from .anthropic_client import API_URL as ANTHROPIC_API_URL
from .anthropic_client import API_VERSION as ANTHROPIC_API_VERSION
from .anthropic_client import DEFAULT_MODEL as ANTHROPIC_DEFAULT_MODEL
from .anthropic_client import AnthropicMessagesClient, ProviderError
from .ollama_client import DEFAULT_MODEL as OLLAMA_DEFAULT_MODEL
from .ollama_client import OllamaMessagesClient
from .openai_compatible_client import DEFAULT_MODEL as OPENAI_COMPATIBLE_DEFAULT_MODEL
from .openai_compatible_client import OpenAICompatibleMessagesClient
from .provider_runtime import normalize_provider_name


CommandRunner = Callable[[Sequence[str] | None], int]
EmitFn = Callable[[str], None]
InputFn = Callable[[str], str]
RouterFactory = Callable[["ConsoleDefaults"], tuple[Any, str]]
_DEFAULT_KEY_ALIASES = {
    "company-id": "company_id",
    "company_id": "company_id",
    "company-root": "company_root",
    "company_root": "company_root",
    "provider": "provider",
    "model": "model",
    "api-base-url": "api_base_url",
    "api_base_url": "api_base_url",
    "api-key": "api_key",
    "api_key": "api_key",
}
_LOCATOR_DEFAULTS = ("company_id", "company_root")
_PROVIDER_DEFAULTS = ("provider", "model", "api_base_url", "api_key")


@dataclass
class ConsoleDefaults:
    company_id: str | None = None
    company_root: str | None = None
    provider: str | None = None
    model: str | None = None
    api_base_url: str | None = None
    api_key: str | None = None

    def display_rows(self) -> list[tuple[str, str]]:
        rows = [
            ("company_id", self.company_id or "-"),
            ("company_root", self.company_root or "-"),
            ("provider", self.provider or "-"),
            ("model", self.model or "-"),
            ("api_base_url", self.api_base_url or "-"),
            ("api_key", _mask_secret(self.api_key)),
        ]
        return rows


@dataclass(frozen=True)
class OptionSpec:
    dest: str
    option_strings: tuple[str, ...]
    required: bool
    help_text: str
    choices: tuple[str, ...]


@dataclass(frozen=True)
class CommandSpec:
    name: str
    help_text: str
    parser: argparse.ArgumentParser
    options_by_dest: dict[str, OptionSpec]

    def catalog_line(self) -> str:
        required = [
            _preferred_option_name(option.option_strings)
            for option in self.options_by_dest.values()
            if option.required and option.option_strings
        ]
        optional = [
            _preferred_option_name(option.option_strings)
            for option in self.options_by_dest.values()
            if not option.required and option.option_strings
        ]
        parts = [f"{self.name}: {self.help_text or '-'}"]
        if required:
            parts.append(f"required={', '.join(required)}")
        if optional:
            parts.append(f"optional={', '.join(optional)}")
        return " | ".join(parts)


def _mask_secret(value: str | None) -> str:
    if not value:
        return "-"
    if len(value) <= 4:
        return "*" * len(value)
    return f"{'*' * max(len(value) - 4, 4)}{value[-4:]}"


def _strip_matching_quotes(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in {'"', "'"}:
        return token[1:-1]
    return token


def _tokenize_console_input(text: str) -> list[str]:
    lexer = shlex.shlex(text, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    return [str(token) for token in lexer if str(token).strip()]


def _preferred_option_name(option_strings: Sequence[str]) -> str:
    for option in option_strings:
        if option.startswith("--"):
            return option
    return option_strings[0] if option_strings else ""


def _subparsers(parser: argparse.ArgumentParser) -> tuple[dict[str, argparse.ArgumentParser], dict[str, str]]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            help_by_name: dict[str, str] = {}
            for choice_action in getattr(action, "_choices_actions", []):
                if not isinstance(choice_action, argparse.Action):
                    continue
                choice_name = str(getattr(choice_action, "dest", "") or "").strip()
                if choice_name:
                    help_by_name[choice_name] = str(getattr(choice_action, "help", "") or "").strip()
            parsers = {
                str(name): subparser
                for name, subparser in action.choices.items()
                if isinstance(subparser, argparse.ArgumentParser)
            }
            return parsers, help_by_name
    return {}, {}


def _build_command_specs(parser: argparse.ArgumentParser) -> dict[str, CommandSpec]:
    specs: dict[str, CommandSpec] = {}
    subparser_map, help_by_name = _subparsers(parser)
    for name, subparser in subparser_map.items():
        options: dict[str, OptionSpec] = {}
        for action in subparser._actions:
            if not action.option_strings or isinstance(action, argparse._HelpAction):
                continue
            options[str(action.dest)] = OptionSpec(
                dest=str(action.dest),
                option_strings=tuple(str(item) for item in action.option_strings),
                required=bool(getattr(action, "required", False)),
                help_text=str(getattr(action, "help", "") or "").strip(),
                choices=tuple(str(item) for item in getattr(action, "choices", []) or ()),
            )
        specs[name] = CommandSpec(
            name=name,
            help_text=str(getattr(subparser, "description", "") or getattr(subparser, "_description", "") or "").strip()
            or help_by_name.get(name, "")
            or str(getattr(subparser, "usage", "") or "").strip()
            or str(getattr(subparser, "prog", "") or "").strip(),
            parser=subparser,
            options_by_dest=options,
        )
    return specs


def _default_router_factory(defaults: ConsoleDefaults) -> tuple[Any, str]:
    provider = normalize_provider_name(defaults.provider) if defaults.provider else normalize_provider_name()
    if provider == "ollama":
        return (
            OllamaMessagesClient(
                api_url=defaults.api_base_url or None,
                api_key=defaults.api_key or None,
            ),
            defaults.model or os.environ.get("OPENTOWER_OLLAMA_MODEL", "").strip() or os.environ.get("OLLAMA_MODEL", "").strip() or OLLAMA_DEFAULT_MODEL,
        )
    if provider == "openai-compatible":
        return (
            OpenAICompatibleMessagesClient(
                api_url=defaults.api_base_url or None,
                api_key=defaults.api_key or None,
            ),
            defaults.model
            or os.environ.get("OPENTOWER_OPENAI_MODEL", "").strip()
            or os.environ.get("OPENAI_MODEL", "").strip()
            or OPENAI_COMPATIBLE_DEFAULT_MODEL,
        )
    return (
        AnthropicMessagesClient(
            api_key=defaults.api_key or None,
            api_url=defaults.api_base_url or ANTHROPIC_API_URL,
            api_version=ANTHROPIC_API_VERSION,
        ),
        defaults.model or os.environ.get("OPENTOWER_CLAUDE_MODEL", "").strip() or os.environ.get("ANTHROPIC_MODEL", "").strip() or ANTHROPIC_DEFAULT_MODEL,
    )


def _extract_json_payload(text: str) -> dict[str, Any]:
    candidate = str(text).strip()
    if candidate.startswith("```"):
        lines = candidate.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        candidate = "\n".join(lines).strip()
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("Router did not return JSON.")
        payload = json.loads(candidate[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("Router JSON must be an object.")
    return payload


def _normalize_routed_command(command: Any) -> list[str]:
    tokens: list[str]
    if isinstance(command, str):
        tokens = _tokenize_console_input(command)
    elif isinstance(command, list):
        tokens = [str(item).strip() for item in command if str(item).strip()]
    else:
        raise ValueError("Router command must be a string or list.")
    if not tokens:
        raise ValueError("Router command is empty.")
    if tokens[0].lower() in {"python", "python.exe", "py"} and len(tokens) >= 3 and tokens[1] == "-m" and tokens[2] in {"opentower_cli", "opentower"}:
        tokens = tokens[3:]
    if tokens and tokens[0] in {"opentower", "opentower_cli"}:
        tokens = tokens[1:]
    if tokens and tokens[0].startswith("/"):
        tokens[0] = tokens[0][1:]
    if not tokens:
        raise ValueError("Router command is empty.")
    return tokens


def _redacted_command(tokens: Sequence[str]) -> str:
    rendered: list[str] = []
    redact_next = False
    for token in tokens:
        text = str(token)
        if redact_next:
            rendered.append(_mask_secret(text))
            redact_next = False
            continue
        if text.startswith("--api-key="):
            rendered.append(f"--api-key={_mask_secret(text.split('=', 1)[1])}")
            continue
        rendered.append(text)
        if text == "--api-key":
            redact_next = True
    return " ".join(rendered)


def _option_present(argv: Sequence[str], option_strings: Sequence[str]) -> bool:
    normalized = [str(option) for option in option_strings if str(option)]
    for token in argv:
        text = str(token)
        if text in normalized:
            return True
        if any(text.startswith(f"{option}=") for option in normalized):
            return True
    return False


def _option_value(argv: Sequence[str], option_strings: Sequence[str]) -> str | None:
    for index, token in enumerate(argv):
        text = str(token)
        if text in option_strings:
            if index + 1 >= len(argv):
                return None
            return str(argv[index + 1]).strip() or None
        for option in option_strings:
            prefix = f"{option}="
            if text.startswith(prefix):
                return text[len(prefix):].strip() or None
    return None


class InteractiveConsole:
    def __init__(
        self,
        *,
        parser: argparse.ArgumentParser,
        command_runner: CommandRunner,
        defaults: ConsoleDefaults | None = None,
        emit: EmitFn | None = None,
        input_fn: InputFn | None = None,
        router_factory: RouterFactory | None = None,
    ) -> None:
        self.parser = parser
        self.command_runner = command_runner
        self.defaults = defaults or ConsoleDefaults()
        self.emit = emit or (lambda text: print(text, flush=True))
        self.input_fn = input_fn or input
        self.router_factory = router_factory or _default_router_factory
        self.command_specs = _build_command_specs(parser)

    def run(self) -> int:
        self._print_banner()
        while True:
            try:
                line = self.input_fn("opentower> ")
            except EOFError:
                self.emit("Interactive console closed.")
                return 0
            except KeyboardInterrupt:
                self.emit("")
                self.emit("Use /exit to quit.")
                continue
            if not self.handle_line(line):
                return 0

    def handle_line(self, line: str) -> bool:
        text = str(line or "").strip()
        if not text:
            return True
        if text.startswith("/"):
            return self._handle_slash(text[1:].strip())
        return self._handle_natural_language(text)

    def _print_banner(self) -> None:
        self.emit("OpenTower interactive console")
        self.emit("Use natural language to route work, or use /commands and direct /<command> calls.")
        self.emit("Session defaults apply when the target command does not override them explicitly.")
        self.emit("Type /defaults to inspect defaults, /show <command> for flags, and /exit to quit.")
        self._print_defaults()

    def _print_defaults(self) -> None:
        self.emit("Current defaults:")
        for key, value in self.defaults.display_rows():
            self.emit(f"- {key}: {value}")

    def _handle_slash(self, text: str) -> bool:
        if text in {"", "help", "commands"}:
            self._print_commands()
            return True
        tokens = _tokenize_console_input(text)
        if not tokens:
            self._print_commands()
            return True
        verb = tokens[0].lower()
        if verb in {"exit", "quit"}:
            self.emit("Interactive console closed.")
            return False
        if verb == "show":
            if len(tokens) != 2:
                self.emit("Usage: /show <command>")
                return True
            self._show_command(tokens[1])
            return True
        if verb == "run":
            if len(tokens) < 2:
                self.emit("Usage: /run <existing CLI args...>")
                return True
            return self._execute_command(tokens[1:])
        if verb == "defaults":
            self._print_defaults()
            return True
        if verb == "set":
            if len(tokens) < 3:
                self.emit("Usage: /set <company-root|company-id|provider|model|api-base-url|api-key> <value>")
                return True
            self._set_default(tokens[1], " ".join(tokens[2:]).strip())
            return True
        if verb in {"clear", "unset"}:
            if len(tokens) != 2:
                self.emit("Usage: /clear <company-root|company-id|provider|model|api-base-url|api-key|all>")
                return True
            self._clear_default(tokens[1])
            return True
        if verb in self.command_specs and verb != "console":
            return self._execute_command(tokens)
        self.emit(f"Unknown slash command: /{verb}")
        self.emit("Use /commands to list supported console actions and CLI commands.")
        return True

    def _handle_natural_language(self, text: str) -> bool:
        try:
            payload = self._route_text(text)
        except ProviderError as exc:
            self.emit(f"Natural-language routing unavailable: {exc}")
            self.emit("Use /set provider ... and /set api-key ..., or run an explicit /<command> directly.")
            return True
        except ValueError as exc:
            self.emit(f"Routing error: {exc}")
            return True
        action = str(payload.get("action", "")).strip().lower()
        if action == "run_command":
            command = _normalize_routed_command(payload.get("command"))
            return self._execute_command(command, announce_route=True)
        message = str(payload.get("message", "")).strip()
        if not message:
            message = "The router did not return a usable response."
        self.emit(message)
        return True

    def _print_commands(self) -> None:
        self.emit("Console slash commands:")
        self.emit("- /commands or /help")
        self.emit("- /show <command>")
        self.emit("- /run <existing CLI args...>")
        self.emit("- /<command> [flags...]")
        self.emit("- /defaults")
        self.emit("- /set <name> <value>")
        self.emit("- /clear <name|all>")
        self.emit("- /exit")
        self.emit("CLI commands:")
        for name, spec in self.command_specs.items():
            if name == "console":
                continue
            self.emit(f"- {name}: {spec.help_text or '-'}")

    def _show_command(self, name: str) -> None:
        command_name = str(name).strip().lstrip("/")
        spec = self.command_specs.get(command_name)
        if spec is None:
            self.emit(f"Unknown command: {command_name}")
            return
        self.emit(spec.parser.format_help().rstrip())

    def _route_text(self, text: str) -> dict[str, Any]:
        client, model = self.router_factory(self.defaults)
        response = client.create_message(
            system=self._routing_system_prompt(),
            user_text=self._routing_user_prompt(text),
            model=model,
            max_tokens=700,
            temperature=0,
        )
        payload = _extract_json_payload(response.text)
        action = str(payload.get("action", "")).strip().lower()
        if action not in {"run_command", "answer", "clarify"}:
            raise ValueError("Router returned an unsupported action.")
        return payload

    def _routing_system_prompt(self) -> str:
        catalog = [
            spec.catalog_line()
            for name, spec in self.command_specs.items()
            if name != "console"
        ]
        instructions = [
            "You are the OpenTower terminal router.",
            "Map the user request to exactly one existing CLI command, or answer/clarify when a command is not appropriate.",
            "Never invent commands, flags, file paths, departments, skills, or required arguments.",
            "When the request is under-specified for a valid command, return action=clarify.",
            "When the user is asking for command discovery or explanation, return action=answer.",
            "Return JSON only.",
            'Schema: {"action":"run_command"|"answer"|"clarify","message":"...", "command":["dispatch","--department","game",...]}',
            "The command array must not include python, -m, opentower, opentower_cli, or slash prefixes.",
            "Available commands:",
            *[f"- {line}" for line in catalog],
        ]
        return "\n".join(instructions)

    def _routing_user_prompt(self, text: str) -> str:
        default_lines = [f"{key}: {value}" for key, value in self.defaults.display_rows()]
        slash_lines = [
            "/commands",
            "/show <command>",
            "/run <existing CLI args...>",
            "/<command> [flags...]",
            "/defaults",
            "/set <name> <value>",
            "/clear <name|all>",
            "/exit",
        ]
        return "\n".join(
            [
                "User request:",
                text,
                "",
                "Session defaults:",
                *default_lines,
                "",
                "Interactive slash helpers already available to the user:",
                *[f"- {line}" for line in slash_lines],
            ]
        )

    def _set_default(self, key: str, value: str) -> None:
        normalized = _DEFAULT_KEY_ALIASES.get(str(key).strip().lower())
        if normalized is None:
            self.emit(f"Unknown default key: {key}")
            return
        if not value:
            self.emit(f"Default {normalized} requires a value.")
            return
        if normalized == "provider":
            try:
                value = normalize_provider_name(value)
            except ValueError as exc:
                self.emit(f"Input error: {exc}")
                return
        setattr(self.defaults, normalized, value)
        if normalized == "company_id":
            self.defaults.company_root = None
        if normalized == "company_root":
            self.defaults.company_id = None
        self.emit(f"Updated default {normalized}.")

    def _clear_default(self, key: str) -> None:
        clean = str(key).strip().lower()
        if clean == "all":
            self.defaults = ConsoleDefaults()
            self.emit("Cleared all defaults.")
            return
        normalized = _DEFAULT_KEY_ALIASES.get(clean)
        if normalized is None:
            self.emit(f"Unknown default key: {key}")
            return
        setattr(self.defaults, normalized, None)
        self.emit(f"Cleared default {normalized}.")

    def _execute_command(self, argv: Sequence[str], *, announce_route: bool = False) -> bool:
        try:
            command = self._prepare_command(argv)
        except ValueError as exc:
            self.emit(f"Input error: {exc}")
            return True
        if announce_route:
            self.emit(f"route: {_redacted_command(command)}")
        try:
            rc = self.command_runner(command)
        except SystemExit as exc:
            rc = int(exc.code) if isinstance(exc.code, int) else 1
        if rc != 0:
            self.emit(f"Command exited with code {rc}.")
        return True

    def _prepare_command(self, argv: Sequence[str]) -> list[str]:
        command = _normalize_routed_command(list(argv))
        if not command:
            raise ValueError("Command is empty.")
        if command[0] == "console":
            raise ValueError("Nested console sessions are not supported from inside the console.")
        spec = self.command_specs.get(command[0])
        if spec is None:
            raise ValueError(f"Unknown command: {command[0]}")
        return self._apply_defaults(command, spec)

    def _apply_defaults(self, argv: Sequence[str], spec: CommandSpec) -> list[str]:
        command = list(argv)
        locator_present = any(
            _option_present(
                command,
                spec.options_by_dest.get(dest, OptionSpec(dest, (), False, "", ())).option_strings,
            )
            for dest in _LOCATOR_DEFAULTS
        )
        if getattr(spec.parser, "_opentower_company_locator", False) and not locator_present:
            for dest in _LOCATOR_DEFAULTS:
                self._append_default(command, spec, dest)
        session_provider = None
        if self.defaults.provider:
            try:
                session_provider = normalize_provider_name(self.defaults.provider)
            except ValueError:
                session_provider = None
        explicit_provider = _option_value(
            command,
            spec.options_by_dest.get("provider", OptionSpec("provider", (), False, "", ())).option_strings,
        )
        explicit_provider_name = None
        if explicit_provider:
            try:
                explicit_provider_name = normalize_provider_name(explicit_provider)
            except ValueError:
                explicit_provider_name = None
        apply_provider_defaults = not explicit_provider
        if explicit_provider_name is not None and session_provider is not None:
            apply_provider_defaults = explicit_provider_name == session_provider
        if apply_provider_defaults:
            for dest in _PROVIDER_DEFAULTS:
                self._append_default(command, spec, dest)
        return command

    def _append_default(self, argv: list[str], spec: CommandSpec, dest: str) -> None:
        value = getattr(self.defaults, dest)
        if not value:
            return
        option = spec.options_by_dest.get(dest)
        if option is None or not option.option_strings:
            return
        if _option_present(argv, option.option_strings):
            return
        argv.extend([_preferred_option_name(option.option_strings), value])


def run_console(
    *,
    parser: argparse.ArgumentParser,
    command_runner: CommandRunner,
    defaults: ConsoleDefaults | None = None,
    emit: EmitFn | None = None,
    input_fn: InputFn | None = None,
    router_factory: RouterFactory | None = None,
) -> int:
    console = InteractiveConsole(
        parser=parser,
        command_runner=command_runner,
        defaults=defaults,
        emit=emit,
        input_fn=input_fn,
        router_factory=router_factory,
    )
    return console.run()


__all__ = [
    "ConsoleDefaults",
    "InteractiveConsole",
    "run_console",
]
