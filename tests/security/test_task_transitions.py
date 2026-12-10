from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.services import task_service


class FakeSession:
    def __init__(self) -> None:
        self.added: list[object] = []
        self.flushed = False

    def add(self, value: object) -> None:
        self.added.append(value)

    async def flush(self) -> None:
        self.flushed = True


@pytest.mark.asyncio
async def test_task_status_transitions_and_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    task = SimpleNamespace(
        id="task-1",
        status="queued",
        started_at=None,
        finished_at=None,
        result_summary=None,
        error_code=None,
        error_message=None,
        worker_id=None,
    )

    async def fake_get_task(_session: object, _task_id: str) -> object:
        return task

    monkeypatch.setattr(task_service, "get_task", fake_get_task)
    session = FakeSession()
    await task_service.mark_running(session, "task-1", worker_id="worker-1")
    assert task.status == "running"
    assert task.worker_id == "worker-1"
    await task_service.mark_completed(session, "task-1", result_summary="done")
    assert task.status == "completed"
    assert task.result_summary == "done"
    assert task.finished_at is not None
    assert [event.event_type for event in session.added] == ["task.running", "task.completed"]


@pytest.mark.asyncio
async def test_failed_task_records_error_and_rejects_invalid_transition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = SimpleNamespace(
        id="task-2",
        status="queued",
        started_at=None,
        finished_at=None,
        result_summary=None,
        error_code=None,
        error_message=None,
        worker_id=None,
    )

    async def fake_get_task(_session: object, _task_id: str) -> object:
        return task

    monkeypatch.setattr(task_service, "get_task", fake_get_task)
    session = FakeSession()
    await task_service.mark_failed(
        session, "task-2", error_code="WORKER_ERROR", error_message="failed"
    )
    assert task.status == "failed"
    assert task.error_code == "WORKER_ERROR"
    assert task.error_message == "failed"
    with pytest.raises(ValueError, match="invalid_task_transition"):
        await task_service.mark_running(session, "task-2", worker_id="worker-1")


@pytest.mark.asyncio
async def test_downstream_failure_is_written_to_audit() -> None:
    from security.policy.service import record_tool_call_failure

    class Session:
        def __init__(self) -> None:
            self.added: list[object] = []
            self.committed = False

        def add(self, value: object) -> None:
            self.added.append(value)

        async def commit(self) -> None:
            self.committed = True

        async def __aenter__(self) -> Session:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

    class Factory:
        def __init__(self) -> None:
            self.session = Session()

        def __call__(self) -> Session:
            return self.session

    factory = Factory()
    await record_tool_call_failure(
        factory,
        task_id="task-failed",
        tool_name="read_file",
        actor_id="7",
    )
    event = factory.session.added[0]
    assert event.event_type == "tool.call.failed"
    assert event.payload["reason_code"] == "downstream_failed"
    assert factory.session.committed
