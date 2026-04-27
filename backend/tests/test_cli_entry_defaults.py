from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from opentower_cli import cli as cli_mod
from opentower_cli import interactive_console as console_mod
from opentower_cli import path_compat
from opentower_cli.provider_runtime import ProviderStatus


def local_test_root() -> Path:
    root = Path(__file__).resolve().parents[1] / ".tmp_pytest"
    root.mkdir(parents=True, exist_ok=True)
    return root


def write_startup_defaults(root: Path, *lines: str) -> Path:
    path = root / ".opentower" / "defaults.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "\n".join(lines)
    if payload:
        payload += "\n"
    path.write_text(payload, encoding="utf-8")
    return path


def test_main_without_subcommand_starts_console_and_seeds_startup_defaults(monkeypatch) -> None:
    with tempfile.TemporaryDirectory(dir=local_test_root()) as temp_dir:
        repo_root = Path(temp_dir)
        write_startup_defaults(
            repo_root,
            "provider=ollama",
            "company-root=production/companies/demo",
        )
        observed: dict[str, Any] = {}

        def fake_run_console(*, parser, command_runner, defaults, emit=None, input_fn=None, router_factory=None):
            observed["parser"] = parser
            observed["command_runner"] = command_runner
            observed["defaults"] = defaults
            return 0

        monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root)
        monkeypatch.setattr(console_mod, "run_console", fake_run_console)

        rc = cli_mod.main([])

        assert rc == 0
        defaults = observed["defaults"]
        assert defaults.provider == "ollama"
        assert defaults.company_id is None
        assert Path(defaults.company_root) == (repo_root / "production" / "companies" / "demo").resolve()

        nested_provider: dict[str, str | None] = {}

        def fake_provider_status() -> ProviderStatus:
            nested_provider["provider"] = os.environ.get("OPENTOWER_MODEL_PROVIDER")
            return ProviderStatus(
                provider="anthropic",
                api_url="https://example.invalid",
                api_version="test",
                api_key_present=False,
                configured_model="test-model",
                configured_opus_model="",
                execute_ready=False,
            )

        monkeypatch.delenv("OPENTOWER_MODEL_PROVIDER", raising=False)
        monkeypatch.setattr(cli_mod, "provider_status", fake_provider_status)

        assert observed["command_runner"](["provider-status"]) == 0
        assert nested_provider["provider"] in {None, ""}


def test_flag_only_console_startup_uses_console_defaults_and_explicit_flags_win(monkeypatch) -> None:
    with tempfile.TemporaryDirectory(dir=local_test_root()) as temp_dir:
        repo_root = Path(temp_dir)
        write_startup_defaults(
            repo_root,
            "provider=openai-compatible",
            "company-root=production/companies/default",
        )
        observed: dict[str, Any] = {}

        def fake_run_console(*, parser, command_runner, defaults, emit=None, input_fn=None, router_factory=None):
            observed["defaults"] = defaults
            return 0

        monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root)
        monkeypatch.setattr(console_mod, "run_console", fake_run_console)

        rc = cli_mod.main(["--provider", "ollama", "--company-id", "demo-company"])

        assert rc == 0
        defaults = observed["defaults"]
        assert defaults.provider == "ollama"
        assert defaults.company_id == "demo-company"
        assert defaults.company_root is None


def test_provider_status_uses_startup_defaults_provider(monkeypatch) -> None:
    with tempfile.TemporaryDirectory(dir=local_test_root()) as temp_dir:
        repo_root = Path(temp_dir)
        write_startup_defaults(repo_root, "provider=openai")
        observed: dict[str, str | None] = {}

        def fake_provider_status() -> ProviderStatus:
            observed["provider"] = os.environ.get("OPENTOWER_MODEL_PROVIDER")
            return ProviderStatus(
                provider="openai-compatible",
                api_url="https://example.invalid/v1",
                api_version="chat-completions",
                api_key_present=False,
                configured_model="gpt-4o-mini",
                configured_opus_model="",
                execute_ready=False,
            )

        monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root)
        monkeypatch.delenv("OPENTOWER_MODEL_PROVIDER", raising=False)
        monkeypatch.setattr(cli_mod, "provider_status", fake_provider_status)

        rc = cli_mod.main(["provider-status"])

        assert rc == 0
        assert observed["provider"] == "openai-compatible"


