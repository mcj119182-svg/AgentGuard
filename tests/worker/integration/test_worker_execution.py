"""Real MySQL + real MCP Gateway/Downstream worker execution tests."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

import pytest


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
async def test_worker_claims_and_calls_echo_through_gateway(
    live_mcp: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
    fetch_audit: Any,
) -> None:
    task_id = await create_worker_task("hello-worker-echo", template_id="mcp_demo")
    worker = worker_factory("worker-echo")

    assert await worker.process_next() is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "completed"
    assert final.worker_id == "worker-echo"
    assert final.tool_call_count == 1
    assert final.attempt_count == 1
    assert final.error_code is None
    assert final.result_payload is not None
    assert final.result_payload["task_id"] == task_id
    assert final.result_payload["downstream"]["echo"] == "hello-worker-echo"
    assert "hello-worker-echo" in (final.result_summary or "")
    assert live_mcp["hooks"]["echo_calls"] == ["hello-worker-echo"]

    events = await fetch_audit(task_id)
    event_types = [event.event_type for event in events]
    assert event_types == [
        "task.created",
        "task.running",
        "tool.call.allowed",
        "task.completed",
    ]
    assert events[1].actor_id == "worker-echo"
    assert events[-1].actor_id == "worker-echo"


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
async def test_worker_calls_read_file_through_gateway_and_persists_result(
    live_mcp: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
) -> None:
    task_id = await create_worker_task(
        "read Alpha README via worker",
        template_id="project_report",
    )
    worker = worker_factory("worker-read")

    assert await worker.process_next() is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "completed"
    assert final.tool_call_count == 1
    assert final.result_payload is not None
    downstream = final.result_payload["downstream"]
    assert downstream["path"] == "projects/alpha/README.md"
    assert "Alpha Project" in downstream["content"]
    assert "Alpha Project" in (final.result_summary or "")
    assert live_mcp["hooks"]["read_calls"] == ["projects/alpha/README.md"]


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
@pytest.mark.security
async def test_worker_marks_task_failed_when_gateway_policy_denies_tool(
    live_mcp: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
    fetch_audit: Any,
) -> None:
    task_id = await create_worker_task(
        "mcp_demo does not allow read_file",
        template_id="mcp_demo",
        execution_config={
            "tool_name": "read_file",
            "arguments": {"path": "projects/alpha/README.md"},
        },
    )
    worker = worker_factory("worker-denied")

    assert await worker.process_next() is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "failed"
    assert final.error_code == "tool_not_allowed"
    assert final.error_message is not None
    assert "tool_not_allowed" in final.error_message
    assert final.result_payload is None
    assert final.tool_call_count == 0
    assert final.finished_at is not None
    assert live_mcp["hooks"]["read_calls"] == []

    events = await fetch_audit(task_id)
    event_types = [event.event_type for event in events]
    assert event_types == [
        "task.created",
        "task.running",
        "tool.call.denied",
        "task.failed",
    ]
    denied = events[2]
    assert denied.payload["reason_code"] == "tool_not_allowed"
    assert denied.payload["tool"] == "read_file"


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
async def test_task_is_observable_as_running_before_completion(
    live_mcp: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
) -> None:
    gate: dict[str, threading.Event] = {
        "entered": threading.Event(),
        "release": threading.Event(),
    }
    live_mcp["hooks"]["echo_gate"] = gate
    task_id = await create_worker_task("observe-running-state", template_id="mcp_demo")
    worker = worker_factory("worker-observer")

    running = asyncio.create_task(worker.process_next())
    try:
        entered = await asyncio.to_thread(gate["entered"].wait, 5)
        assert entered, "worker never reached the real downstream echo tool"
        mid = await fetch_task(task_id)
        assert mid is not None
        assert mid.status == "running"
        assert mid.worker_id == "worker-observer"
        assert mid.started_at is not None
        assert mid.finished_at is None
        assert mid.lease_expires_at is not None
    finally:
        gate["release"].set()
    assert await asyncio.wait_for(running, timeout=10) is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "completed"
    assert final.finished_at is not None


@pytest.mark.worker
@pytest.mark.integration
async def test_missing_execution_config_fails_explicitly(
    db_env: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
) -> None:
    task_id = await create_worker_task(
        "payment audit is not executable yet", template_id="payment_audit"
    )
    worker = worker_factory("worker-no-config")

    assert await worker.process_next() is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "failed"
    assert final.error_code == "execution_config_missing"
    assert "execution_config" in (final.error_message or "")
    assert final.tool_call_count == 0
