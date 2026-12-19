"""Task API contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.services.execution_config import TaskExecutionConfig


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(min_length=1, max_length=4000)
    template_id: str = Field(min_length=1, max_length=64)
    execution_config: TaskExecutionConfig | None = None


class TaskOut(BaseModel):
    id: str
    status: str
    template_id: str
    max_tool_calls: int
    created_at: datetime


class AuthorizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: str
    user_id: int
    template_id: str
    template_version: str
    allowed_tools: list[str]
    allowed_paths: list[str]
    allowed_actions: list[str]
    allowed_recipients: list[str]
    data_scope: dict[str, Any]
    max_tool_calls: int


class TaskDetail(BaseModel):
    id: str
    user_id: int
    goal: str
    status: str
    template_id: str
    max_tool_calls: int
    tool_call_count: int
    attempt_count: int = 0
    execution_config: TaskExecutionConfig | None = None
    result_summary: str | None
    result_payload: dict[str, Any] | None = None
    error_code: str | None
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    authorization: AuthorizationOut


class TaskTokenOut(BaseModel):
    access_token: str
    token_type: str = "Bearer"  # noqa: S105 - OAuth token type label, not a credential
    expires_in: int


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: str
    task_id: str
    event_type: str
    actor_type: str
    actor_id: str | None
    tool_call_id: str | None
    client_call_id: str | None
    payload: dict[str, Any]
    created_at: datetime
