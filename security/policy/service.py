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
    """Check policy, atomically reserve quota, and append an audit event.

    The caller must commit before performing any downstream side effect. Denied
    calls are audited but do not consume the task's successful-call quota.
    Concurrent allowed calls cannot exceed the authorization snapshot's quota
    because the counter update includes that limit in the SQL predicate.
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
        task, authorization = row
        if authorization is None:
            decision = PolicyDecision(False, "authorization_not_found")
        elif (
            authorization.user_id != task.user_id
            or authorization.template_id != task.template_id
        ):
            decision = PolicyDecision(False, "authorization_mismatch")
        elif task.status not in {"queued", "running"}:
            decision = PolicyDecision(False, "task_not_active")
        else:
            decision = evaluate_tool_call(authorization, request)
            if decision.allowed:
                slot = await session.execute(
                    update(Task)
                    .where(
                        Task.id == task_id,
                        Task.tool_call_count < authorization.max_tool_calls,
                    )
                    .values(tool_call_count=Task.tool_call_count + 1)
                )
                if slot.rowcount != 1:
                    decision = PolicyDecision(False, "tool_call_limit_exceeded")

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
) -> Callable[[str, str, dict[str, Any], str | None], Awaitable[None]]:
    """Build a fail-closed authorizer callback for the MCP gateway.

    Tool names and actions are explicitly mapped. A tool not listed here is
    denied before any downstream MCP request is made.
    """
    tool_actions = {"call_echo": "invoke", "read_file": "read"}

    async def authorize(
        task_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        actor_id: str | None = None,
    ) -> None:
        action = tool_actions.get(tool_name)
        if action is None:
            raise PermissionError("tool_not_registered_for_policy")
        if not isinstance(arguments, dict):
            raise PermissionError("invalid_tool_arguments")
        request = ToolCallRequest(
            tool_name=tool_name,
            action=action,
            path=arguments.get("path") if tool_name == "read_file" else None,
        )
        async with session_factory() as session:
            decision, _ = await authorize_tool_call(
                session, task_id=task_id, request=request, actor_id=actor_id
            )
            await session.commit()
        if not decision.allowed:
            raise PermissionError(decision.reason)

    return authorize
