"""Task creation, ownership lookup, worker claim/lease, and state transitions."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.time import utcnow
from app.models.audit import AuditEvent
from app.models.task import Task, TaskAuthorization
from app.models.user import User
from app.services.execution_config import (
    TaskExecutionConfig,
    default_execution_config,
)
from app.services.template_service import get_template


class TaskLeaseLostError(RuntimeError):
    """Raised when a worker no longer owns the live lease of a running task."""


async def create_task(
    session: AsyncSession,
    *,
    user: User,
    goal: str,
    template_id: str,
    execution_config: TaskExecutionConfig | dict[str, Any] | None = None,
) -> Task:
    loaded = get_template(template_id)
    template = loaded.template
    if execution_config is None:
        resolved_config = default_execution_config(template_id, goal)
    elif isinstance(execution_config, TaskExecutionConfig):
        resolved_config = execution_config
    else:
        resolved_config = TaskExecutionConfig.model_validate(execution_config)
    task = Task(
        user_id=user.id,
        template_id=template_id,
        goal=goal,
        status="queued",
        execution_config=resolved_config.model_dump() if resolved_config is not None else None,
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


async def _transition(
    session: AsyncSession,
    task_id: str,
    *,
    allowed_from: set[str],
    target: str,
    actor_id: str | None = None,
    actor_type: str = "worker",
    result_summary: str | None = None,
    result_payload: dict[str, Any] | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    expected_worker_id: str | None = None,
    require_active_lease: bool = False,
    payload_extra: dict[str, Any] | None = None,
    event_type: str | None = None,
) -> Task:
    task = await get_task(session, task_id)
    if task is None:
        raise LookupError("task_not_found")
    now = utcnow()
    if expected_worker_id is not None:
        if task.worker_id != expected_worker_id:
            raise TaskLeaseLostError("task_worker_mismatch")
        lease_expires_at = getattr(task, "lease_expires_at", None)
        if require_active_lease and (lease_expires_at is None or lease_expires_at <= now):
            raise TaskLeaseLostError("task_lease_expired")
    if task.status not in allowed_from:
        raise ValueError(f"invalid_task_transition:{task.status}->{target}")
    previous = task.status
    task.status = target
    if target == "running":
        task.started_at = task.started_at or now
        task.finished_at = None
        task.lease_expires_at = None
        task.result_summary = None
        task.result_payload = None
        task.error_code = None
        task.error_message = None
    elif target == "queued":
        task.worker_id = None
        task.lease_expires_at = None
        task.finished_at = None
        task.result_summary = None
        task.result_payload = None
        task.error_code = None
        task.error_message = None
    elif target == "completed":
        task.finished_at = now
        task.lease_expires_at = None
        task.result_summary = result_summary
        task.result_payload = result_payload
        task.error_code = None
        task.error_message = None
    elif target == "failed":
        task.finished_at = now
        task.lease_expires_at = None
        task.result_summary = result_summary
        task.result_payload = result_payload
        task.error_code = error_code
        task.error_message = error_message
    payload: dict[str, Any] = {"from": previous, "to": target, "error_code": error_code}
    if payload_extra:
        payload.update(payload_extra)
    session.add(
        AuditEvent(
            task_id=task.id,
            event_type=event_type or f"task.{target}",
            actor_type=actor_type,
            actor_id=actor_id,
            payload=payload,
        )
    )
    await session.flush()
    return task


async def mark_running(
    session: AsyncSession, task_id: str, *, worker_id: str | None = None
) -> Task:
    task = await _transition(
        session,
        task_id,
        allowed_from={"queued"},
        target="running",
        actor_id=worker_id,
    )
    task.worker_id = worker_id
    return task


async def mark_completed(
    session: AsyncSession,
    task_id: str,
    *,
    result_summary: str,
    result_payload: dict[str, Any] | None = None,
    worker_id: str | None = None,
) -> Task:
    return await _transition(
        session,
        task_id,
        allowed_from={"running"},
        target="completed",
        actor_id=worker_id,
        expected_worker_id=worker_id,
        require_active_lease=worker_id is not None,
        result_summary=result_summary,
        result_payload=result_payload,
    )


async def mark_failed(
    session: AsyncSession,
    task_id: str,
    *,
    error_code: str,
    error_message: str | None = None,
    worker_id: str | None = None,
) -> Task:
    return await _transition(
        session,
        task_id,
        allowed_from={"queued", "running"},
        target="failed",
        actor_id=worker_id,
        expected_worker_id=worker_id,
        require_active_lease=worker_id is not None,
        error_code=error_code,
        error_message=error_message,
    )


async def claim_next_task(
    session: AsyncSession,
    *,
    worker_id: str,
    lease_seconds: float,
    now: datetime | None = None,
) -> Task | None:
    """Atomically claim the oldest queued task using MySQL SKIP LOCKED.

    The row remains locked until the caller commits its transaction. The
    existing ``mark_running`` transition records the running state and its
    audit event; lease ownership and attempt accounting are added in the same
    transaction so a claimed task can never be observed as running without a
    live lease.
    """

    if not worker_id.strip() or len(worker_id) > 64:
        raise ValueError("worker_id must be 1..64 characters")
    if lease_seconds <= 0:
        raise ValueError("lease_seconds must be positive")
    current = now or utcnow()
    result = await session.execute(
        select(Task.id)
        .where(Task.status == "queued")
        .order_by(Task.created_at.asc(), Task.id.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    task_id = result.scalar_one_or_none()
    if task_id is None:
        return None
    task = await mark_running(session, task_id, worker_id=worker_id)
    task.lease_expires_at = current + timedelta(seconds=lease_seconds)
    task.attempt_count = int(getattr(task, "attempt_count", 0) or 0) + 1
    await session.flush()
    return task


async def renew_lease(
    session: AsyncSession,
    task_id: str,
    *,
    worker_id: str,
    lease_seconds: float,
    now: datetime | None = None,
) -> bool:
    """Extend a live lease only while this worker still owns the running task."""

    current = now or utcnow()
    result = await session.execute(
        update(Task)
        .where(
            Task.id == task_id,
            Task.status == "running",
            Task.worker_id == worker_id,
            Task.lease_expires_at.is_not(None),
            Task.lease_expires_at > current,
        )
        .values(lease_expires_at=current + timedelta(seconds=lease_seconds))
        .execution_options(synchronize_session=False)
    )
    await session.flush()
    return result.rowcount == 1


async def recover_expired_leases(
    session: AsyncSession,
    *,
    max_attempts: int,
    now: datetime | None = None,
    limit: int = 100,
) -> int:
    """Requeue or fail running tasks whose worker lease has expired.

    Rows are locked with SKIP LOCKED so concurrent workers never recover the
    same task twice. Attempts are counted at claim time; a task that has used
    all attempts is failed with ``lease_expired``.
    """

    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    if limit < 1:
        raise ValueError("limit must be at least 1")
    current = now or utcnow()
    result = await session.execute(
        select(Task)
        .where(
            Task.status == "running",
            Task.lease_expires_at.is_not(None),
            Task.lease_expires_at < current,
        )
        .order_by(Task.lease_expires_at.asc(), Task.id.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    tasks = list(result.scalars().all())
    recovered = 0
    for task in tasks:
        attempts = int(getattr(task, "attempt_count", 0) or 0)
        old_worker = task.worker_id
        if attempts >= max_attempts:
            await _transition(
                session,
                task.id,
                allowed_from={"running"},
                target="failed",
                actor_type="system",
                actor_id="lease_reaper",
                error_code="lease_expired",
                error_message=f"Worker lease expired after {attempts} attempt(s)",
            )
        else:
            await _transition(
                session,
                task.id,
                allowed_from={"running"},
                target="queued",
                actor_type="system",
                actor_id="lease_reaper",
                error_code="lease_expired",
                event_type="task.requeued",
                payload_extra={
                    "reason_code": "lease_expired",
                    "previous_worker_id": old_worker,
                    "attempt_count": attempts,
                },
            )
        recovered += 1
    return recovered
