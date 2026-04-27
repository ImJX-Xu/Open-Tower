from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


RUNTIME_OVERRIDE_ENV = "OPENTOWER_RUNTIME_OVERRIDE_ACTIVE"
RUNTIME_OVERRIDE_KEYS_ENV = "OPENTOWER_RUNTIME_OVERRIDE_KEYS"
AUTH_ERROR_KEY = "OPENTOWER_AUTH_ERROR"

PROVIDER_ALIASES = {
    "anthropic": "anthropic",
    "claude": "anthropic",
    "ollama": "ollama",
    "local": "ollama",
    "openai": "openai-compatible",
    "openai-compatible": "openai-compatible",
    "compatible": "openai-compatible",
    "openrouter": "openai-compatible",
    "siliconflow": "openai-compatible",
    "deepseek": "openai-compatible",
}

PROFILE_FIELD_KEYS = {
    "openai-compatible": {
        "api_key": ("OPENTOWER_OPENAI_API_KEY", "OPENAI_API_KEY"),
        "base_url": ("OPENTOWER_OPENAI_BASE_URL", "OPENAI_BASE_URL"),
        "model": ("OPENTOWER_OPENAI_MODEL", "OPENAI_MODEL"),
        "request_timeout_seconds": (
            "OPENTOWER_OPENAI_REQUEST_TIMEOUT_SECONDS",
            "OPENAI_REQUEST_TIMEOUT_SECONDS",
        ),
    },
    "ollama": {
        "api_key": ("OPENTOWER_OLLAMA_API_KEY", "OLLAMA_API_KEY"),
        "base_url": ("OPENTOWER_OLLAMA_BASE_URL", "OLLAMA_BASE_URL"),
        "model": ("OPENTOWER_OLLAMA_MODEL", "OLLAMA_MODEL"),
        "request_timeout_seconds": (
            "OPENTOWER_OLLAMA_REQUEST_TIMEOUT_SECONDS",
            "OLLAMA_REQUEST_TIMEOUT_SECONDS",
        ),
        "think": ("OPENTOWER_OLLAMA_THINK", "OLLAMA_THINK"),
    },
    "anthropic": {
        "api_key": ("OPENTOWER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"),
        "base_url": ("OPENTOWER_ANTHROPIC_API_URL", "ANTHROPIC_API_URL"),
        "api_url": ("OPENTOWER_ANTHROPIC_API_URL", "ANTHROPIC_API_URL"),
        "api_version": ("OPENTOWER_ANTHROPIC_API_VERSION", "ANTHROPIC_API_VERSION"),
        "model": ("OPENTOWER_CLAUDE_MODEL", "ANTHROPIC_MODEL"),
        "opus_model": ("OPENTOWER_CLAUDE_OPUS_MODEL",),
    },
}


def _default_project_root() -> Path:
    backend_root = Path(__file__).resolve().parents[2]
    monorepo_root = backend_root.parent
    if backend_root.name == "backend":
        return monorepo_root
    return backend_root


def repo_root() -> Path:
    override = str(os.environ.get("OPENTOWER_REPO_ROOT", "") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return _default_project_root()


def auth_file_path(root: Path | None = None) -> Path:
    return (root or repo_root()) / "auth.json"


def _auth_file_enabled(root: Path | None = None) -> bool:
    if root is None and os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("OPENTOWER_REPO_ROOT"):
        return False
    return auth_file_path(root).exists()


def _load_raw_auth_payload(root: Path | None = None) -> dict[str, Any]:
    if not _auth_file_enabled(root):
        return {}
    path = auth_file_path(root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return payload


def _scalar_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return str(value).strip()
    return ""


def _normalize_provider_type(value: Any) -> str:
    text = _scalar_value(value).lower()
    return PROVIDER_ALIASES.get(text, "")


def _set_if_present(target: dict[str, str], keys: tuple[str, ...], value: Any) -> None:
    text = _scalar_value(value)
    if not text:
        return
    for key in keys:
        target[key] = text


def _legacy_scalar_payload(payload: dict[str, Any]) -> dict[str, str]:
    normalized: dict[str, str] = {}
    for raw_key, raw_value in payload.items():
        key = str(raw_key).strip()
        if not key or raw_value is None:
            continue
        value = _scalar_value(raw_value)
        if value:
            normalized[key] = value
    return normalized


def _profile_payload(payload: dict[str, Any]) -> dict[str, str] | None:
    providers = payload.get("providers")
    if not isinstance(providers, dict):
        return None
    active = _scalar_value(payload.get("active_provider") or payload.get("active_profile"))
    if not active:
        return {AUTH_ERROR_KEY: "auth.json uses providers but does not set active_provider."}
    profile = providers.get(active)
    if not isinstance(profile, dict):
        return {AUTH_ERROR_KEY: f"auth.json active_provider '{active}' is not defined in providers."}
    provider_type = _normalize_provider_type(
        profile.get("type")
        or profile.get("provider")
        or profile.get("provider_type")
        or active
    )
    if not provider_type:
        return {AUTH_ERROR_KEY: f"auth.json provider '{active}' has unsupported type."}
    normalized = {"OPENTOWER_MODEL_PROVIDER": provider_type}
    for profile_field, env_keys in PROFILE_FIELD_KEYS[provider_type].items():
        candidates = [profile.get(profile_field), profile.get(profile_field.replace("_", "-"))]
        candidates.extend(profile.get(env_key) for env_key in env_keys)
        for candidate in candidates:
            if _scalar_value(candidate):
                _set_if_present(normalized, env_keys, candidate)
                break
    return normalized


def load_auth_payload(root: Path | None = None) -> dict[str, str]:
    payload = _load_raw_auth_payload(root)
    if not payload:
        return {}
    profile_payload = _profile_payload(payload)
    if profile_payload is not None:
        return profile_payload
    return _legacy_scalar_payload(payload)


def auth_env_value(*names: str) -> str:
    payload = load_auth_payload()
    if _runtime_override_active():
        override_keys = _runtime_override_keys()
        for name in names:
            if name not in override_keys:
                continue
            value = str(os.environ.get(name, "") or "").strip()
            if value:
                return value
    for name in names:
        value = str(payload.get(name, "") or "").strip()
        if value:
            return value
    if not _auth_file_enabled():
        for name in names:
            value = str(os.environ.get(name, "") or "").strip()
            if value:
                return value
    return ""


def auth_has_any(*names: str) -> bool:
    return any(bool(auth_env_value(name)) for name in names)


def auth_config_error() -> str:
    return auth_env_value(AUTH_ERROR_KEY)


def _runtime_override_active() -> bool:
    value = str(os.environ.get(RUNTIME_OVERRIDE_ENV, "") or "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _runtime_override_keys() -> set[str]:
    raw = str(os.environ.get(RUNTIME_OVERRIDE_KEYS_ENV, "") or "").strip()
    return {item.strip() for item in raw.split(",") if item.strip()}


__all__ = [
    "RUNTIME_OVERRIDE_ENV",
    "RUNTIME_OVERRIDE_KEYS_ENV",
    "auth_config_error",
    "auth_env_value",
    "auth_file_path",
    "auth_has_any",
    "load_auth_payload",
    "repo_root",
]
