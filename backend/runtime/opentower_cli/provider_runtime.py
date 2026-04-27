from __future__ import annotations

from dataclasses import dataclass

from .auth_runtime import auth_config_error, auth_env_value
from .anthropic_client import API_URL as ANTHROPIC_API_URL
from .anthropic_client import API_VERSION as ANTHROPIC_API_VERSION
from .anthropic_client import normalize_api_url as normalize_anthropic_api_url
from .ollama_client import inspect_local_model, normalize_base_url as normalize_ollama_base_url
from .openai_compatible_client import normalize_base_url as normalize_openai_compatible_base_url
from .openai_compatible_client import provider_status as openai_compatible_raw_status


DEFAULT_PROVIDER = ""


@dataclass(frozen=True)
class ProviderStatus:
    provider: str
    api_url: str
    api_version: str
    api_key_present: bool
    configured_model: str
    configured_opus_model: str
    execute_ready: bool
    model_available: bool | None = None
    available_models: list[str] | None = None
    status_detail: str | None = None


def normalize_provider_name(configured: str | None = None) -> str:
    config_error = auth_config_error()
    if config_error and configured is None:
        raise ValueError(config_error)
    raw = configured if configured is not None else auth_env_value("OPENTOWER_MODEL_PROVIDER")
    configured_text = str(raw).strip().lower()
    if not configured_text:
        raise ValueError("No model provider selected. Set active_provider in root auth.json.")
    aliases = {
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
    provider = aliases.get(configured_text)
    if provider is None:
        raise ValueError(f"Unsupported OPENTOWER_MODEL_PROVIDER: {configured_text}")
    return provider


def active_provider_name() -> str:
    return normalize_provider_name()


def anthropic_provider_status() -> ProviderStatus:
    api_key = auth_env_value("OPENTOWER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY")
    api_url = auth_env_value("OPENTOWER_ANTHROPIC_API_URL", "ANTHROPIC_API_URL")
    configured_model = auth_env_value("OPENTOWER_CLAUDE_MODEL", "ANTHROPIC_MODEL")
    configured_opus_model = auth_env_value("OPENTOWER_CLAUDE_OPUS_MODEL")
    ready = bool(api_key and configured_model)
    missing = []
    if not api_key:
        missing.append("api_key")
    if not configured_model:
        missing.append("model")
    return ProviderStatus(
        provider="anthropic",
        api_url=normalize_anthropic_api_url(api_url or ANTHROPIC_API_URL),
        api_version=ANTHROPIC_API_VERSION,
        api_key_present=bool(api_key),
        configured_model=configured_model,
        configured_opus_model=configured_opus_model or "claude-opus-4-1-20250805",
        execute_ready=ready,
        model_available=None,
        status_detail=None if ready else f"Missing Anthropic config field(s): {', '.join(missing)}.",
    )


def ollama_provider_status() -> ProviderStatus:
    api_key = auth_env_value("OPENTOWER_OLLAMA_API_KEY", "OLLAMA_API_KEY")
    model_status = inspect_local_model(api_key=api_key or None)
    return ProviderStatus(
        provider="ollama",
        api_url=model_status.api_url,
        api_version="local",
        api_key_present=bool(api_key),
        configured_model=model_status.configured_model,
        configured_opus_model="",
        execute_ready=model_status.reachable and model_status.model_available,
        model_available=model_status.model_available,
        available_models=model_status.available_models,
        status_detail=model_status.error_message,
    )


def openai_compatible_provider_status() -> ProviderStatus:
    status = openai_compatible_raw_status()
    return ProviderStatus(
        provider="openai-compatible",
        api_url=status.api_url or normalize_openai_compatible_base_url(),
        api_version="chat-completions",
        api_key_present=status.api_key_present,
        configured_model=status.configured_model,
        configured_opus_model="",
        execute_ready=status.execute_ready,
        model_available=None,
        available_models=None,
        status_detail=status.status_detail,
    )


def provider_status() -> ProviderStatus:
    provider = active_provider_name()
    if provider == "anthropic":
        return anthropic_provider_status()
    if provider == "openai-compatible":
        return openai_compatible_provider_status()
    return ollama_provider_status()


__all__ = [
    "DEFAULT_PROVIDER",
    "ProviderStatus",
    "active_provider_name",
    "anthropic_provider_status",
    "normalize_ollama_base_url",
    "normalize_openai_compatible_base_url",
    "normalize_provider_name",
    "ollama_provider_status",
    "openai_compatible_provider_status",
    "provider_status",
]
