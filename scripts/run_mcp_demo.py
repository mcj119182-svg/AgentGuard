"""Create a demo task and run one policy-protected MCP tool call end to end."""

from __future__ import annotations

import argparse
import asyncio
import json
from urllib.parse import urlparse

from app.core.config import get_settings
from app.database.session import create_engine, create_session_factory
from app.models.audit import AuditEvent
from app.models.user import User
from app.services.task_service import create_task, mark_running
from app.services.token_service import issue_task_token
from m0.client import open_client
from m0.servers import ServerThread, build_downstream_app, build_policy_gateway_app
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", default="demo")
    return parser.parse_args()


def _port(url: str) -> int:
    parsed = urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise SystemExit("The local demo requires HTTP gateway/downstream URLs on localhost")
    if parsed.path != "/mcp":
        raise SystemExit("MCP URLs must end with /mcp")
    return parsed.port or 80


async def run_demo(username: str) -> None:
    settings = get_settings()
    settings.validate_runtime()
    gateway_port = _port(settings.gateway_url)
    downstream_port = _port(settings.downstream_mcp_url)
    if gateway_port == downstream_port:
        raise SystemExit("Gateway and downstream MCP ports must be different")

    engine = create_engine(settings.database_url, echo=settings.db_echo)
    session_factory = create_session_factory(engine)
    # The gateway runs in its own thread and event loop. A pooled asyncmy
    # connection created in the main loop cannot be reused there ("Future
    # attached to a different loop"), so give the gateway a NullPool engine.
    gateway_engine = create_async_engine(
        settings.database_url, poolclass=NullPool, pool_pre_ping=True
    )
    gateway_session_factory = async_sessionmaker(
        gateway_engine, expire_on_commit=False, class_=AsyncSession
    )
    downstream: ServerThread | None = None
    gateway: ServerThread | None = None
    try:
        async with session_factory() as session:
            user = (
                await session.execute(select(User).where(User.username == username))
            ).scalar_one_or_none()
            if user is None:
                raise SystemExit(f"User '{username}' not found. Run scripts.create_user first.")
            task = await create_task(
                session,
                user=user,
                goal="Read the permitted Alpha project README",
                template_id="project_report",
            )
            task_id = task.id
            # The standalone demo owns this task directly. Marking it running
            # (without a lease) keeps a background worker from claiming it
            # while the demo drives the Gateway itself.
            await mark_running(session, task_id, worker_id="mcp-demo-script")
            token, _ = await issue_task_token(session, task_id=task_id, user=user, config=settings)
            await session.commit()
        downstream = ServerThread(
            build_downstream_app(
                port=downstream_port,
                internal_token=settings.mcp_internal_token,
                workspace_root=settings.workspace_root,
            ),
            downstream_port,
        )
        gateway = ServerThread(
            build_policy_gateway_app(
                port=gateway_port,
                downstream_url=settings.downstream_mcp_url,
                task_token_secret=settings.task_token_secret,
                internal_token=settings.mcp_internal_token,
                session_factory=gateway_session_factory,
            ),
            gateway_port,
        )
        downstream.start()
        gateway.start()

        async with open_client(settings.gateway_url, token) as client:
            result = await client.call_tool(
                "read_file", {"path": "projects/alpha/README.md", "call_id": "demo-read-001"}
            )
        if result.is_error:
            raise RuntimeError(f"Gateway denied or failed the demo call: {result.content}")

        async with session_factory() as session:
            events = (
                (
                    await session.execute(
                        select(AuditEvent)
                        .where(AuditEvent.task_id == task_id)
                        .order_by(AuditEvent.id)
                    )
                )
                .scalars()
                .all()
            )

        output = {
            "task_id": task_id,
            "template_id": "project_report",
            "tool": "read_file",
            "result": result.structured_content,
            "audit_events": [
                {"event_type": event.event_type, "payload": event.payload} for event in events
            ],
        }
        print(json.dumps(output, ensure_ascii=False, indent=2, default=str))
    finally:
        if gateway is not None:
            gateway.stop()
        if downstream is not None:
            downstream.stop()
        await engine.dispose()
        await gateway_engine.dispose()


def main() -> None:
    args = parse_args()
    asyncio.run(run_demo(args.username))


if __name__ == "__main__":
    main()
