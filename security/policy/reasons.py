"""Stable machine-readable policy and gateway error codes."""

from __future__ import annotations

from enum import StrEnum


class PolicyReason(StrEnum):
    ALLOWED = "allowed"
    TASK_NOT_FOUND = "task_not_found"
    AUTHORIZATION_NOT_FOUND = "authorization_not_found"
    AUTHORIZATION_MISMATCH = "authorization_mismatch"
    TASK_NOT_ACTIVE = "task_not_active"
    INVALID_TOOL_NAME = "invalid_tool_name"
    INVALID_ACTION = "invalid_action"
    TOOL_NOT_ALLOWED = "tool_not_allowed"
    ACTION_NOT_ALLOWED = "action_not_allowed"
    PATH_REQUIRED = "path_required"
    INVALID_PATH = "invalid_path"
    PATH_NOT_ALLOWED = "path_not_allowed"
    RECIPIENT_REQUIRED = "recipient_required"
    RECIPIENT_NOT_ALLOWED = "recipient_not_allowed"
    RESOURCE_REQUIRED = "resource_required"
    RESOURCE_NOT_ALLOWED = "resource_not_allowed"
    FIELDS_REQUIRED = "fields_required"
    FIELD_NOT_ALLOWED = "field_not_allowed"
    TOOL_CALL_LIMIT_EXCEEDED = "tool_call_limit_exceeded"
    TOOL_NOT_REGISTERED_FOR_POLICY = "tool_not_registered_for_policy"
    INVALID_TOOL_ARGUMENTS = "invalid_tool_arguments"
    DUPLICATE_CALL_ID = "duplicate_call_id"
    DOWNSTREAM_FAILED = "downstream_failed"
    INTERNAL_ERROR = "internal_error"


class PolicyDeniedError(PermissionError):
    """Permission failure carrying a stable reason code."""

    def __init__(self, reason_code: str) -> None:
        self.reason_code = reason_code
        super().__init__(f"AGENTGUARD_POLICY_DENIED:{reason_code}")
