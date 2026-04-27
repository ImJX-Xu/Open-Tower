from __future__ import annotations

import argparse
import json

import pytest

from opentower_cli import auth_runtime


def test_default_auth_file_resolves_to_monorepo_root(monkeypatch, tmp_path) -> None:
    fake_project = tmp_path / "opentower"
    fake_auth_runtime = fake_project / "backend" / "runtime" / "opentower_cli" / "auth_runtime.py"
    monkeypatch.delenv("OPENTOWER_REPO_ROOT", raising=False)
    monkeypatch.setattr(auth_runtime, "__file__", str(fake_auth_runtime))

    assert auth_runtime.repo_root() == fake_project
    assert auth_runtime.auth_file_path() == fake_project / "auth.json"


def test_auth_file_respects_explicit_repo_root_override(monkeypatch, tmp_path) -> None:
    override = tmp_path / "custom-root"
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(override))

    assert auth_runtime.repo_root() == override.resolve()
    assert auth_runtime.auth_file_path() == override.resolve() / "auth.json"


def test_default_auth_payload_is_ignored_during_pytest_without_repo_override(monkeypatch, tmp_path) -> None:
    fake_project = tmp_path / "opentower"
    fake_project.mkdir()
    (fake_project / "auth.json").write_text('{"OPENAI_API_KEY":"secret"}', encoding="utf-8")
    fake_auth_runtime = fake_project / "backend" / "runtime" / "opentower_cli" / "auth_runtime.py"
    monkeypatch.delenv("OPENTOWER_REPO_ROOT", raising=False)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/test_auth_runtime.py::test")
    monkeypatch.setattr(auth_runtime, "__file__", str(fake_auth_runtime))

    assert auth_runtime.load_auth_payload() == {}


def test_auth_json_beats_ambient_env_without_runtime_override(monkeypatch, tmp_path) -> None:
    (tmp_path / "auth.json").write_text('{"OPENTOWER_OPENAI_MODEL":"deepseek-chat"}', encoding="utf-8")
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("OPENTOWER_OPENAI_MODEL", "gpt-4o-mini")
    monkeypatch.delenv(auth_runtime.RUNTIME_OVERRIDE_ENV, raising=False)

    assert auth_runtime.auth_env_value("OPENTOWER_OPENAI_MODEL", "OPENAI_MODEL") == "deepseek-chat"


def test_profile_auth_json_maps_active_provider(monkeypatch, tmp_path) -> None:
    (tmp_path / "auth.json").write_text(
        json.dumps(
            {
                "active_provider": "ollama-local",
                "providers": {
                    "deepseek": {
                        "type": "openai-compatible",
                        "base_url": "https://api.deepseek.com/v1",
                        "api_key": "sk-test",
                        "model": "deepseek-chat",
                    },
                    "ollama-local": {
                        "type": "ollama",
                        "base_url": "http://localhost:11434",
                        "model": "qwen3:8b",
                        "think": False,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))

    assert auth_runtime.auth_env_value("OPENTOWER_MODEL_PROVIDER") == "ollama"
    assert auth_runtime.auth_env_value("OPENTOWER_OLLAMA_BASE_URL", "OLLAMA_BASE_URL") == "http://localhost:11434"
    assert auth_runtime.auth_env_value("OPENTOWER_OLLAMA_MODEL", "OLLAMA_MODEL") == "qwen3:8b"
    assert auth_runtime.auth_env_value("OPENTOWER_OPENAI_MODEL", "OPENAI_MODEL") == ""


def test_provider_runtime_accepts_deepseek_alias(monkeypatch) -> None:
    from opentower_cli.provider_runtime import normalize_provider_name

    monkeypatch.setenv("OPENTOWER_MODEL_PROVIDER", "deepseek")

    assert normalize_provider_name() == "openai-compatible"


def test_auth_json_missing_field_does_not_fall_back_to_ambient_env(monkeypatch, tmp_path) -> None:
    (tmp_path / "auth.json").write_text(
        json.dumps(
            {
                "active_provider": "deepseek",
                "providers": {
                    "deepseek": {
                        "type": "openai-compatible",
                        "base_url": "https://api.deepseek.com/v1",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("OPENTOWER_OPENAI_MODEL", "gpt-4o-mini")

    assert auth_runtime.auth_env_value("OPENTOWER_OPENAI_MODEL", "OPENAI_MODEL") == ""


def test_runtime_override_marker_beats_auth_json(monkeypatch, tmp_path) -> None:
    (tmp_path / "auth.json").write_text('{"OPENTOWER_OPENAI_MODEL":"deepseek-chat"}', encoding="utf-8")
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("OPENTOWER_OPENAI_MODEL", "deepseek-v4-flash")
    monkeypatch.setenv(auth_runtime.RUNTIME_OVERRIDE_ENV, "1")
    monkeypatch.setenv(auth_runtime.RUNTIME_OVERRIDE_KEYS_ENV, "OPENTOWER_OPENAI_MODEL")

    assert auth_runtime.auth_env_value("OPENTOWER_OPENAI_MODEL", "OPENAI_MODEL") == "deepseek-v4-flash"


def test_runtime_override_marker_does_not_promote_unlisted_env(monkeypatch, tmp_path) -> None:
    (tmp_path / "auth.json").write_text('{"OPENTOWER_OPENAI_MODEL":"deepseek-chat"}', encoding="utf-8")
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("OPENTOWER_OPENAI_MODEL", "gpt-4o-mini")
    monkeypatch.setenv(auth_runtime.RUNTIME_OVERRIDE_ENV, "1")
    monkeypatch.setenv(auth_runtime.RUNTIME_OVERRIDE_KEYS_ENV, "OPENTOWER_MODEL_PROVIDER")

    assert auth_runtime.auth_env_value("OPENTOWER_OPENAI_MODEL", "OPENAI_MODEL") == "deepseek-chat"


def test_cli_provider_override_does_not_promote_stale_model_env(monkeypatch, tmp_path) -> None:
    from opentower_cli import cli as cli_mod

    (tmp_path / "auth.json").write_text(
        json.dumps(
            {
                "OPENTOWER_MODEL_PROVIDER": "anthropic",
                "OPENTOWER_OPENAI_MODEL": "deepseek-chat",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENTOWER_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("OPENTOWER_OPENAI_MODEL", "gpt-4o-mini")

    overrides = cli_mod._provider_override_env(
        argparse.Namespace(provider="openai-compatible", model="", api_base_url="", api_key="")
    )
    with cli_mod._temporary_env(overrides):
        assert auth_runtime.auth_env_value("OPENTOWER_MODEL_PROVIDER") == "openai-compatible"
        assert auth_runtime.auth_env_value("OPENTOWER_OPENAI_MODEL", "OPENAI_MODEL") == "deepseek-chat"


def test_http_provider_override_fields_are_rejected() -> None:
    from opentower_cli import api_server as api_server_mod

    with pytest.raises(ValueError, match="auth.json"):
        api_server_mod._reject_provider_override_fields({"provider": "openai-compatible"})

    with pytest.raises(ValueError, match="auth.json"):
        api_server_mod._reject_provider_override_fields({"api_key": "sk-test"})
