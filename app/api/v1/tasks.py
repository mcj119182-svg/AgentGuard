"""Task endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.task import AuthorizationOut, TaskCreate, TaskDetail, TaskOut
from app.services.task_service import create_task, get_task

router = APIRouter(prefix="/tasks", tags=["tasks"])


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
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TEMPLATE_NOT_FOUND", "message": "unknown authorization template"},
        ) from exc
    await session.commit()
    return TaskOut.model_validate(task)


@router.get("/{task_id}", response_model=TaskDetail)
async def get_task_endpoint(
    task_id: str,
    user: CurrentUser,
    session: DbSession,
) -> TaskDetail:
    task = await get_task(session, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TASK_NOT_FOUND", "message": "task not found"},
        )
    if task.user_id != user.id and user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "task belongs to another user"},
        )
    return TaskDetail(
        id=task.id,
        user_id=task.user_id,
        goal=task.goal,
        status=task.status,
        template_id=task.template_id,
        max_tool_calls=task.max_tool_calls,
        tool_call_count=task.tool_call_count,
        result_summary=task.result_summary,
        error_code=task.error_code,
        created_at=task.created_at,
        started_at=task.started_at,
        finished_at=task.finished_at,
        authorization=AuthorizationOut.model_validate(task.authorization),
    )
