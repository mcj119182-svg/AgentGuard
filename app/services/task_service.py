"""Task creation, ownership lookup, and worker-facing state transitions."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.audit import AuditEvent
from app.models.task import Task, TaskAuthorization
from app.models.user import User
from app.services.template_service import get_template


async def create_task(
    session: AsyncSession,
    *,
    user: User,
    goal: str,
    template_id: str,
) -> Task:
    loaded = get_template(template_id)
    template = loaded.template
    task = Task(user_id=user.id, template_id=template_id, goal=goal, status="queued")
    session.add(task)
    await session.flush()

    session.add(
        TaskAuthorization(
            task_id=task.id,
            user_id=user.id,
            template_id=template_id,
            template_version=loaded.version,
            allowed_tools=list(template.allowed_tools),
            allowed_paths=list(template.allowed_paths),
            allowed_actions=list(template.allowed_actions),
            allowed_recipients=list(template.allowed_recipients),
            data_scope=dict(template.data_scope),
            max_tool_calls=template.max_tool_calls,
            created_by=user.id,
        )
    )
    session.add(
        AuditEvent(
            task_id=task.id,
            event_type="task.created",
            actor_type="user",
            actor_id=str(user.id),
            payload={"template_id": template_id, "template_version": loaded.version},
        )
    )
    await session.flush()
    return task


async def get_task(session: AsyncSession, task_id: str) -> Task | None:
    result = await session.execute(
        select(Task).where(Task.id == task_id).options(selectinload(Task.authorization))
    )
    return result.scalar_one_or_none()


async def _transition(
    session: AsyncSession,
    task_id: str,
    *,
    allowed_from: set[str],
    target: str,
    actor_id: str | None = None,
    result_summary: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> Task:
    task = await get_task(session, task_id)
    if task is None:
        raise LookupError("task_not_found")
    if task.status not in allowed_from:
        raise ValueError(f"invalid_task_transition:{task.status}->{target}")
    now = datetime.now(UTC).replace(tzinfo=None)
    previous = task.status
    task.status = target
    if target == "running":
        task.started_at = task.started_at or now
        task.error_code = None
        task.error_message = None
    else:
        task.finished_at = now
        task.result_summary = result_summary
        task.error_code = error_code
        task.error_message = error_message
    session.add(
        AuditEvent(
            task_id=task.id,
            event_type=f"task.{target}",
            actor_type="worker",
            actor_id=actor_id,
            payload={"from": previous, "to": target, "error_code": error_code},
        )
    )
    await session.flush()
    return task


async def mark_running(
    session: AsyncSession, task_id: str, *, worker_id: str | None = None
) -> Task:
    task = await _transition(
        session, task_id, allowed_from={"queued"}, target="running", actor_id=worker_id
    )
    task.worker_id = worker_id
    return task


async def mark_completed(
    session: AsyncSession, task_id: str, *, result_summary: str
) -> Task:
    return await _transition(
        session,
        task_id,
        allowed_from={"running"},
        target="completed",
        result_summary=result_summary,
    )


async def mark_failed(
    session: AsyncSession,
    task_id: str,
    *,
    error_code: str,
    error_message: str | None = None,
) -> Task:
    return await _transition(
        session,
        task_id,
        allowed_from={"queued", "running"},
        target="failed",
        error_code=error_code,
        error_message=error_message,
    )
