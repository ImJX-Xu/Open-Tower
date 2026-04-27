from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath


def _host_is_windows() -> bool:
    return os.name == "nt"


def looks_like_windows_absolute_path(value: str | Path) -> bool:
    text = str(value).strip()
    return len(text) >= 3 and text[0].isalpha() and text[1] == ":" and text[2] in {"/", "\\"}


def path_from_user_input(value: str | Path, *, root: Path | None = None) -> Path:
    text = str(value).strip()
    if looks_like_windows_absolute_path(text):
        normalized = text.replace("\\", "/")
        if _host_is_windows():
            return Path(normalized)
        return Path(f"/mnt/{normalized[0].lower()}{normalized[2:]}")
    candidate = Path(text)
    if candidate.is_absolute():
        return candidate
    if root is None:
        return candidate
    return root / candidate


def ensure_safe_path_component(value: str | Path, *, label: str) -> str:
    text = str(value).strip()
    if not text:
        raise ValueError(f"{label} is required")
    posix = PurePosixPath(text)
    windows = PureWindowsPath(text)
    invalid_segments = {"", ".", ".."}
    if posix.is_absolute() or windows.is_absolute() or len(posix.parts) != 1 or len(windows.parts) != 1:
        raise ValueError(f"{label} must be a single relative path component without path separators or drive prefixes")
    if posix.parts[0] in invalid_segments or windows.parts[0] in invalid_segments or windows.drive:
        raise ValueError(f"{label} must be a single relative path component without path separators or drive prefixes")
    return text


__all__ = [
    "ensure_safe_path_component",
    "looks_like_windows_absolute_path",
    "path_from_user_input",
]
