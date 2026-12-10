"""Database-backed policy gate and append-only tool-call audit recording."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditEvent
from app.models.task import Task, TaskAuthorization
from security.policy.engine import (
    PolicyDecision,
    SecurityContext,
    ToolCallRequest,
    evaluate_tool_call,
)
from security.policy.reasons import PolicyDeniedError, PolicyReason


def _security_context(authorization: TaskAuthorization) -> SecurityContext:
    return SecurityContext(
        allowed_tools=authorization.allowed_tools,
        allowed_actions=authorization.allowed_actions,
        allowed_paths=authorization.allowed_paths,
        allowed_recipients=authorization.allowed_recipients,
        data_scope=authorization.data_scope,
    )


async def authorize_tool_call(
    session: AsyncSession,
    *,
    task_id: str,
    request: ToolCallRequest,
    actor_id: str | None = None,
) -> tuple[PolicyDecision, str]:
    """Authorize a call, reserve quota atomically, and persist the decision."""
    tool_call_id = str(uuid.uuid4())
    client_call_id = request.call_id

    if client_call_id:
        duplicate = await session.execute(
            select(AuditEvent.id).where(
                AuditEvent.task_id == task_id,
                AuditEvent.client_call_id == client_call_id,
            )
        )
        if duplicate.scalar_one_or_none() is not None:
            decision = PolicyDecision(False, PolicyReason.DUPLICATE_CALL_ID.value)
            session.add(
                AuditEvent(
                    task_id=task_id,
                    event_type="tool.call.denied",
                    actor_type="agent",
                    actor_id=actor_id,
                    tool_call_id=tool_call_id,
                    client_call_id=None,
                    payload={
                        "tool": request.tool_name,
                        "decision": "deny",
                        "reason_code": decision.reason_code,
                        "duplicate_client_call_id": client_call_id,
                    },
                )
            )
            return decision, tool_call_id

    result = await session.execute(
        select(Task, TaskAuthorization)
        .outerjoin(TaskAuthorization, TaskAuthorization.task_id == Task.id)
        .where(Task.id == task_id)
    )
    row = result.one_or_none()
    if row is None:
        decision = PolicyDecision(False, PolicyReason.TASK_NOT_FOUND.value)
    else:
        task, authorization = row
        if authorization is None:
            decision = PolicyDecision(False, PolicyReason.AUTHORIZATION_NOT_FOUND.value)
        elif (
            authorization.user_id != task.user_id
            or authorization.template_id != task.template_id
        ):
            decision = PolicyDecision(False, PolicyReason.AUTHORIZATION_MISMATCH.value)
        elif task.status not in {"queued", "running"}:
            decision = PolicyDecision(False, PolicyReason.TASK_NOT_ACTIVE.value)
        else:
            decision = evaluate_tool_call(_security_context(authorization), request)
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
                    decision = PolicyDecision(
                        False, PolicyReason.TOOL_CALL_LIMIT_EXCEEDED.value
                    )

    session.add(
        AuditEvent(
            task_id=task_id,
            event_type="tool.call.allowed" if decision.allowed else "tool.call.denied",
            actor_type="agent",
            actor_id=actor_id,
            tool_call_id=tool_call_id,
            client_call_id=client_call_id,
            payload={
                "tool": request.tool_name,
                "action": request.action,
                "decision": "allow" if decision.allowed else "deny",
                "reason_code": decision.reason_code,
                "path": request.path,
                "recipient": request.recipient,
                "resource": request.resource,
                "requested_fields": list(request.fields),
            },
        )
    )
    return decision, tool_call_id


async def record_tool_call_failure(
    session_factory: Any,
    *,
    task_id: str,
    tool_name: str,
    actor_id: str | None,
    client_call_id: str | None = None,
    reason_code: str = PolicyReason.DOWNSTREAM_FAILED.value,
) -> None:
    async with session_factory() as session:
        session.add(
            AuditEvent(
                task_id=task_id,
                event_type="tool.call.failed",
                actor_type="agent",
                actor_id=actor_id,
                payload={
                    "tool": tool_name,
                    "decision": "error",
                    "reason_code": reason_code,
                    "client_call_id": client_call_id,
                },
            )
        )
        await session.commit()


async def execute_if_authorized(
    session: AsyncSession,
    *,
    task_id: str,
    request: ToolCallRequest,
    executor: Callable[[], Awaitable[Any]],
    actor_id: str | None = None,
) -> Any:
    decision, _ = await authorize_tool_call(
        session, task_id=task_id, request=request, actor_id=actor_id
    )
    await session.commit()
    if not decision.allowed:
        raise PolicyDeniedError(decision.reason_code)
    return await executor()


def build_mcp_authorizer(
    session_factory: Any,
) -> Callable[[str, str, dict[str, Any], str | None], Awaitable[None]]:
    """Build a fail-closed authorizer callback for the MCP gateway."""
    tool_actions = {"call_echo": "invoke", "read_file": "read"}

    async def authorize(
        task_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        actor_id: str | None = None,
    ) -> None:
        action = tool_actions.get(tool_name)
        if action is None:
            raise PolicyDeniedError(PolicyReason.TOOL_NOT_REGISTERED_FOR_POLICY.value)
        if not isinstance(arguments, dict):
            raise PolicyDeniedError(PolicyReason.INVALID_TOOL_ARGUMENTS.value)
        call_id = arguments.get("call_id")
        if not isinstance(call_id, str) or not call_id.strip() or len(call_id) > 64:
            raise PolicyDeniedError(PolicyReason.INVALID_TOOL_ARGUMENTS.value)
        request = ToolCallRequest(
            tool_name=tool_name,
            action=action,
            path=arguments.get("path") if tool_name == "read_file" else None,
            call_id=call_id,
        )
        async with session_factory() as session:
            decision, _ = await authorize_tool_call(
                session, task_id=task_id, request=request, actor_id=actor_id
            )
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                if call_id:
                    duplicate = await session.execute(
                        select(AuditEvent.id).where(
                            AuditEvent.task_id == task_id,
                            AuditEvent.client_call_id == call_id,
                        )
                    )
                    if duplicate.scalar_one_or_none() is not None:
                        session.add(
                            AuditEvent(
                                task_id=task_id,
                                event_type="tool.call.denied",
                                actor_type="agent",
                                actor_id=actor_id,
                                tool_call_id=str(uuid.uuid4()),
                                payload={
                                    "tool": tool_name,
                                    "decision": "deny",
                                    "reason_code": PolicyReason.DUPLICATE_CALL_ID.value,
                                    "duplicate_client_call_id": call_id,
                                },
                            )
                        )
                        await session.commit()
                        raise PolicyDeniedError(PolicyReason.DUPLICATE_CALL_ID.value) from exc
                raise
        if not decision.allowed:
            raise PolicyDeniedError(decision.reason_code)

    return authorize
