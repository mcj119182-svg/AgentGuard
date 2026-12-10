"""Canonical path validation shared by policy, templates, and workspace tools."""

from __future__ import annotations


def normalize_relative_path(value: str, *, allow_glob: bool = False) -> str | None:
    """Return a normalized relative POSIX path, or ``None`` if it is unsafe.

    Glob metacharacters are accepted only for authorization patterns. Concrete
    paths never accept glob syntax through this helper.
    """
    if not isinstance(value, str):
        return None
    normalized = value.replace("\\", "/").strip()
    if not normalized or normalized.startswith("/"):
        return None
    parts = normalized.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return None
    if len(parts[0]) >= 2 and parts[0][1] == ":":
        return None
    if not allow_glob and any(any(char in part for char in "*?[]") for part in parts):
        return None
    return "/".join(parts)
