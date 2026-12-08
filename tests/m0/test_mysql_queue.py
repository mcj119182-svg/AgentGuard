"""M0: MySQL lease queue create/claim/complete/fail/recover semantics."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
import pytest_asyncio
from m0.mysql_queue import M0Queue, m0_tasks, utcnow
from sqlalchemy import delete


@pytest_asyncio.fixture
async def queue(mysql_url: str):
    q = M0Queue(mysql_url)
    await q.create_schema()
    async with q.engine.begin() as conn:
        await conn.execute(delete(m0_tasks))
    try:
        yield q
    finally:
        await q.close()


@pytest.mark.m0
@pytest.mark.integration
async def test_create_claim_complete(queue: M0Queue) -> None:
    task_id = await queue.enqueue({"goal": "normal"})
    claimed = await queue.claim(worker_id="worker-1", lease_seconds=30)
    assert claimed is not None
    assert claimed["id"] == task_id
    assert claimed["status"] == "running"
    assert claimed["attempts"] == 1

    assert await queue.complete(task_id, worker_id="worker-1") is True
    final = await queue.get(task_id)
    assert final is not None
    assert final["status"] == "completed"
    assert final["worker_id"] is None


@pytest.mark.m0
@pytest.mark.integration
async def test_two_workers_do_not_claim_the_same_task(queue: M0Queue) -> None:
    task_id = await queue.enqueue({"goal": "only-once"})
    left, right = await asyncio.gather(
        queue.claim(worker_id="worker-a"),
        queue.claim(worker_id="worker-b"),
    )
    claimed = [item for item in (left, right) if item is not None]
    assert len(claimed) == 1
    assert claimed[0]["id"] == task_id
    assert claimed[0]["worker_id"] in {"worker-a", "worker-b"}


@pytest.mark.m0
@pytest.mark.integration
async def test_failure_retries_then_exhausts(queue: M0Queue) -> None:
    task_id = await queue.enqueue({"goal": "retry"}, max_attempts=2)

    first = await queue.claim(worker_id="worker-1")
    assert first is not None
    assert await queue.fail(task_id, worker_id="worker-1", error="boom") == "queued"

    second = await queue.claim(worker_id="worker-2")
    assert second is not None
    assert second["attempts"] == 2
    assert await queue.fail(task_id, worker_id="worker-2", error="boom") == "failed"

    final = await queue.get(task_id)
    assert final is not None
    assert final["status"] == "failed"
    assert final["last_error"] == "boom"


@pytest.mark.m0
@pytest.mark.integration
async def test_expired_lease_is_recovered(queue: M0Queue) -> None:
    task_id = await queue.enqueue({"goal": "recover"})
    first = await queue.claim(worker_id="worker-dead", lease_seconds=1)
    assert first is not None

    recovered = await queue.recover_expired(now=utcnow() + timedelta(seconds=60))
    assert recovered == 1
    after_recovery = await queue.get(task_id)
    assert after_recovery is not None
    assert after_recovery["status"] == "queued"
    assert after_recovery["last_error"] == "lease_expired"

    second = await queue.claim(worker_id="worker-alive")
    assert second is not None
    assert second["attempts"] == 2


@pytest.mark.m0
@pytest.mark.integration
async def test_lease_expiry_after_max_attempts_marks_failed(queue: M0Queue) -> None:
    task_id = await queue.enqueue({"goal": "dead"}, max_attempts=1)
    claimed = await queue.claim(worker_id="worker-dead", lease_seconds=1)
    assert claimed is not None

    await queue.recover_expired(now=utcnow() + timedelta(seconds=60))
    final = await queue.get(task_id)
    assert final is not None
    assert final["status"] == "failed"
    assert final["last_error"] == "lease_expired_attempts_exhausted"
