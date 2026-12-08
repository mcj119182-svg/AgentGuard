"""Real MCP v2 HTTP tests: auth, gateway proxy, and tool invocation."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx2
import jwt
import pytest
from m0.client import open_client
from m0.tokens import make_task_token


def _contains(data: Any, needle: str) -> bool:
    return needle in json.dumps(data, ensure_ascii=False, default=str)


@pytest.mark.m0
@pytest.mark.integration
async def test_gateway_without_token_is_401(mcp_stack: dict[str, Any]) -> None:
    async with httpx2.AsyncClient() as client:
        response = await client.get(mcp_stack["gateway_url"])
    assert response.status_code == 401


@pytest.mark.m0
@pytest.mark.integration
async def test_downstream_without_internal_token_is_401(mcp_stack: dict[str, Any]) -> None:
    async with httpx2.AsyncClient() as client:
        response = await client.get(mcp_stack["downstream_url"])
    assert response.status_code == 401


@pytest.mark.m0
@pytest.mark.integration
async def test_gateway_lists_tools_with_task_token(
    mcp_stack: dict[str, Any],
    task_token_factory: Any,
) -> None:
    token = task_token_factory("m0-task-001")
    async with open_client(mcp_stack["gateway_url"], token) as client:
        result = await client.list_tools()
    names = {tool.name for tool in result.tools}
    assert "call_echo" in names


@pytest.mark.m0
@pytest.mark.integration
async def test_gateway_proxies_to_downstream_with_task_identity(
    mcp_stack: dict[str, Any],
    task_token_factory: Any,
) -> None:
    token = task_token_factory("m0-task-001")
    async with open_client(mcp_stack["gateway_url"], token) as client:
        result = await client.call_tool("call_echo", {"text": "hello-m0"})
    payload = result.structured_content
    assert payload is not None
    assert _contains(payload, "hello-m0")
    assert _contains(payload, "m0-task-001")
    assert _contains(payload, "downstream")


@pytest.mark.m0
@pytest.mark.integration
async def test_downstream_accepts_only_internal_gateway_token(
    mcp_stack: dict[str, Any],
) -> None:
    async with open_client(mcp_stack["downstream_url"], mcp_stack["internal_token"]) as client:
        result = await client.call_tool("whoami", {})
    assert _contains(result.structured_content, "gateway")


@pytest.mark.m0
@pytest.mark.security
async def test_token_for_other_resource_is_rejected(mcp_stack: dict[str, Any]) -> None:
    wrong_token = make_task_token(
        secret=mcp_stack["task_secret"],
        task_id="wrong-aud",
        audience=mcp_stack["downstream_url"],
    )
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {wrong_token}"}) as client:
        response = await client.get(mcp_stack["gateway_url"])
    assert response.status_code == 401


@pytest.mark.m0
@pytest.mark.security
async def test_token_without_task_claim_is_rejected(mcp_stack: dict[str, Any]) -> None:
    now = int(time.time())
    payload = {
        "iss": "agentguard-api",
        "aud": mcp_stack["gateway_url"],
        "sub": "1",
        "scope": "tools:call",
        "iat": now,
        "exp": now + 60,
    }
    token = jwt.encode(payload, mcp_stack["task_secret"], algorithm="HS256")
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as client:
        response = await client.get(mcp_stack["gateway_url"])
    assert response.status_code == 401


@pytest.mark.m0
@pytest.mark.security
async def test_expired_token_is_rejected(mcp_stack: dict[str, Any]) -> None:
    token = make_task_token(
        secret=mcp_stack["task_secret"],
        task_id="expired-task",
        audience=mcp_stack["gateway_url"],
        ttl_seconds=-1,
    )
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as client:
        response = await client.get(mcp_stack["gateway_url"])
    assert response.status_code == 401
