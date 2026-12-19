"""Standalone downstream MCP Server ASGI entrypoint for Docker Compose.

Run with: ``uvicorn m0.downstream_service:app --host 0.0.0.0 --port 8082``.
It keeps using the existing gateway-internal token verifier and workspace jail.
"""

from __future__ import annotations

from urllib.parse import urlparse

from app.core.config import get_settings

from m0.servers import build_downstream_app


def _build_app() -> object:
    settings = get_settings()
    if (
        not settings.mcp_internal_token
        or settings.mcp_internal_token.startswith("CHANGE_ME")
        or len(settings.mcp_internal_token) < 32
    ):
        raise RuntimeError("AGENTGUARD_MCP_INTERNAL_TOKEN is not configured")
    parsed = urlparse(settings.downstream_mcp_url)
    if parsed.scheme != "http" or not parsed.hostname or parsed.path != "/mcp":
        raise RuntimeError("AGENTGUARD_DOWNSTREAM_MCP_URL must be an http://.../mcp URL")
    port = parsed.port or 80
    hosts = [parsed.hostname]
    if parsed.netloc and parsed.netloc not in hosts:
        hosts.append(parsed.netloc)
    return build_downstream_app(
        port=port,
        internal_token=settings.mcp_internal_token,
        workspace_root=settings.workspace_root,
        resource_url=settings.downstream_mcp_url,
        allowed_hosts=hosts,
    )


app = _build_app()
