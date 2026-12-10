"""Issue short-lived task-scoped JWTs for the MCP gateway."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, settings
from app.core.tokens import make_task_token
from app.models.user import User
from app.services.task_service import get_task


async def issue_task_token(
    session: AsyncSession,
    *,
    task_id: str,
    user: User,
    config: Settings = settings,
) -> tuple[str, int]:
    task = await get_task(session, task_id)
    if task is None:
        raise LookupError("task_not_found")
    if task.user_id != user.id and user.role != "admin":
        raise PermissionError("task_forbidden")
    if task.status not in {"queued", "running"}:
        raise ValueError("task_not_active")
    token = make_task_token(
        secret=config.task_token_secret,
        task_id=task.id,
        user_id=user.id,
        audience="gateway",
        ttl_seconds=config.task_token_ttl_seconds,
    )
    return token, config.task_token_ttl_seconds
