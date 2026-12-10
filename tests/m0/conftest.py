"""Shared fixtures for M0 probes."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("httpx2", reason="M0 MCP tests require httpx2")
pytest.importorskip("mcp", reason="M0 MCP tests require the MCP SDK")

from app.core.config import Settings  # noqa: E402
from m0.servers import ServerThread, build_downstream_app, build_gateway_app  # noqa: E402
from m0.tokens import make_task_token  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def settings() -> Settings:
    return Settings()


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    return settings()


@pytest.fixture(scope="session")
def mysql_url(test_settings: Settings) -> str:
    url = test_settings.test_database_url
    if not url:
        pytest.skip("AGENTGUARD_TEST_DATABASE_URL is not configured")
    return url


@pytest.fixture(scope="session")
def mcp_stack(test_settings: Settings) -> Iterator[dict[str, Any]]:
    """Start downstream + gateway MCP servers on real localhost ports."""
    downstream_port = _free_port()
    gateway_port = _free_port()
    while gateway_port == downstream_port:
        gateway_port = _free_port()

    downstream_url = f"http://127.0.0.1:{downstream_port}/mcp"
    gateway_url = f"http://127.0.0.1:{gateway_port}/mcp"

    downstream = ServerThread(
        build_downstream_app(
            port=downstream_port,
            internal_token=test_settings.mcp_internal_token,
        ),
        downstream_port,
    )
    gateway = ServerThread(
        build_gateway_app(
            port=gateway_port,
            downstream_url=downstream_url,
            task_token_secret=test_settings.task_token_secret,
            internal_token=test_settings.mcp_internal_token,
        ),
        gateway_port,
    )
    try:
        downstream.start()
        gateway.start()
        yield {
            "downstream_url": downstream_url,
            "gateway_url": gateway_url,
            "internal_token": test_settings.mcp_internal_token,
            "task_secret": test_settings.task_token_secret,
        }
    finally:
        gateway.stop()
        downstream.stop()


@pytest.fixture
def task_token_factory(mcp_stack: dict[str, Any]) -> Any:
    def make(task_id: str, *, audience: str | None = None, ttl: int = 900) -> str:
        return make_task_token(
            secret=mcp_stack["task_secret"],
            task_id=task_id,
            audience=audience or mcp_stack["gateway_url"],
            ttl_seconds=ttl,
        )

    return make
