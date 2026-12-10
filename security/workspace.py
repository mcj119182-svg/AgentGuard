"""Filesystem jail for read-only MCP workspace tools."""

from __future__ import annotations

from pathlib import Path

from security.permissions.paths import normalize_relative_path


def resolve_workspace_file(
    workspace_root: str | Path,
    relative_path: str,
    *,
    max_bytes: int = 1_000_000,
) -> tuple[str, Path]:
    """Resolve a readable file and guarantee it stays inside the workspace."""
    normalized = normalize_relative_path(relative_path)
    if normalized is None:
        raise PermissionError("invalid_workspace_path")
    root = Path(workspace_root).resolve()
    target = (root / Path(*normalized.split("/"))).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise PermissionError("workspace_path_out_of_bounds") from exc
    if not target.is_file():
        raise FileNotFoundError("workspace_file_not_found")
    if target.stat().st_size > max_bytes:
        raise ValueError("workspace_file_too_large")
    return normalized, target
