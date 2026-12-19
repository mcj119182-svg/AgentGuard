"""Background worker: claim queued tasks and execute them through the MCP Gateway."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import socket
import uuid
from collections.abc import Iterator
from typing import Any

import httpx2
from m0.client import open_client
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.task import Task
from app.models.user import User
from app.services.execution_config import TaskExecutionConfig, build_worker_call_id
from app.services.task_service import (
    TaskLeaseLostError,
    claim_next_task,
    mark_completed,
    mark_failed,
    recover_expired_leases,
    renew_lease,
)
from app.services.token_service import issue_task_token

logger = logging.getLogger("agentguard.worker")

MAX_ERROR_MESSAGE_LENGTH = 2000
RESULT_SUMMARY_MAX_CHARS = 4000
_POLICY_REASON_RE = re.compile(r"AGENTGUARD_POLICY_DENIED:([A-Za-z0-9_]+)")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")


class _ExecutionConfigError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class _ExecutionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _sanitize_error_text(text: str) -> str:
    return _BEARER_RE.sub("Bearer <redacted>", text)


def _exception_message(exc: BaseException) -> str:
    message = str(exc).strip()
    if not message:
        message = type(exc).__name__
    return _truncate(
        _sanitize_error_text(f"{type(exc).__name__}: {message}"), MAX_ERROR_MESSAGE_LENGTH
    )


def _walk_exception_chain(exc: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        nested = getattr(current, "exceptions", None)
        if nested:
            stack.extend(nested)
        cause = getattr(current, "__cause__", None)
        context = getattr(current, "__context__", None)
        if cause is not None:
            stack.append(cause)
        if context is not None:
            stack.append(context)


def classify_gateway_exception(exc: BaseException) -> tuple[str, str]:
    """Map MCP/HTTP failures to stable task error codes without leaking secrets."""

    chain = list(_walk_exception_chain(exc))
    message = _exception_message(exc)
    for item in chain:
        text = str(item)
        match = _POLICY_REASON_RE.search(text)
        if match:
            reason = match.group(1)[:64]
            return reason, f"Gateway policy denied tool call: {reason}"
        serialized = repr(item)
        match = _POLICY_REASON_RE.search(serialized)
        if match:
            reason = match.group(1)[:64]
            return reason, f"Gateway policy denied tool call: {reason}"
    if any(isinstance(item, (TimeoutError, httpx2.TimeoutException)) for item in chain):
        return "gateway_timeout", message
    for item in chain:
        if isinstance(item, httpx2.HTTPStatusError):
            status_code = item.response.status_code
            if status_code in (401, 403):
                return "gateway_auth_failed", message
            if status_code >= 500:
                return "gateway_unavailable", message
            return "gateway_error", message
    if any(
        isinstance(
            item,
            (
                httpx2.NetworkError,
                httpx2.RequestError,
                ConnectionError,
                OSError,
            ),
        )
        for item in chain
    ):
        return "gateway_unavailable", message
    lowered = str(exc).lower()
    if any(marker in lowered for marker in ("401", "unauthorized", "invalid_token")):
        return "gateway_auth_failed", message
    if "timed out" in lowered or "timeout" in lowered:
        return "gateway_timeout", message
    if any(marker in lowered for marker in ("connection", "refused", "connect")):
        return "gateway_unavailable", message
    return "gateway_error", message


def classify_tool_result(result: Any) -> tuple[str, str]:
    """Extract a stable denial/failure code from an MCP error tool result."""

    parts: list[str] = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if isinstance(text, str) and text.strip():
            parts.append(text)
    text = _sanitize_error_text("\n".join(parts).strip())
    match = _POLICY_REASON_RE.search(text)
    if match:
        reason = match.group(1)[:64]
        return reason, f"Gateway policy denied tool call: {reason}"
    return "tool_call_failed", _truncate(
        text or "MCP tool returned is_error=true", MAX_ERROR_MESSAGE_LENGTH
    )


def summarize_tool_result(payload: dict[str, Any]) -> str:
    try:
        text = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        )
    except (TypeError, ValueError):
        text = str(payload)
    return _truncate(text, RESULT_SUMMARY_MAX_CHARS)


class Worker:
    """Single-process sequential worker backed by MySQL row locks and leases."""

    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        worker_id: str | None = None,
    ) -> None:
        if settings.worker_heartbeat_interval_seconds >= settings.worker_lease_seconds:
            raise ValueError("worker heartbeat interval must be shorter than the lease")
        self.settings = settings
        self.session_factory = session_factory
        self.worker_id = worker_id or self._default_worker_id(settings)

    @staticmethod
    def _default_worker_id(settings: Settings) -> str:
        configured = settings.worker_id.strip()
        if configured:
            return configured[:64]
        hostname = re.sub(r"[^A-Za-z0-9_.-]", "-", socket.gethostname())[:32] or "host"
        return f"worker-{hostname}-{uuid.uuid4().hex[:8]}"[:64]

    async def process_next(self) -> bool:
        """Recover expired leases, claim at most one queued task, and execute it."""

        async with self.session_factory() as session, session.begin():
            await recover_expired_leases(
                session,
                max_attempts=self.settings.worker_max_attempts,
            )
        async with self.session_factory() as session, session.begin():
            task = await claim_next_task(
                session,
                worker_id=self.worker_id,
                lease_seconds=self.settings.worker_lease_seconds,
            )
        if task is None:
            return False
        logger.info(
            "worker=%s claimed task=%s attempt=%s tool=%s",
            self.worker_id,
            task.id,
            task.attempt_count,
            (task.execution_config or {}).get("tool_name"),
        )
        await self._execute_claimed(task)
        return True

    async def run_forever(self, stop_event: asyncio.Event) -> None:
        """Poll until stopped; an in-flight task is allowed to finish first."""

        logger.info("worker started worker_id=%s", self.worker_id)
        while not stop_event.is_set():
            processed = False
            try:
                processed = await self.process_next()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("worker loop error: %s", _format_exception(exc))
            if processed:
                continue
            if stop_event.is_set():
                break
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=self.settings.worker_poll_interval_seconds,
                )
        logger.info("worker stopped worker_id=%s", self.worker_id)

    async def _execute_claimed(self, task: Task) -> None:
        heartbeat = asyncio.create_task(
            self._heartbeat_loop(task.id),
            name=f"agentguard-heartbeat-{task.id}",
        )
        work = asyncio.create_task(
            self._perform_and_finalize(task),
            name=f"agentguard-task-{task.id}",
        )
        try:
            done, _ = await asyncio.wait(
                {heartbeat, work},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if work in done:
                if not work.cancelled():
                    error = work.exception()
                    if error is not None:
                        logger.error(
                            "worker=%s task=%s execution crashed: %s",
                            self.worker_id,
                            task.id,
                            _format_exception(error),
                        )
            elif heartbeat in done:
                try:
                    lease_lost = heartbeat.result()
                except Exception as exc:
                    logger.error("worker heartbeat crashed: %s", _format_exception(exc))
                    lease_lost = False
                if lease_lost:
                    logger.warning(
                        "worker=%s task=%s lost its lease; cancelling local work",
                        self.worker_id,
                        task.id,
                    )
                    work.cancel()
                await asyncio.gather(work, return_exceptions=True)
        finally:
            if not heartbeat.done():
                heartbeat.cancel()
            if not work.done():
                work.cancel()
            await asyncio.gather(heartbeat, work, return_exceptions=True)

    async def _heartbeat_loop(self, task_id: str) -> bool:
        while True:
            await asyncio.sleep(self.settings.worker_heartbeat_interval_seconds)
            try:
                async with self.session_factory() as session, session.begin():
                    renewed = await renew_lease(
                        session,
                        task_id,
                        worker_id=self.worker_id,
                        lease_seconds=self.settings.worker_lease_seconds,
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "worker=%s task=%s lease renewal failed: %s",
                    self.worker_id,
                    task_id,
                    _format_exception(exc),
                )
                continue
            if not renewed:
                return True

    async def _perform_and_finalize(self, task: Task) -> None:
        try:
            config = self._read_execution_config(task)
        except _ExecutionConfigError as exc:
            await self._persist_failure(task.id, exc.code, str(exc))
            return
        try:
            token = await self._issue_token(task)
        except TaskLeaseLostError as exc:
            logger.warning(
                "worker=%s task=%s lease lost before call: %s",
                self.worker_id,
                task.id,
                exc,
            )
            return
        except _ExecutionError as exc:
            await self._persist_failure(task.id, exc.code, str(exc))
            return
        except Exception as exc:
            code, message = classify_gateway_exception(exc)
            await self._persist_failure(task.id, code, message)
            return
        try:
            async with asyncio.timeout(self.settings.worker_execution_timeout_seconds):
                async with open_client(self.settings.gateway_url, token) as client:
                    arguments = dict(config.arguments)
                    arguments["call_id"] = build_worker_call_id(task.id)
                    result = await client.call_tool(config.tool_name, arguments)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            code, message = classify_gateway_exception(exc)
            await self._persist_failure(task.id, code, message)
            return
        if result.is_error:
            code, message = classify_tool_result(result)
            await self._persist_failure(task.id, code, message)
            return
        raw_payload = result.structured_content
        if isinstance(raw_payload, dict):
            payload = raw_payload
        else:
            payload = {"structured_content": raw_payload}
        summary = summarize_tool_result(payload)
        await self._persist_success(task.id, summary, payload)

    @staticmethod
    def _read_execution_config(task: Task) -> TaskExecutionConfig:
        raw = task.execution_config
        if not raw:
            raise _ExecutionConfigError(
                "execution_config_missing",
                "Task has no execution_config; no tool was invoked.",
            )
        try:
            return TaskExecutionConfig.model_validate(raw)
        except ValidationError as exc:
            raise _ExecutionConfigError(
                "execution_config_invalid",
                _truncate(_sanitize_error_text(str(exc)), MAX_ERROR_MESSAGE_LENGTH),
            ) from exc

    async def _issue_token(self, task: Task) -> str:
        async with self.session_factory() as session:
            user = await session.get(User, task.user_id)
            if user is None:
                raise _ExecutionError("task_owner_missing", "Task owner no longer exists.")
            try:
                token, _ = await issue_task_token(
                    session,
                    task_id=task.id,
                    user=user,
                    config=self.settings,
                )
            except LookupError as exc:
                raise _ExecutionError("task_not_found", "Task no longer exists.") from exc
            except PermissionError as exc:
                raise _ExecutionError(
                    "task_forbidden",
                    "Task owner is not permitted to issue a task token.",
                ) from exc
            except ValueError as exc:
                raise TaskLeaseLostError("task_not_active") from exc
            renewed = await renew_lease(
                session,
                task.id,
                worker_id=self.worker_id,
                lease_seconds=self.settings.worker_lease_seconds,
            )
            if not renewed:
                await session.rollback()
                raise TaskLeaseLostError("task_lease_lost")
            await session.commit()
            return token

    async def _persist_success(
        self,
        task_id: str,
        summary: str,
        payload: dict[str, Any],
    ) -> None:
        try:
            async with self.session_factory() as session, session.begin():
                await mark_completed(
                    session,
                    task_id,
                    result_summary=summary,
                    result_payload=payload,
                    worker_id=self.worker_id,
                )
        except (TaskLeaseLostError, ValueError, LookupError) as exc:
            logger.warning(
                "worker=%s task=%s could not persist completion: %s",
                self.worker_id,
                task_id,
                exc,
            )
            return
        logger.info("worker=%s completed task=%s", self.worker_id, task_id)

    async def _persist_failure(
        self,
        task_id: str,
        error_code: str,
        error_message: str,
    ) -> None:
        safe_code = (error_code or "worker_error")[:64]
        safe_message = _truncate(
            _sanitize_error_text(error_message or ""),
            MAX_ERROR_MESSAGE_LENGTH,
        )
        try:
            async with self.session_factory() as session, session.begin():
                await mark_failed(
                    session,
                    task_id,
                    error_code=safe_code,
                    error_message=safe_message,
                    worker_id=self.worker_id,
                )
        except (TaskLeaseLostError, ValueError, LookupError) as exc:
            logger.warning(
                "worker=%s task=%s could not persist failure: %s",
                self.worker_id,
                task_id,
                exc,
            )
            return
        logger.info(
            "worker=%s failed task=%s error_code=%s",
            self.worker_id,
            task_id,
            safe_code,
        )


def _format_exception(exc: BaseException) -> str:
    return _truncate(_sanitize_error_text(f"{type(exc).__name__}: {exc}"), MAX_ERROR_MESSAGE_LENGTH)
