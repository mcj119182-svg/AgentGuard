"""Deterministic, default-deny policy evaluation for task-scoped tool calls."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass

from security.permissions.paths import normalize_relative_path
from security.policy.reasons import PolicyReason


@dataclass(frozen=True)
class SecurityContext:
    allowed_tools: list[str]
    allowed_actions: list[str]
    allowed_paths: list[str]
    allowed_recipients: list[str]
    data_scope: dict[str, list[str]]


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    reason_code: str

    @property
    def reason(self) -> str:
        """Backward-compatible display alias; integrations should use reason_code."""
        return self.reason_code


@dataclass(frozen=True)
class ToolCallRequest:
    tool_name: str
    action: str
    path: str | None = None
    recipient: str | None = None
    resource: str | None = None
    fields: tuple[str, ...] = ()
    call_id: str | None = None


def evaluate_tool_call(
    authorization: SecurityContext | None,
    request: ToolCallRequest,
) -> PolicyDecision:
    """Evaluate a call against an immutable task authorization snapshot."""
    def deny(reason: PolicyReason) -> PolicyDecision:
        return PolicyDecision(False, reason.value)
    if authorization is None:
        return deny(PolicyReason.AUTHORIZATION_NOT_FOUND)
    if not isinstance(request.tool_name, str) or not request.tool_name.strip():
        return deny(PolicyReason.INVALID_TOOL_NAME)
    if not isinstance(request.action, str) or not request.action.strip():
        return deny(PolicyReason.INVALID_ACTION)
    if not isinstance(authorization.allowed_tools, list):
        return deny(PolicyReason.TOOL_NOT_ALLOWED)
    if request.tool_name not in authorization.allowed_tools:
        return deny(PolicyReason.TOOL_NOT_ALLOWED)
    if not isinstance(authorization.allowed_actions, list):
        return deny(PolicyReason.ACTION_NOT_ALLOWED)
    if request.action not in authorization.allowed_actions:
        return deny(PolicyReason.ACTION_NOT_ALLOWED)

    if request.tool_name == "read_file" and not request.path:
        return deny(PolicyReason.PATH_REQUIRED)
    if request.tool_name == "query_database":
        if not request.resource:
            return deny(PolicyReason.RESOURCE_REQUIRED)
        if not request.fields:
            return deny(PolicyReason.FIELDS_REQUIRED)
    if request.tool_name == "send_email" and not request.recipient:
        return deny(PolicyReason.RECIPIENT_REQUIRED)

    if request.path is not None:
        path = normalize_relative_path(request.path)
        if path is None:
            return deny(PolicyReason.INVALID_PATH)
        if not isinstance(authorization.allowed_paths, list):
            return deny(PolicyReason.PATH_NOT_ALLOWED)
        patterns = [
            normalize_relative_path(pattern, allow_glob=True)
            for pattern in authorization.allowed_paths
            if isinstance(pattern, str)
        ]
        if not any(pattern and fnmatch.fnmatchcase(path, pattern) for pattern in patterns):
            return deny(PolicyReason.PATH_NOT_ALLOWED)

    if request.recipient is not None:
        if (
            not isinstance(request.recipient, str)
            or not request.recipient.strip()
            or not isinstance(authorization.allowed_recipients, list)
        ):
            return deny(PolicyReason.RECIPIENT_NOT_ALLOWED)
        allowed = {
            value.casefold()
            for value in authorization.allowed_recipients
            if isinstance(value, str)
        }
        if request.recipient.casefold() not in allowed:
            return deny(PolicyReason.RECIPIENT_NOT_ALLOWED)

    if request.resource is not None or request.fields:
        if not isinstance(request.resource, str) or not isinstance(authorization.data_scope, dict):
            return deny(PolicyReason.RESOURCE_NOT_ALLOWED)
        allowed_fields = authorization.data_scope.get(request.resource)
        if not isinstance(allowed_fields, list) or not all(
            isinstance(field, str) for field in allowed_fields
        ):
            return deny(PolicyReason.RESOURCE_NOT_ALLOWED)
        if not request.fields or not all(isinstance(field, str) for field in request.fields):
            return deny(PolicyReason.FIELDS_REQUIRED)
        if not set(request.fields).issubset(set(allowed_fields)):
            return deny(PolicyReason.FIELD_NOT_ALLOWED)

    return PolicyDecision(True, PolicyReason.ALLOWED.value)
