"""Shared fixtures for real MySQL + real MCP worker integration tests."""

from __future__ import annotations

import socket
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from app.core.config import Settings
from app.database.session import create_engine, create_session_factory
from app.models import AuditEvent, Base, Task, User
from app.services.task_service import create_task, get_task
from app.worker import Worker
from m0.servers import ServerThread, build_downstream_app, build_policy_gateway_app
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

WORKSPACE_ROOT = Path(__file__).resolve().parents[2] / "docker" / "workspace"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest_asyncio.fixture
async def db_env() -> AsyncIterator[dict[str, Any]]:
    settings = Settings()
    url = settings.test_database_url
    if not url:
        pytest.skip("AGENTGUARD_TEST_DATABASE_URL is not configured")
    ddl_engine = create_engine(url)
    async with ddl_engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    await ddl_engine.dispose()

    engine = create_engine(url)
    session_factory = create_session_factory(engine)
    async with session_factory() as session:
        user = User(
            username="worker-user",
            display_name="Worker User",
            email="worker-user@example.com",
            role="user",
            api_key_hash="a" * 64,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        user_id = user.id
    env: dict[str, Any] = {
        "settings": settings,
        "engine": engine,
        "session_factory": session_factory,
        "user": user,
        "user_id": user_id,
    }
    try:
        yield env
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def live_mcp(db_env: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    settings: Settings = db_env["settings"]
    downstream_port = free_port()
    gateway_port = free_port()
    while gateway_port == downstream_port:
        gateway_port = free_port()
    downstream_url = f"http://127.0.0.1:{downstream_port}/mcp"
    gateway_url = f"http://127.0.0.1:{gateway_port}/mcp"
    hooks: dict[str, Any] = {
        "echo_calls": [],
        "read_calls": [],
        "echo_gate": None,
    }

    def on_echo(text: str) -> None:
        hooks["echo_calls"].append(text)
        gate = hooks.get("echo_gate")
        if gate is not None:
            gate["entered"].set()
            gate["release"].wait(timeout=10)

    def on_read(path: str) -> None:
        hooks["read_calls"].append(path)

    gateway_engine = create_async_engine(
        settings.test_database_url,
        poolclass=NullPool,
        pool_pre_ping=True,
    )
    gateway_session_factory = async_sessionmaker(
        gateway_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )
    downstream = ServerThread(
        build_downstream_app(
            port=downstream_port,
            internal_token=settings.mcp_internal_token,
            workspace_root=WORKSPACE_ROOT,
            on_echo=on_echo,
            on_read=on_read,
        ),
        downstream_port,
    )
    gateway = ServerThread(
        build_policy_gateway_app(
            port=gateway_port,
            downstream_url=downstream_url,
            task_token_secret=settings.task_token_secret,
            internal_token=settings.mcp_internal_token,
            session_factory=gateway_session_factory,
        ),
        gateway_port,
    )
    try:
        downstream.start()
        gateway.start()
        db_env["settings"] = settings.model_copy(update={"gateway_url": gateway_url})
        yield {
            "gateway_url": gateway_url,
            "downstream_url": downstream_url,
            "hooks": hooks,
        }
    finally:
        gateway.stop()
        downstream.stop()
        await gateway_engine.dispose()


@pytest.fixture
def worker_factory(
    db_env: dict[str, Any],
) -> Callable[..., Worker]:
    def _make(worker_id: str, **overrides: Any) -> Worker:
        settings = db_env["settings"].model_copy(update=overrides)
        return Worker(settings, db_env["session_factory"], worker_id=worker_id)

    return _make


@pytest_asyncio.fixture
async def create_worker_task(
    db_env: dict[str, Any],
) -> Callable[..., Any]:
    async def _create(
        goal: str,
        *,
        template_id: str = "mcp_demo",
        execution_config: Any = None,
    ) -> str:
        async with db_env["session_factory"]() as session, session.begin():
            task = await create_task(
                session,
                user=db_env["user"],
                goal=goal,
                template_id=template_id,
                execution_config=execution_config,
            )
            return task.id

    return _create


@pytest.fixture
def fetch_task(db_env: dict[str, Any]) -> Callable[..., Any]:
    async def _fetch(task_id: str) -> Task | None:
        async with db_env["session_factory"]() as session:
            return await get_task(session, task_id)

    return _fetch


@pytest.fixture
def fetch_audit(db_env: dict[str, Any]) -> Callable[..., Any]:
    async def _fetch(task_id: str) -> list[AuditEvent]:
        async with db_env["session_factory"]() as session:
            result = await session.execute(
                select(AuditEvent)
                .where(AuditEvent.task_id == task_id)
                .order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc())
            )
            return list(result.scalars().all())

    return _fetch


@pytest.fixture
def unused_gateway_url() -> str:
    return f"http://127.0.0.1:{free_port()}/mcp"
