"""Deterministic, default-deny policy evaluation for task-scoped tool calls."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    reason: str


@dataclass(frozen=True)
class ToolCallRequest:
    tool_name: str
    action: str
    path: str | None = None
    recipient: str | None = None
    resource: str | None = None
    fields: tuple[str, ...] = ()


def _normalize_relative_path(value: str) -> str | None:
    """Normalize a relative POSIX path and reject traversal/absolute paths."""
    normalized = value.replace("\\", "/").strip()
    if not normalized or normalized.startswith("/"):
        return None
    parts = normalized.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return None
    if len(parts[0]) >= 2 and parts[0][1] == ":":
        return None
    return "/".join(parts)


def evaluate_tool_call(
    authorization: Any,
    request: ToolCallRequest,
) -> PolicyDecision:
    """Evaluate a call against the immutable TaskAuthorization snapshot.

    Missing, malformed, or ambiguous policy data always results in denial.
    The function has no I/O and never executes a tool.
    """
    if authorization is None:
        return PolicyDecision(False, "authorization_not_found")

    allowed_tools = getattr(authorization, "allowed_tools", None)
    if not isinstance(allowed_tools, list) or request.tool_name not in allowed_tools:
        return PolicyDecision(False, "tool_not_allowed")

    allowed_actions = getattr(authorization, "allowed_actions", None)
    if not isinstance(allowed_actions, list) or request.action not in allowed_actions:
        return PolicyDecision(False, "action_not_allowed")

    if request.path is not None:
        path = _normalize_relative_path(request.path)
        if path is None:
            return PolicyDecision(False, "invalid_path")
        patterns = getattr(authorization, "allowed_paths", None)
        if not isinstance(patterns, list) or not any(
            isinstance(pattern, str) and fnmatch.fnmatchcase(path, pattern)
            for pattern in patterns
        ):
            return PolicyDecision(False, "path_not_allowed")

    if request.recipient is not None:
        recipients = getattr(authorization, "allowed_recipients", None)
        if not isinstance(recipients, list) or request.recipient.casefold() not in {
            value.casefold() for value in recipients if isinstance(value, str)
        }:
            return PolicyDecision(False, "recipient_not_allowed")

    if request.fields:
        scopes = getattr(authorization, "data_scope", None)
        if not isinstance(scopes, dict) or request.resource not in scopes:
            return PolicyDecision(False, "resource_not_allowed")
        allowed_fields = scopes[request.resource]
        if not isinstance(allowed_fields, list) or not set(request.fields).issubset(
            set(allowed_fields)
        ):
            return PolicyDecision(False, "field_not_allowed")

    return PolicyDecision(True, "allowed")
