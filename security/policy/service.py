"""Database-backed policy gate and audit recording for tool execution."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditEvent
from app.models.task import Task, TaskAuthorization
from security.policy.engine import PolicyDecision, ToolCallRequest, evaluate_tool_call


async def authorize_tool_call(
    session: AsyncSession,
    *,
    task_id: str,
    request: ToolCallRequest,
    actor_id: str | None = None,
) -> tuple[PolicyDecision, str]:
    """Consume one task call slot, evaluate policy, and append an audit event.

    Callers must commit the session before executing an allowed tool. The slot
    update is atomic, so concurrent workers cannot exceed the task limit.
    Denied attempts also consume a slot and are audited.
    """
    call_id = str(uuid.uuid4())
    result = await session.execute(
        select(Task, TaskAuthorization)
        .outerjoin(TaskAuthorization, TaskAuthorization.task_id == Task.id)
        .where(Task.id == task_id)
    )
    row = result.one_or_none()

    if row is None:
        decision = PolicyDecision(False, "task_not_found")
    else:
        _task, authorization = row
        if authorization is None:
            decision = PolicyDecision(False, "authorization_not_found")
        else:
            slot = await session.execute(
                update(Task)
                .where(
                    Task.id == task_id,
                    Task.tool_call_count < Task.max_tool_calls,
                )
                .values(tool_call_count=Task.tool_call_count + 1)
            )
            if slot.rowcount != 1:
                decision = PolicyDecision(False, "tool_call_limit_exceeded")
            else:
                decision = evaluate_tool_call(authorization, request)

    session.add(
        AuditEvent(
            task_id=task_id,
            event_type="tool.call.allowed" if decision.allowed else "tool.call.denied",
            actor_type="agent",
            actor_id=actor_id,
            tool_call_id=call_id,
            payload={
                "tool": request.tool_name,
                "action": request.action,
                "decision": "allow" if decision.allowed else "deny",
                "reason": decision.reason,
                "path": request.path,
                "recipient": request.recipient,
                "resource": request.resource,
                "requested_fields": list(request.fields),
            },
        )
    )
    return decision, call_id


async def execute_if_authorized(
    session: AsyncSession,
    *,
    task_id: str,
    request: ToolCallRequest,
    executor: Callable[[], Awaitable[Any]],
    actor_id: str | None = None,
) -> Any:
    """Commit the authorization/audit decision before any downstream effect."""
    decision, _ = await authorize_tool_call(
        session, task_id=task_id, request=request, actor_id=actor_id
    )
    await session.commit()
    if not decision.allowed:
        raise PermissionError(decision.reason)
    return await executor()


def build_mcp_authorizer(
    session_factory: Any,
) -> Callable[[str, str, dict[str, Any]], Awaitable[None]]:
    """Build a fail-closed authorizer callback for the MCP gateway.

    The mapping is deliberately explicit: a newly exposed MCP tool is denied
    until its action mapping and a matching backend authorization template exist.
    """
    tool_actions = {"call_echo": "invoke"}

    async def authorize(task_id: str, tool_name: str, arguments: dict[str, Any]) -> None:
        action = tool_actions.get(tool_name)
        if action is None:
            raise PermissionError("tool_not_registered_for_policy")
        request = ToolCallRequest(tool_name=tool_name, action=action)
        async with session_factory() as session:
            decision, _ = await authorize_tool_call(
                session, task_id=task_id, request=request
            )
            await session.commit()
        if not decision.allowed:
            raise PermissionError(decision.reason)

    return authorize
