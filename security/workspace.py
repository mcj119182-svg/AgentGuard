"""Filesystem jail for read-only MCP workspace tools."""

from __future__ import annotations

from pathlib import Path


def resolve_workspace_file(
    workspace_root: str | Path,
    relative_path: str,
    *,
    max_bytes: int = 1_000_000,
) -> tuple[str, Path]:
    """Resolve a readable file and guarantee it stays inside the workspace.

    Both lexical traversal (``..``/absolute/drive paths) and symlink escapes
    are rejected. The returned path is resolved and can be opened read-only.
    """
    if not isinstance(relative_path, str):
        raise PermissionError("invalid_workspace_path")
    normalized = relative_path.replace("\\", "/").strip()
    parts = normalized.split("/")
    if (
        not normalized
        or normalized.startswith("/")
        or any(part in {"", ".", ".."} for part in parts)
        or (len(parts[0]) >= 2 and parts[0][1] == ":")
    ):
        raise PermissionError("invalid_workspace_path")

    root = Path(workspace_root).resolve()
    target = (root / Path(*parts)).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise PermissionError("workspace_path_out_of_bounds") from exc

    if not target.is_file():
        raise FileNotFoundError("workspace_file_not_found")
    if target.stat().st_size > max_bytes:
        raise ValueError("workspace_file_too_large")
    return normalized, target
