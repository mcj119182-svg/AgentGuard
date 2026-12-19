"""Pure unit tests for worker configuration and error classification."""

from __future__ import annotations

import httpx2
import pytest
from app.core.config import Settings
from app.services.execution_config import (
    TaskExecutionConfig,
    build_worker_call_id,
    default_execution_config,
)
from app.worker import Worker
from app.worker.runner import (
    classify_gateway_exception,
    classify_tool_result,
    summarize_tool_result,
)


@pytest.mark.worker
@pytest.mark.unit
def test_execution_config_validates_supported_tools_only() -> None:
    echo = TaskExecutionConfig(tool_name="call_echo", arguments={"text": "hello"})
    read = TaskExecutionConfig(
        tool_name="read_file", arguments={"path": "projects/alpha/README.md"}
    )
    assert echo.arguments == {"text": "hello"}
    assert read.arguments["path"] == "projects/alpha/README.md"
    with pytest.raises(ValueError):
        TaskExecutionConfig(tool_name="call_echo", arguments={"text": "hello", "call_id": "mine"})
    with pytest.raises(ValueError):
        TaskExecutionConfig(tool_name="read_file", arguments={"path": "   "})
    with pytest.raises(ValueError):
        TaskExecutionConfig.model_validate({"tool_name": "shell", "arguments": {}})


@pytest.mark.worker
@pytest.mark.unit
def test_default_execution_config_keeps_old_create_task_clients_working() -> None:
    echo = default_execution_config("mcp_demo", "回显这段任务目标")
    assert echo is not None
    assert echo.tool_name == "call_echo"
    assert echo.arguments == {"text": "回显这段任务目标"}

    read = default_execution_config("project_report", "read alpha")
    assert read is not None
    assert read.tool_name == "read_file"
    assert read.arguments == {"path": "projects/alpha/README.md"}
    assert default_execution_config("payment_audit", "audit") is None


@pytest.mark.worker
@pytest.mark.unit
def test_worker_call_id_is_task_scoped_and_stable() -> None:
    task_id = "11111111-1111-1111-1111-111111111111"
    assert build_worker_call_id(task_id) == f"worker:{task_id}"
    assert build_worker_call_id(task_id) == build_worker_call_id(task_id)
    assert len(build_worker_call_id(task_id)) <= 64


@pytest.mark.worker
@pytest.mark.unit
def test_error_classification_and_result_summary() -> None:
    timeout_code, _ = classify_gateway_exception(httpx2.ConnectTimeout("timed out"))
    assert timeout_code == "gateway_timeout"
    connect_code, _ = classify_gateway_exception(httpx2.ConnectError("connection refused"))
    assert connect_code == "gateway_unavailable"
    denied_code, denied_message = classify_gateway_exception(
        RuntimeError("tool failed: AGENTGUARD_POLICY_DENIED:tool_not_allowed")
    )
    assert denied_code == "tool_not_allowed"
    assert "tool_not_allowed" in denied_message
    assert classify_gateway_exception(RuntimeError("401 Unauthorized"))[0] == "gateway_auth_failed"

    class Block:
        text = "Error: AGENTGUARD_POLICY_DENIED:duplicate_call_id"

    class Result:
        content = [Block()]

    code, message = classify_tool_result(Result())
    assert code == "duplicate_call_id"
    assert "duplicate_call_id" in message
    summary = summarize_tool_result({"content": "x" * 5000})
    assert len(summary) <= 4000
    assert summary.endswith("…")


@pytest.mark.worker
@pytest.mark.unit
def test_worker_rejects_unsafe_heartbeat_configuration() -> None:
    settings = Settings(
        _env_file=None,
        worker_lease_seconds=10,
        worker_heartbeat_interval_seconds=10,
    )
    with pytest.raises(ValueError, match="heartbeat"):
        Worker(settings, None)  # type: ignore[arg-type]
