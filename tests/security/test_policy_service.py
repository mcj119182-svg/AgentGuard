"""Database policy service tests using a deterministic AsyncSession test double."""

from __future__ import annotations

from typing import Any

import pytest
from app.models.task import Task, TaskAuthorization
from security.policy.engine import ToolCallRequest
from security.policy.service import authorize_tool_call


class FakeResult:
    def __init__(self, *, row: Any = None, rowcount: int = 0) -> None:
        self._row = row
        self.rowcount = rowcount

    def one_or_none(self) -> Any:
        return self._row

    def scalar_one_or_none(self) -> Any:
        return self._row


class FakeSession:
    def __init__(self, row: Any, *, slot_rowcount: int = 1) -> None:
        self.row = row
        self.slot_rowcount = slot_rowcount
        self.calls = 0
        self.added: list[Any] = []
        self.committed = False

    async def execute(self, statement: Any) -> FakeResult:
        self.calls += 1
        sql = str(statement).lower()
        if "audit_events" in sql:
            return FakeResult(row=None)  # idempotency lookup
        if "select" in sql:
            return FakeResult(row=self.row)
        return FakeResult(rowcount=self.slot_rowcount)

    def add(self, item: Any) -> None:
        self.added.append(item)

    async def commit(self) -> None:
        self.committed = True


def _task_and_authorization() -> tuple[Task, TaskAuthorization]:
    task = Task(
        id="task-1",
        user_id=7,
        template_id="mcp_demo",
        status="queued",
        tool_call_count=0,
    )
    authorization = TaskAuthorization(
        task_id="task-1",
        user_id=7,
        template_id="mcp_demo",
        allowed_tools=["call_echo"],
        allowed_actions=["invoke"],
        allowed_paths=[],
        allowed_recipients=[],
        data_scope={},
        max_tool_calls=2,
        template_version="test-v1",
        created_by=7,
    )
    return task, authorization


@pytest.mark.asyncio
async def test_allowed_call_reserves_quota_and_records_audit() -> None:
    task, authorization = _task_and_authorization()
    session = FakeSession((task, authorization))

    decision, call_id = await authorize_tool_call(
        session,
        task_id="task-1",
        request=ToolCallRequest("call_echo", "invoke"),
        actor_id="7",
    )

    assert decision.allowed
    assert decision.reason == "allowed"
    assert call_id
    assert session.calls == 2  # task lookup + atomic quota update
    assert len(session.added) == 1
    audit = session.added[0]
    assert audit.event_type == "tool.call.allowed"
    assert audit.actor_id == "7"
    assert audit.payload["decision"] == "allow"


@pytest.mark.asyncio
async def test_policy_denial_is_audited_without_consuming_quota() -> None:
    task, authorization = _task_and_authorization()
    session = FakeSession((task, authorization))

    decision, _ = await authorize_tool_call(
        session, task_id="task-1", request=ToolCallRequest("delete_everything", "delete")
    )

    assert not decision.allowed
    assert decision.reason == "tool_not_allowed"
    assert session.calls == 1
    assert session.added[0].event_type == "tool.call.denied"


@pytest.mark.asyncio
async def test_quota_exhaustion_denies_and_audits() -> None:
    task, authorization = _task_and_authorization()
    session = FakeSession((task, authorization), slot_rowcount=0)

    decision, _ = await authorize_tool_call(
        session, task_id="task-1", request=ToolCallRequest("call_echo", "invoke")
    )

    assert not decision.allowed
    assert decision.reason == "tool_call_limit_exceeded"
    assert session.added[0].event_type == "tool.call.denied"


@pytest.mark.asyncio
async def test_completed_task_is_denied() -> None:
    task, authorization = _task_and_authorization()
    task.status = "completed"
    session = FakeSession((task, authorization))

    decision, _ = await authorize_tool_call(
        session, task_id="task-1", request=ToolCallRequest("call_echo", "invoke")
    )

    assert not decision.allowed
    assert decision.reason == "task_not_active"
    assert session.calls == 1


@pytest.mark.asyncio
async def test_client_call_id_is_persisted_for_idempotency() -> None:
    task, authorization = _task_and_authorization()
    session = FakeSession((task, authorization))
    decision, _ = await authorize_tool_call(
        session,
        task_id="task-1",
        request=ToolCallRequest("call_echo", "invoke", call_id="client-001"),
    )
    assert decision.allowed
    assert session.added[0].client_call_id == "client-001"


@pytest.mark.asyncio
async def test_duplicate_client_call_id_is_denied() -> None:
    task, authorization = _task_and_authorization()

    class DuplicateSession(FakeSession):
        async def execute(self, _statement: Any) -> FakeResult:
            self.calls += 1
            return FakeResult(row=123)

    session = DuplicateSession((task, authorization))
    decision, _ = await authorize_tool_call(
        session,
        task_id="task-1",
        request=ToolCallRequest("call_echo", "invoke", call_id="client-001"),
    )
    assert not decision.allowed
    assert decision.reason_code == "duplicate_call_id"
    assert session.added[0].client_call_id is None
