"""M0 MCP v2 servers: a protected downstream tool server and an authenticated gateway.

The gateway is a real MCP server to the caller and a real MCP client to the
downstream server. It proves that an authenticated ``tools/call`` can cross a
gateway boundary with a per-task token, while the downstream only accepts the
gateway's internal token.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

import httpx2
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from security.policy.reasons import PolicyDeniedError
from security.workspace import resolve_workspace_file

from m0.tokens import StaticTokenVerifier, TaskTokenVerifier

ISSUER = "http://agentguard.local"
HOST = "127.0.0.1"


def _transport_security(
    port: int,
    extra_hosts: Sequence[str] = (),
) -> TransportSecuritySettings:
    host = f"{HOST}:{port}"
    allowed_hosts = [host, HOST, "localhost", f"localhost:{port}"]
    allowed_origins = [f"http://{HOST}:{port}", "http://localhost"]
    for extra in extra_hosts:
        value = extra.strip()
        if not value:
            continue
        if value not in allowed_hosts:
            allowed_hosts.append(value)
        origin = f"http://{value}"
        if origin not in allowed_origins:
            allowed_origins.append(origin)
    return TransportSecuritySettings(
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    )


def build_downstream_app(
    *,
    port: int,
    internal_token: str,
    workspace_root: str | Path = "docker/workspace",
    on_echo: Callable[[str], None] | None = None,
    on_read: Callable[[str], None] | None = None,
    resource_url: str | None = None,
    allowed_hosts: Sequence[str] = (),
) -> Any:
    resource = resource_url or f"http://{HOST}:{port}/mcp"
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

    return downstream.streamable_http_app(
        transport_security=_transport_security(port, allowed_hosts)
    )


def build_gateway_app(
    *,
    port: int,
    downstream_url: str,
    task_token_secret: str,
    internal_token: str,
    authorize_tool_call: (
        Callable[[str, str, dict[str, Any], str | None], Awaitable[None]] | None
    ) = None,
    audit_tool_call_failure: (
        Callable[[str, str, str | None, str | None, str], Awaitable[None]] | None
    ) = None,
    resource_url: str | None = None,
    allowed_hosts: Sequence[str] = (),
) -> Any:
    resource = resource_url or f"http://{HOST}:{port}/mcp"
    gateway = MCPServer(
        "agentguard-m0-gateway",
        token_verifier=TaskTokenVerifier(
            secret=task_token_secret, resource=resource, audience="gateway"
        ),
        auth=AuthSettings(
            issuer_url=ISSUER,  # type: ignore[arg-type]
            resource_server_url=resource,  # type: ignore[arg-type]
            required_scopes=["tools:call"],
            validate_token_resource=True,
        ),
    )

    async def call_downstream(
        *,
        task_id: str,
        actor_id: str | None,
        tool_name: str,
        downstream_name: str,
        arguments: dict[str, Any],
        client_call_id: str,
    ) -> Any:
        try:
            async with httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {internal_token}"},
                timeout=httpx2.Timeout(10.0, read=30.0),
            ) as http_client:
                transport = streamable_http_client(downstream_url, http_client=http_client)
                async with Client(transport) as client:
                    result = await client.call_tool(downstream_name, arguments)
            if result.is_error:
                raise RuntimeError("downstream returned an MCP tool error")
            return result.structured_content
        except Exception as exc:
            if audit_tool_call_failure is not None:
                await audit_tool_call_failure(
                    task_id, tool_name, actor_id, client_call_id, "downstream_failed"
                )
            from security.policy.reasons import PolicyDeniedError, PolicyReason

            raise PolicyDeniedError(PolicyReason.DOWNSTREAM_FAILED.value) from exc

    @gateway.tool()
    async def read_file(path: str, call_id: str) -> dict[str, Any]:
        """Read a workspace file after task-scoped policy authorization."""
        token = get_access_token()
        if token is None:
            raise RuntimeError("AGENTGUARD_AUTHENTICATION_REQUIRED")
        arguments = {"path": path, "call_id": call_id}
        try:
            if authorize_tool_call is not None:
                await authorize_tool_call(token.client_id, "read_file", arguments, token.subject)
            downstream = await call_downstream(
                task_id=token.client_id,
                actor_id=token.subject,
                tool_name="read_file",
                downstream_name="read_file",
                arguments={"path": path},
                client_call_id=call_id,
            )
        except PolicyDeniedError as exc:
            raise ToolError(str(exc)) from exc
        return {"task_id": token.client_id, "subject": token.subject, "downstream": downstream}

    @gateway.tool()
    async def call_echo(text: str, call_id: str) -> dict[str, Any]:
        """Call the downstream echo tool on behalf of the authenticated task."""
        token = get_access_token()
        if token is None:
            raise RuntimeError("AGENTGUARD_AUTHENTICATION_REQUIRED")
        try:
            if authorize_tool_call is not None:
                await authorize_tool_call(
                    token.client_id, "call_echo", {"text": text, "call_id": call_id}, token.subject
                )
            downstream = await call_downstream(
                task_id=token.client_id,
                actor_id=token.subject,
                tool_name="call_echo",
                downstream_name="echo",
                arguments={"text": text},
                client_call_id=call_id,
            )
        except PolicyDeniedError as exc:
            raise ToolError(str(exc)) from exc
        return {
            "task_id": token.client_id,
            "subject": token.subject,
            "claims_task_id": (token.claims or {}).get("task_id"),
            "downstream": downstream,
        }

    return gateway.streamable_http_app(transport_security=_transport_security(port, allowed_hosts))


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
    resource_url: str | None = None,
    allowed_hosts: Sequence[str] = (),
) -> Any:
    """Build the gateway with database-backed, fail-closed policy enforcement."""
    from security.policy.service import build_mcp_authorizer, record_tool_call_failure

    async def build_failure_auditor(
        task_id: str,
        tool_name: str,
        actor_id: str | None,
        client_call_id: str | None,
        reason_code: str,
    ) -> None:
        await record_tool_call_failure(
            session_factory,
            task_id=task_id,
            tool_name=tool_name,
            actor_id=actor_id,
            client_call_id=client_call_id,
            reason_code=reason_code,
        )

    return build_gateway_app(
        port=port,
        downstream_url=downstream_url,
        task_token_secret=task_token_secret,
        internal_token=internal_token,
        authorize_tool_call=build_mcp_authorizer(session_factory),
        audit_tool_call_failure=build_failure_auditor,
        resource_url=resource_url,
        allowed_hosts=allowed_hosts,
    )
