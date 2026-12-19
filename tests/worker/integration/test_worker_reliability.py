"""Worker concurrency, lease recovery, deduplication, and gateway failure tests."""

from __future__ import annotations

import asyncio
import threading
from datetime import timedelta
from typing import Any

import pytest
from app.core.time import utcnow
from app.models import User
from app.services.execution_config import build_worker_call_id
from app.services.task_service import claim_next_task
from app.services.token_service import issue_task_token
from app.worker import Worker
from m0.client import open_client


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
async def test_two_workers_do_not_claim_the_same_task(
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
    task_id = await create_worker_task("only-one-worker-may-execute", template_id="mcp_demo")
    first = worker_factory("worker-a")
    second = worker_factory("worker-b")

    first_run = asyncio.create_task(first.process_next())
    try:
        entered = await asyncio.to_thread(gate["entered"].wait, 5)
        assert entered
        assert await asyncio.wait_for(second.process_next(), timeout=5) is False
    finally:
        gate["release"].set()
    assert await asyncio.wait_for(first_run, timeout=10) is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "completed"
    assert final.worker_id == "worker-a"
    assert final.attempt_count == 1
    assert live_mcp["hooks"]["echo_calls"] == ["only-one-worker-may-execute"]


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
async def test_two_workers_drain_queue_without_duplicate_execution(
    live_mcp: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
) -> None:
    expected = [f"parallel-task-{index}" for index in range(6)]
    task_ids = [await create_worker_task(text, template_id="mcp_demo") for text in expected]
    workers = [worker_factory("worker-drain-a"), worker_factory("worker-drain-b")]

    async def drain(worker: Worker) -> int:
        count = 0
        while await worker.process_next():
            count += 1
        return count

    counts = await asyncio.gather(*(drain(worker) for worker in workers))
    assert sum(counts) == len(task_ids)
    assert sorted(live_mcp["hooks"]["echo_calls"]) == sorted(expected)
    finals = [await fetch_task(task_id) for task_id in task_ids]
    assert all(task is not None and task.status == "completed" for task in finals)
    assert all(task is not None and task.tool_call_count == 1 for task in finals)
    assert all(task is not None and task.attempt_count == 1 for task in finals)


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
async def test_expired_lease_is_requeued_and_recovered_by_another_worker(
    db_env: dict[str, Any],
    live_mcp: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
    fetch_audit: Any,
) -> None:
    task_id = await create_worker_task("recover-after-crash", template_id="mcp_demo")
    async with db_env["session_factory"]() as session, session.begin():
        claimed = await claim_next_task(
            session,
            worker_id="worker-dead",
            lease_seconds=30,
            now=utcnow() - timedelta(minutes=5),
        )
        assert claimed is not None
        assert claimed.id == task_id

    recovery_worker = worker_factory("worker-recovery")
    assert await recovery_worker.process_next() is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "completed"
    assert final.worker_id == "worker-recovery"
    assert final.attempt_count == 2
    assert final.result_payload is not None
    assert final.result_payload["downstream"]["echo"] == "recover-after-crash"
    assert live_mcp["hooks"]["echo_calls"] == ["recover-after-crash"]
    events = await fetch_audit(task_id)
    requeued = [event for event in events if event.event_type == "task.requeued"]
    assert len(requeued) == 1
    assert requeued[0].payload["reason_code"] == "lease_expired"
    assert requeued[0].payload["previous_worker_id"] == "worker-dead"


@pytest.mark.worker
@pytest.mark.integration
async def test_expired_lease_with_exhausted_attempts_marks_task_failed(
    db_env: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
    fetch_audit: Any,
) -> None:
    task_id = await create_worker_task("lease-exhausted", template_id="mcp_demo")
    async with db_env["session_factory"]() as session, session.begin():
        claimed = await claim_next_task(
            session,
            worker_id="worker-dead",
            lease_seconds=30,
            now=utcnow() - timedelta(minutes=5),
        )
        assert claimed is not None

    worker = worker_factory("worker-reaper", worker_max_attempts=1)
    assert await worker.process_next() is False

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "failed"
    assert final.error_code == "lease_expired"
    assert final.attempt_count == 1
    assert final.finished_at is not None
    events = await fetch_audit(task_id)
    assert [event.event_type for event in events] == [
        "task.created",
        "task.running",
        "task.failed",
    ]


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
async def test_recovery_after_tool_success_does_not_repeat_downstream_side_effect(
    db_env: dict[str, Any],
    live_mcp: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
) -> None:
    """Simulate a crash after Gateway allowed/executed the call but before result save."""

    task_id = await create_worker_task("crash-after-tool-success", template_id="mcp_demo")
    settings = db_env["settings"]
    async with db_env["session_factory"]() as session, session.begin():
        claimed = await claim_next_task(
            session,
            worker_id="worker-dead",
            lease_seconds=30,
            now=utcnow() - timedelta(minutes=5),
        )
        assert claimed is not None
    async with db_env["session_factory"]() as session:
        user = await session.get(User, db_env["user_id"])
        assert user is not None
        token, _ = await issue_task_token(
            session,
            task_id=task_id,
            user=user,
            config=settings,
        )
    async with open_client(live_mcp["gateway_url"], token) as client:
        first_result = await client.call_tool(
            "call_echo",
            {
                "text": "crash-after-tool-success",
                "call_id": build_worker_call_id(task_id),
            },
        )
    assert not first_result.is_error
    assert live_mcp["hooks"]["echo_calls"] == ["crash-after-tool-success"]

    recovery_worker = worker_factory("worker-recovery-after-call")
    assert await recovery_worker.process_next() is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "failed"
    assert final.error_code == "duplicate_call_id"
    assert final.error_message is not None
    assert "duplicate_call_id" in final.error_message
    assert final.tool_call_count == 1
    assert final.result_payload is None
    assert live_mcp["hooks"]["echo_calls"] == ["crash-after-tool-success"]


@pytest.mark.worker
@pytest.mark.integration
async def test_gateway_unavailable_marks_task_failed_without_tool_call(
    db_env: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
    fetch_audit: Any,
    unused_gateway_url: str,
) -> None:
    task_id = await create_worker_task("gateway-is-down", template_id="mcp_demo")
    worker = worker_factory("worker-no-gateway", gateway_url=unused_gateway_url)

    assert await worker.process_next() is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "failed"
    assert final.error_code is not None
    assert final.error_code.startswith("gateway_")
    assert final.error_message
    assert final.tool_call_count == 0
    assert final.result_payload is None
    events = await fetch_audit(task_id)
    assert [event.event_type for event in events] == [
        "task.created",
        "task.running",
        "task.failed",
    ]


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
@pytest.mark.security
async def test_expired_task_jwt_is_rejected_and_task_fails_cleanly(
    db_env: dict[str, Any],
    live_mcp: dict[str, Any],
    create_worker_task: Any,
    worker_factory: Any,
    fetch_task: Any,
) -> None:
    task_id = await create_worker_task("expired-jwt", template_id="mcp_demo")
    worker = worker_factory("worker-expired-jwt", task_token_ttl_seconds=0)

    assert await worker.process_next() is True

    final = await fetch_task(task_id)
    assert final is not None
    assert final.status == "failed"
    assert final.error_code is not None
    assert final.error_code in {"gateway_auth_failed", "gateway_error"}
    assert final.tool_call_count == 0
    assert live_mcp["hooks"]["echo_calls"] == []


@pytest.mark.worker
@pytest.mark.integration
@pytest.mark.real_mcp
async def test_graceful_shutdown_finishes_inflight_task_and_leaves_next_queued(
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
    first_id = await create_worker_task("graceful-first", template_id="mcp_demo")
    second_id = await create_worker_task("graceful-second", template_id="mcp_demo")
    worker = worker_factory("worker-graceful", worker_poll_interval_seconds=0.05)
    stop_event = asyncio.Event()

    running = asyncio.create_task(worker.run_forever(stop_event))
    try:
        entered = await asyncio.to_thread(gate["entered"].wait, 5)
        assert entered
        stop_event.set()
    finally:
        gate["release"].set()
    await asyncio.wait_for(running, timeout=10)

    finals = [await fetch_task(first_id), await fetch_task(second_id)]
    completed = [task for task in finals if task is not None and task.status == "completed"]
    queued = [task for task in finals if task is not None and task.status == "queued"]
    assert len(completed) == 1
    assert len(queued) == 1
    assert queued[0].worker_id is None
    assert live_mcp["hooks"]["echo_calls"] == [completed[0].goal]
