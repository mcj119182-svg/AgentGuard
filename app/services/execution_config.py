"""Validated, minimal task execution configuration for the background worker.

The configuration only describes which existing MCP tool to call and with
which arguments. It never carries authorization data: the Gateway remains the
only component that evaluates the immutable task authorization snapshot.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SUPPORTED_TOOLS = ("call_echo", "read_file")
DEFAULT_READ_PATH = "projects/alpha/README.md"
MAX_ECHO_TEXT_LENGTH = 4000
MAX_READ_PATH_LENGTH = 2048


class TaskExecutionConfig(BaseModel):
    """The single tool invocation a worker performs for a task."""

    model_config = ConfigDict(extra="forbid")

    tool_name: Literal["call_echo", "read_file"]
    arguments: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_tool_arguments(self) -> TaskExecutionConfig:
        if self.tool_name == "call_echo":
            if set(self.arguments) != {"text"}:
                raise ValueError("call_echo requires exactly the 'text' argument")
            text = self.arguments["text"]
            if not isinstance(text, str) or len(text) > MAX_ECHO_TEXT_LENGTH:
                raise ValueError(
                    "call_echo 'text' must be a string of at most "
                    f"{MAX_ECHO_TEXT_LENGTH} characters"
                )
        elif self.tool_name == "read_file":
            if set(self.arguments) != {"path"}:
                raise ValueError("read_file requires exactly the 'path' argument")
            path = self.arguments["path"]
            if not isinstance(path, str) or not path.strip() or len(path) > MAX_READ_PATH_LENGTH:
                raise ValueError(
                    "read_file 'path' must be a non-empty string of at most "
                    f"{MAX_READ_PATH_LENGTH} characters"
                )
        return self


def default_execution_config(template_id: str, goal: str) -> TaskExecutionConfig | None:
    """Build the deterministic default invocation for the supported demo templates.

    Existing API clients that only send ``goal`` and ``template_id`` keep
    working. Templates without a supported tool return ``None`` and the worker
    records an explicit ``execution_config_missing`` failure instead of
    inventing an operation.
    """

    if template_id == "mcp_demo":
        return TaskExecutionConfig(
            tool_name="call_echo",
            arguments={"text": goal[:MAX_ECHO_TEXT_LENGTH] or "hello"},
        )
    if template_id == "project_report":
        return TaskExecutionConfig(
            tool_name="read_file",
            arguments={"path": DEFAULT_READ_PATH},
        )
    return None


def build_worker_call_id(task_id: str) -> str:
    """Return a stable task-scoped client call id used across lease attempts.

    Reusing the same id is deliberate: Gateway's existing client-call-id
    uniqueness check turns a retry after an unknown outcome into a denial
    instead of a second downstream invocation.
    """

    call_id = f"worker:{task_id}"
    if len(call_id) > 64:
        raise ValueError("task id is too long for the worker call id")
    return call_id
