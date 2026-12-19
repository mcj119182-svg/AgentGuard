"""Task and task-scoped audit/token endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models.audit import AuditEvent
from app.models.task import Task
from app.models.user import User
from app.schemas.task import (
    AuditEventOut,
    AuthorizationOut,
    TaskCreate,
    TaskDetail,
    TaskOut,
    TaskTokenOut,
)
from app.services.task_service import create_task, get_task
from app.services.token_service import issue_task_token

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _check_owner(task: Task, user: User) -> None:
    if task.user_id != user.id and user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "task belongs to another user"},
        )


@router.post("", status_code=status.HTTP_201_CREATED, response_model=TaskOut)
async def create_task_endpoint(
    payload: TaskCreate,
    user: CurrentUser,
    session: DbSession,
) -> TaskOut:
    try:
        task = await create_task(
            session,
            user=user,
            goal=payload.goal,
            template_id=payload.template_id,
            execution_config=payload.execution_config,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TEMPLATE_NOT_FOUND", "message": "unknown authorization template"},
        ) from exc
    await session.commit()
    task = await get_task(session, task.id)
    assert task is not None
    return TaskOut(
        id=task.id,
        status=task.status,
        template_id=task.template_id,
        max_tool_calls=task.authorization.max_tool_calls,
        created_at=task.created_at,
    )


@router.get("/{task_id}", response_model=TaskDetail)
async def get_task_endpoint(task_id: str, user: CurrentUser, session: DbSession) -> TaskDetail:
    task = await get_task(session, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail={"code": "TASK_NOT_FOUND"})
    _check_owner(task, user)
    return TaskDetail(
        id=task.id,
        user_id=task.user_id,
        goal=task.goal,
        status=task.status,
        template_id=task.template_id,
        max_tool_calls=task.authorization.max_tool_calls,
        tool_call_count=task.tool_call_count,
        attempt_count=task.attempt_count,
        execution_config=task.execution_config,
        result_summary=task.result_summary,
        result_payload=task.result_payload,
        error_code=task.error_code,
        error_message=task.error_message,
        created_at=task.created_at,
        started_at=task.started_at,
        finished_at=task.finished_at,
        authorization=AuthorizationOut.model_validate(task.authorization),
    )


@router.get("/{task_id}/token", response_model=TaskTokenOut)
async def get_task_token_endpoint(
    task_id: str, user: CurrentUser, session: DbSession
) -> TaskTokenOut:
    try:
        token, expires_in = await issue_task_token(session, task_id=task_id, user=user)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "TASK_NOT_FOUND"}) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "FORBIDDEN"}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": "TASK_NOT_ACTIVE"}) from exc
    await session.commit()
    return TaskTokenOut(access_token=token, expires_in=expires_in)


@router.get("/{task_id}/audit", response_model=list[AuditEventOut])
async def get_task_audit_endpoint(
    task_id: str, user: CurrentUser, session: DbSession
) -> list[AuditEventOut]:
    task = await get_task(session, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail={"code": "TASK_NOT_FOUND"})
    _check_owner(task, user)
    result = await session.execute(
        select(AuditEvent)
        .where(AuditEvent.task_id == task_id)
        .order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc())
    )
    return [AuditEventOut.model_validate(event) for event in result.scalars().all()]