def test_hierarchy_uses_startup_defaults_company_root(monkeypatch) -> None:
    with tempfile.TemporaryDirectory(dir=local_test_root()) as temp_dir:
        repo_root = Path(temp_dir)
        write_startup_defaults(repo_root, "company-root=production/companies/demo")
        observed: dict[str, Any] = {}

        def fake_load_dispatch_runtime(*, root: Path, company_id: str | None, company_root: str | None):
            observed["root"] = root
            observed["company_id"] = company_id
            observed["company_root"] = company_root
            return {"company": {"name": "Demo"}}, {"skills": []}, Path(company_root or root)

        monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root)
        monkeypatch.setattr(cli_mod, "_load_dispatch_runtime", fake_load_dispatch_runtime)
        monkeypatch.setattr(cli_mod, "format_hierarchy", lambda company: "demo-hierarchy")

        rc = cli_mod.main(["hierarchy"])

        assert rc == 0
        assert observed["root"] == repo_root
        assert observed["company_id"] is None
        assert Path(observed["company_root"]) == (repo_root / "production" / "companies" / "demo").resolve()


def test_startup_defaults_preserve_drive_letter_company_root_on_posix(monkeypatch) -> None:
    with tempfile.TemporaryDirectory(dir=local_test_root()) as temp_dir:
        repo_root = Path(temp_dir)
        write_startup_defaults(repo_root, "company-root=D:/companies/demo")
        monkeypatch.setattr(path_compat, "_host_is_windows", lambda: False)

        defaults = cli_mod._load_startup_defaults(repo_root)

        assert defaults.company_root == "D:/companies/demo"


def test_provider_status_inline_override_beats_startup_default(monkeypatch) -> None:
    with tempfile.TemporaryDirectory(dir=local_test_root()) as temp_dir:
        repo_root = Path(temp_dir)
        write_startup_defaults(repo_root, "provider=openai")
        observed: dict[str, str | None] = {}

        def fake_provider_status() -> ProviderStatus:
            observed["provider"] = os.environ.get("OPENTOWER_MODEL_PROVIDER")
            return ProviderStatus(
                provider="ollama",
                api_url="http://localhost:11434",
                api_version="",
                api_key_present=False,
                configured_model="qwen3:8b",
                configured_opus_model="",
                execute_ready=True,
            )

        monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root)
        monkeypatch.setattr(cli_mod, "provider_status", fake_provider_status)

        rc = cli_mod.main(["provider-status", "--provider=ollama"])

        assert rc == 0
        assert observed["provider"] == "ollama"


def test_hierarchy_inline_company_root_beats_startup_default(monkeypatch, tmp_path) -> None:
    with tempfile.TemporaryDirectory(dir=local_test_root()) as temp_dir:
        repo_root = Path(temp_dir)
        write_startup_defaults(repo_root, "company-root=production/companies/default")
        observed: dict[str, Any] = {}
        explicit_root = (tmp_path / "explicit-company").resolve()

        def fake_load_dispatch_runtime(*, root: Path, company_id: str | None, company_root: str | None):
            observed["root"] = root
            observed["company_id"] = company_id
            observed["company_root"] = company_root
            return {"company": {"name": "Demo"}}, {"skills": []}, Path(company_root or root)

        monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root)
        monkeypatch.setattr(cli_mod, "_load_dispatch_runtime", fake_load_dispatch_runtime)
        monkeypatch.setattr(cli_mod, "format_hierarchy", lambda company: "demo-hierarchy")

        rc = cli_mod.main(["hierarchy", f"--company-root={explicit_root.as_posix()}"])

        assert rc == 0
        assert observed["company_id"] is None
        assert Path(observed["company_root"]) == explicit_root


def test_startup_company_id_is_not_injected_into_instantiate_company(monkeypatch) -> None:
    with tempfile.TemporaryDirectory(dir=local_test_root()) as temp_dir:
        repo_root = Path(temp_dir)
        write_startup_defaults(repo_root, "company-id=default-company")
        blueprint_path = repo_root / "blueprint.json"
        blueprint_path.write_text("{}", encoding="utf-8")
        observed: dict[str, Any] = {}

        def fake_instantiate_company_from_blueprint(*, root: Path, blueprint: dict[str, Any], output_root: Path | None, company_id: str | None):
            observed["root"] = root
            observed["blueprint"] = blueprint
            observed["output_root"] = output_root
            observed["company_id"] = company_id
            return repo_root / "production" / "companies" / "generated"

        monkeypatch.setattr(cli_mod, "_repo_root", lambda: repo_root)
        monkeypatch.setattr(cli_mod, "instantiate_company_from_blueprint", fake_instantiate_company_from_blueprint)

        rc = cli_mod.main(["instantiate-company", "--blueprint", "blueprint.json"])

        assert rc == 0
        assert observed["company_id"] is None
