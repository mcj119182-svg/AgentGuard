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


_REQUIRED_CONTEXT: dict[str, tuple[str, ...]] = {
    "read_file": ("path",),
    "query_database": ("resource", "fields"),
    "send_email": ("recipient",),
}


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
    """Evaluate a call against an immutable task authorization snapshot.

    This function performs no I/O and never executes a tool. Any missing or
    malformed authorization data is denied rather than interpreted loosely.
    """
    if authorization is None:
        return PolicyDecision(False, "authorization_not_found")
    if not isinstance(request.tool_name, str) or not request.tool_name.strip():
        return PolicyDecision(False, "invalid_tool_name")
    if not isinstance(request.action, str) or not request.action.strip():
        return PolicyDecision(False, "invalid_action")

    allowed_tools = getattr(authorization, "allowed_tools", None)
    if not isinstance(allowed_tools, list) or request.tool_name not in allowed_tools:
        return PolicyDecision(False, "tool_not_allowed")

    allowed_actions = getattr(authorization, "allowed_actions", None)
    if not isinstance(allowed_actions, list) or request.action not in allowed_actions:
        return PolicyDecision(False, "action_not_allowed")

    for context_name in _REQUIRED_CONTEXT.get(request.tool_name, ()):
        value = getattr(request, context_name)
        if value is None or value == "" or (context_name == "fields" and not value):
            return PolicyDecision(False, f"{context_name}_required")

    if request.path is not None:
        if not isinstance(request.path, str):
            return PolicyDecision(False, "invalid_path")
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
        if not isinstance(request.recipient, str) or not request.recipient.strip():
            return PolicyDecision(False, "recipient_not_allowed")
        recipients = getattr(authorization, "allowed_recipients", None)
        if not isinstance(recipients, list):
            return PolicyDecision(False, "recipient_not_allowed")
        allowed_recipients = {
            value.casefold() for value in recipients if isinstance(value, str)
        }
        if request.recipient.casefold() not in allowed_recipients:
            return PolicyDecision(False, "recipient_not_allowed")

    if request.resource is not None or request.fields:
        scopes = getattr(authorization, "data_scope", None)
        if not isinstance(scopes, dict) or not isinstance(request.resource, str):
            return PolicyDecision(False, "resource_not_allowed")
        allowed_fields = scopes.get(request.resource)
        if not isinstance(allowed_fields, list) or not all(
            isinstance(field, str) for field in allowed_fields
        ):
            return PolicyDecision(False, "resource_not_allowed")
        if not request.fields or not all(isinstance(field, str) for field in request.fields):
            return PolicyDecision(False, "fields_required")
        if not set(request.fields).issubset(set(allowed_fields)):
            return PolicyDecision(False, "field_not_allowed")

    return PolicyDecision(True, "allowed")
