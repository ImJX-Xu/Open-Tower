from __future__ import annotations

from typing import Any, Callable

from .anthropic_client import (
    API_URL as ANTHROPIC_API_URL,
    API_VERSION as ANTHROPIC_API_VERSION,
    DEFAULT_MODEL as ANTHROPIC_DEFAULT_MODEL,
    AnthropicMessageResponse,
    AnthropicMessagesClient,
    ProviderError,
)
from .auth_runtime import auth_file_path, auth_env_value
from .ollama_client import OllamaMessagesClient
from .openai_compatible_client import OpenAICompatibleMessagesClient
from .provider_runtime import normalize_provider_name, provider_status


ClientFactory = Callable[[], Any]

ANTHROPIC_ALIASES = {
    "haiku",
    "claude-haiku",
    "claude-haiku-3",
    "claude-haiku-3.5",
    "sonnet",
    "claude-sonnet",
    "claude-sonnet-4",
    "opus",
    "claude-opus",
}


def active_llm_provider(configured: str | None = None) -> str:
    return normalize_provider_name(configured)


def resolve_chat_model(
    *,
    provider: str | None = None,
    agent_meta: dict[str, Any] | None = None,
    explicit_model: str | None = None,
    allow_agent_model: bool = False,
) -> str:
    provider_name = active_llm_provider(provider)
    if explicit_model:
        return explicit_model
    agent_meta = agent_meta or {}
    alias = str(agent_meta.get("model", "")).strip()
    alias_lower = alias.lower()

    if provider_name == "ollama":
        configured = auth_env_value("OPENTOWER_OLLAMA_MODEL", "OLLAMA_MODEL")
        if configured:
            return configured
        if allow_agent_model and alias and alias_lower not in ANTHROPIC_ALIASES:
            return alias
        raise ValueError("Missing Ollama model in root auth.json.")

    if provider_name == "openai-compatible":
        configured = auth_env_value("OPENTOWER_OPENAI_MODEL", "OPENAI_MODEL")
        if configured:
            return configured
        if allow_agent_model and alias and alias_lower not in ANTHROPIC_ALIASES:
            return alias
        raise ValueError("Missing OpenAI-compatible model in root auth.json.")

    configured = auth_env_value("OPENTOWER_CLAUDE_MODEL", "ANTHROPIC_MODEL")
    if alias_lower in {"opus", "claude-opus"}:
        opus_model = auth_env_value("OPENTOWER_CLAUDE_OPUS_MODEL")
        if opus_model:
            return opus_model
        if allow_agent_model:
            return "claude-opus-4-1-20250805"
        raise ValueError("Missing Anthropic opus model in root auth.json.")
    if configured:
        return configured
    if allow_agent_model:
        if alias_lower in {"sonnet", "claude-sonnet", "claude-sonnet-4"}:
            return ANTHROPIC_DEFAULT_MODEL
        if alias:
            return alias
        return ANTHROPIC_DEFAULT_MODEL
    raise ValueError("Missing Anthropic model in root auth.json.")


def create_messages_client(
    *,
    provider: str | None = None,
    api_base_url: str | None = None,
    api_key: str | None = None,
    client_factories: dict[str, ClientFactory] | None = None,
) -> Any:
    provider_name = active_llm_provider(provider)
    factories = client_factories or {}
    if provider_name in factories:
        return factories[provider_name]()
    if provider_name == "ollama":
        return OllamaMessagesClient(api_url=api_base_url or None, api_key=api_key or None)
    if provider_name == "openai-compatible":
        return OpenAICompatibleMessagesClient(api_url=api_base_url or None, api_key=api_key or None)
    return AnthropicMessagesClient(
        api_key=api_key or None,
        api_url=api_base_url or ANTHROPIC_API_URL,
        api_version=ANTHROPIC_API_VERSION,
    )


def chat_completion(
    *,
    system: str,
    user_text: str,
    provider: str | None = None,
    model: str | None = None,
    max_tokens: int = 1400,
    temperature: float = 0.2,
    client: Any | None = None,
    api_base_url: str | None = None,
    api_key: str | None = None,
) -> AnthropicMessageResponse:
    provider_name = active_llm_provider(provider) if provider else str(getattr(client, "provider_name", "") or "").strip()
    if not provider_name and client is None:
        provider_name = active_llm_provider()
    if not provider_name:
        provider_name = "anthropic"
    resolved_model = model or resolve_chat_model(provider=provider_name)
    active_client = client or create_messages_client(
        provider=provider_name,
        api_base_url=api_base_url,
        api_key=api_key,
    )
    return active_client.create_message(
        system=system,
        user_text=user_text,
        model=resolved_model,
        max_tokens=max_tokens,
        temperature=temperature,
    )


def model_status_payload() -> dict[str, Any]:
    status = provider_status()
    return {
        "provider": status.provider,
        "configured_model": status.configured_model,
        "api_url": status.api_url,
        "api_version": status.api_version,
        "api_key_present": status.api_key_present,
        "execute_ready": status.execute_ready,
        "model_available": status.model_available,
        "available_models": status.available_models or [],
        "status_detail": status.status_detail,
        "auth_file": auth_file_path().as_posix(),
        "config_source": "root_auth_json",
    }


__all__ = [
    "ProviderError",
    "active_llm_provider",
    "chat_completion",
    "create_messages_client",
    "model_status_payload",
    "resolve_chat_model",
]
