from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def repo_root() -> Path:
    override = str(os.environ.get("OPENTOWER_REPO_ROOT", "") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def auth_file_path(root: Path | None = None) -> Path:
    return (root or repo_root()) / "auth.json"


def load_auth_payload(root: Path | None = None) -> dict[str, str]:
    path = auth_file_path(root)
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    normalized: dict[str, str] = {}
    for raw_key, raw_value in payload.items():
        key = str(raw_key).strip()
        if not key or raw_value is None:
            continue
        if isinstance(raw_value, (str, int, float, bool)):
            value = str(raw_value).strip()
            if value:
                normalized[key] = value
    return normalized


def auth_env_value(*names: str) -> str:
    for name in names:
        value = str(os.environ.get(name, "") or "").strip()
        if value:
            return value
    payload = load_auth_payload()
    for name in names:
        value = str(payload.get(name, "") or "").strip()
        if value:
            return value
    return ""


def auth_has_any(*names: str) -> bool:
    return any(bool(auth_env_value(name)) for name in names)


__all__ = [
    "auth_env_value",
    "auth_file_path",
    "auth_has_any",
    "load_auth_payload",
    "repo_root",
]
