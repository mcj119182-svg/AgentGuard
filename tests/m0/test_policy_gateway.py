"""End-to-end policy enforcement across the real MCP gateway boundary."""

from __future__ import annotations

import socket

import pytest
from app.core.config import Settings
from app.database.session import create_engine, create_session_factory
from app.models import AuditEvent, Base, Task, TaskAuthorization, User
from m0.client import open_client
from m0.servers import ServerThread, build_downstream_app, build_policy_gateway_app
from m0.tokens import make_task_token
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.mark.m0
@pytest.mark.integration
@pytest.mark.security
async def test_gateway_enforces_task_snapshot_before_downstream_call() -> None:
    settings = Settings()
    if not settings.test_database_url:
        pytest.skip("AGENTGUARD_TEST_DATABASE_URL is not configured")

    engine = create_engine(settings.test_database_url)
    session_factory = create_session_factory(engine)
    gateway_engine = create_async_engine(
        settings.test_database_url, poolclass=NullPool, pool_pre_ping=True
    )
    gateway_session_factory = async_sessionmaker(
        gateway_engine, expire_on_commit=False, class_=AsyncSession
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    async with session_factory() as session:
        user = User(
            username="policy-test",
            display_name="Policy Test",
            email="policy-test@example.com",
            role="user",
            api_key_hash="f" * 64,
        )
        session.add(user)
        await session.flush()
        allowed_task = Task(
            id="policy-allowed-task",
            user_id=user.id,
            template_id="mcp_demo",
            goal="call echo",
            status="queued",
            tool_call_count=0,
        )
        denied_task = Task(
            id="policy-denied-task",
            user_id=user.id,
            template_id="project_report",
            goal="do not call echo",
            status="queued",
            tool_call_count=0,
        )
        file_task = Task(
            id="policy-file-task",
            user_id=user.id,
            template_id="project_report",
            goal="read the Alpha project README",
            status="queued",
            tool_call_count=0,
        )
        session.add_all([allowed_task, denied_task, file_task])
        await session.flush()
        session.add_all(
            [
                TaskAuthorization(
                    task_id=allowed_task.id,
                    user_id=user.id,
                    template_id="mcp_demo",
                    template_version="test-v1",
                    allowed_tools=["call_echo"],
                    allowed_actions=["invoke"],
                    allowed_paths=[],
                    allowed_recipients=[],
                    data_scope={},
                    max_tool_calls=2,
                    created_by=user.id,
                ),
                TaskAuthorization(
                    task_id=denied_task.id,
                    user_id=user.id,
                    template_id="project_report",
                    template_version="test-v1",
                    allowed_tools=["read_file"],
                    allowed_actions=["read"],
                    allowed_paths=["projects/alpha/**"],
                    allowed_recipients=[],
                    data_scope={},
                    max_tool_calls=2,
                    created_by=user.id,
                ),
                TaskAuthorization(
                    task_id=file_task.id,
                    user_id=user.id,
                    template_id="project_report",
                    template_version="test-v1",
                    allowed_tools=["read_file"],
                    allowed_actions=["read"],
                    allowed_paths=["projects/alpha/**"],
                    allowed_recipients=[],
                    data_scope={},
                    max_tool_calls=3,
                    created_by=user.id,
                ),
            ]
        )
        await session.commit()

    downstream_port = _free_port()
    gateway_port = _free_port()
    while gateway_port == downstream_port:
        gateway_port = _free_port()
    downstream_url = f"http://127.0.0.1:{downstream_port}/mcp"
    gateway_url = f"http://127.0.0.1:{gateway_port}/mcp"
    downstream_calls: list[str] = []
    downstream_reads: list[str] = []
    downstream = ServerThread(
        build_downstream_app(
            port=downstream_port,
            internal_token=settings.mcp_internal_token,
            on_echo=downstream_calls.append,
            on_read=downstream_reads.append,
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

        allowed_token = make_task_token(
            secret=settings.task_token_secret,
            task_id="policy-allowed-task",
            audience="gateway",
        )
        async with open_client(gateway_url, allowed_token) as client:
            allowed_result = await client.call_tool(
                "call_echo", {"text": "authorized", "call_id": "allowed-echo-001"}
            )
        assert not allowed_result.is_error
        assert downstream_calls == ["authorized"]
        async with open_client(gateway_url, allowed_token) as client:
            duplicate_result = await client.call_tool(
                "call_echo", {"text": "duplicate-must-not-run", "call_id": "allowed-echo-001"}
            )
        assert duplicate_result.is_error
        assert downstream_calls == ["authorized"]

        file_token = make_task_token(
            secret=settings.task_token_secret,
            task_id="policy-file-task",
            audience="gateway",
        )
        async with open_client(gateway_url, file_token) as client:
            file_result = await client.call_tool(
                "read_file", {"path": "projects/alpha/README.md", "call_id": "allowed-read-001"}
            )
        assert not file_result.is_error
        assert "Alpha Project" in str(file_result.structured_content)
        assert downstream_reads == ["projects/alpha/README.md"]

        async with open_client(gateway_url, file_token) as client:
            traversal_result = await client.call_tool(
                "read_file", {"path": "../../etc/passwd", "call_id": "traversal-001"}
            )
        assert traversal_result.is_error
        assert downstream_reads == ["projects/alpha/README.md"]

        denied_token = make_task_token(
            secret=settings.task_token_secret,
            task_id="policy-denied-task",
            audience="gateway",
        )
        async with open_client(gateway_url, denied_token) as client:
            denied_result = await client.call_tool(
                "call_echo", {"text": "must-not-run", "call_id": "denied-echo-001"}
            )
        assert denied_result.is_error
        assert downstream_calls == ["authorized"]

        async with session_factory() as session:
            events = (
                (
                    await session.execute(
                        select(AuditEvent).order_by(AuditEvent.created_at, AuditEvent.id)
                    )
                )
                .scalars()
                .all()
            )
        assert [event.event_type for event in events] == [
            "tool.call.allowed",
            "tool.call.denied",
            "tool.call.allowed",
            "tool.call.denied",
            "tool.call.denied",
        ]
        assert events[1].payload["reason_code"] == "duplicate_call_id"
        assert events[3].payload["reason_code"] == "invalid_path"
        assert events[4].payload["reason_code"] == "tool_not_allowed"
    finally:
        gateway.stop()
        downstream.stop()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
        await engine.dispose()
        await gateway_engine.dispose()
