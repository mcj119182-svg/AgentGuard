"""Task creation/query service."""

from __future__ import annotations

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
    task = Task(
        user_id=user.id,
        template_id=template_id,
        goal=goal,
        status="queued",
        max_tool_calls=template.max_tool_calls,
    )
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
