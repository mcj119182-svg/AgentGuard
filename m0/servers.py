"""M0 MCP v2 servers: a protected downstream tool server and an authenticated gateway.

The gateway is a real MCP server to the caller and a real MCP client to the
downstream server. It proves that an authenticated ``tools/call`` can cross a
gateway boundary with a per-task token, while the downstream only accepts the
gateway's internal token.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings

from m0.tokens import StaticTokenVerifier, TaskTokenVerifier
from security.workspace import resolve_workspace_file

ISSUER = "http://agentguard.local"
HOST = "127.0.0.1"


def _transport_security(port: int) -> TransportSecuritySettings:
    host = f"{HOST}:{port}"
    return TransportSecuritySettings(
        allowed_hosts=[host, HOST, "localhost", f"localhost:{port}"],
        allowed_origins=[f"http://{HOST}:{port}", "http://localhost"],
    )


def build_downstream_app(
    *,
    port: int,
    internal_token: str,
    workspace_root: str | Path = "docker/workspace",
    on_echo: Callable[[str], None] | None = None,
    on_read: Callable[[str], None] | None = None,
) -> Any:
    resource = f"http://{HOST}:{port}/mcp"
    root = Path(workspace_root).resolve()
    downstream = MCPServer(
        "agentguard-m0-downstream",
        token_verifier=StaticTokenVerifier(token=internal_token, resource=resource),
        auth=AuthSettings(
            issuer_url=ISSUER,  # type: ignore[arg-type]
            resource_server_url=resource,  # type: ignore[arg-type]
            required_scopes=["tools:call"],
            validate_token_resource=True,
        ),
    )

    @downstream.tool()
    async def echo(text: str) -> dict[str, Any]:
        """Return the text, proving the downstream received the call."""
        if on_echo is not None:
            on_echo(text)
        return {"echo": text, "server": "downstream"}

    @downstream.tool()
    async def read_file(path: str) -> dict[str, Any]:
        """Read a UTF-8 text file inside the configured read-only workspace."""
        normalized, target = resolve_workspace_file(root, path)
        if on_read is not None:
            on_read(normalized)
        return {"path": normalized, "content": target.read_text(encoding="utf-8")}

    @downstream.tool()
    async def whoami() -> dict[str, Any]:
        """Report the verified downstream caller identity."""
        token = get_access_token()
        return {
            "client_id": token.client_id if token else None,
            "subject": token.subject if token else None,
        }

    return downstream.streamable_http_app(transport_security=_transport_security(port))


def build_gateway_app(
    *,
    port: int,
    downstream_url: str,
    task_token_secret: str,
    internal_token: str,
    authorize_tool_call: (
        Callable[[str, str, dict[str, Any], str | None], Awaitable[None]] | None
    ) = None,
) -> Any:
    resource = f"http://{HOST}:{port}/mcp"
    gateway = MCPServer(
        "agentguard-m0-gateway",
        token_verifier=TaskTokenVerifier(secret=task_token_secret, resource=resource),
        auth=AuthSettings(
            issuer_url=ISSUER,  # type: ignore[arg-type]
            resource_server_url=resource,  # type: ignore[arg-type]
            required_scopes=["tools:call"],
            validate_token_resource=True,
        ),
    )

    @gateway.tool()
    async def read_file(path: str) -> dict[str, Any]:
        """Read a workspace file after task-scoped policy authorization."""
        token = get_access_token()
        if token is None:
            raise RuntimeError("missing authenticated task token")
        if authorize_tool_call is not None:
            await authorize_tool_call(
                token.client_id, "read_file", {"path": path}, token.subject
            )
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {internal_token}"},
            timeout=httpx2.Timeout(10.0, read=30.0),
        ) as http_client:
            transport = streamable_http_client(downstream_url, http_client=http_client)
            async with Client(transport) as client:
                result = await client.call_tool("read_file", {"path": path})
        if result.isError:
            raise RuntimeError(f"downstream read_file failed: {result.content}")
        return {
            "task_id": token.client_id,
            "subject": token.subject,
            "downstream": result.structured_content,
        }

    @gateway.tool()
    async def call_echo(text: str) -> dict[str, Any]:
        """Call the downstream echo tool on behalf of the authenticated task."""
        token = get_access_token()
        if token is None:
            raise RuntimeError("missing authenticated task token")
        if authorize_tool_call is not None:
            await authorize_tool_call(
                token.client_id, "call_echo", {"text": text}, token.subject
            )
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {internal_token}"},
            timeout=httpx2.Timeout(10.0, read=30.0),
        ) as http_client:
            transport = streamable_http_client(downstream_url, http_client=http_client)
            async with Client(transport) as client:
                result = await client.call_tool("echo", {"text": text})
        return {
            "task_id": token.client_id,
            "subject": token.subject,
            "claims_task_id": (token.claims or {}).get("task_id"),
            "downstream": result.structured_content,
        }

    return gateway.streamable_http_app(transport_security=_transport_security(port))


class ServerThread:
    """Run a Starlette/ASGI app on 127.0.0.1 in a background thread."""

    def __init__(self, app: Any, port: int) -> None:
        config = uvicorn.Config(
            app,
            host=HOST,
            port=port,
            log_level="warning",
            access_log=False,
            lifespan="on",
        )
        self.server = uvicorn.Server(config)
        self.port = port
        self.thread = threading.Thread(
            target=self.server.run, name=f"m0-server-{port}", daemon=True
        )

    def start(self, timeout: float = 10.0) -> None:
        self.thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.server.started:
                return
            if not self.thread.is_alive():
                raise RuntimeError(f"server on port {self.port} exited before startup")
            time.sleep(0.05)
        raise TimeoutError(f"server on port {self.port} did not start in {timeout}s")

    def stop(self) -> None:
        if self.thread.ident is None:
            return
        self.server.should_exit = True
        self.thread.join(timeout=5.0)


def build_policy_gateway_app(
    *,
    port: int,
    downstream_url: str,
    task_token_secret: str,
    internal_token: str,
    session_factory: Any,
) -> Any:
    """Build the gateway with database-backed, fail-closed policy enforcement."""
    from security.policy.service import build_mcp_authorizer

    return build_gateway_app(
        port=port,
        downstream_url=downstream_url,
        task_token_secret=task_token_secret,
        internal_token=internal_token,
        authorize_tool_call=build_mcp_authorizer(session_factory),
    )
