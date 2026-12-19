"""Unit tests for the downstream read-only workspace filesystem jail."""

from __future__ import annotations

import pytest
from security.workspace import resolve_workspace_file


def test_resolves_file_inside_workspace(tmp_path) -> None:
    workspace = tmp_path / "workspace"
    target = workspace / "projects" / "alpha" / "README.md"
    target.parent.mkdir(parents=True)
    target.write_text("safe demo content", encoding="utf-8")

    normalized, resolved = resolve_workspace_file(workspace, r"projects\alpha\README.md")

    assert normalized == "projects/alpha/README.md"
    assert resolved == target.resolve()


@pytest.mark.parametrize(
    "path",
    ["../secret.txt", "projects/alpha/../../secret.txt", "/etc/passwd", "C:\\Windows\\win.ini"],
)
def test_rejects_traversal_and_absolute_paths(tmp_path, path: str) -> None:
    with pytest.raises(PermissionError):
        resolve_workspace_file(tmp_path, path)


def test_rejects_symlink_escape(tmp_path) -> None:
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside.txt"
    workspace.mkdir()
    outside.write_text("secret", encoding="utf-8")
    try:
        (workspace / "link.txt").symlink_to(outside)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("current Windows account lacks symlink privilege")
        raise

    with pytest.raises(PermissionError, match="workspace_path_out_of_bounds"):
        resolve_workspace_file(workspace, "link.txt")


def test_rejects_missing_and_oversized_files(tmp_path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "large.txt").write_text("12345", encoding="utf-8")

    with pytest.raises(FileNotFoundError):
        resolve_workspace_file(workspace, "missing.txt")
    with pytest.raises(ValueError, match="workspace_file_too_large"):
        resolve_workspace_file(workspace, "large.txt", max_bytes=4)
