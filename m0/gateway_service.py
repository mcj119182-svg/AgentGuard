"""Standalone MCP Gateway ASGI entrypoint for Docker Compose and local runs.

Run with: ``uvicorn m0.gateway_service:app --host 0.0.0.0 --port 8081``.
The existing ``build_policy_gateway_app`` factory still performs all JWT,
Policy Engine, quota, and audit enforcement; this module only wires settings.
"""

from __future__ import annotations

from urllib.parse import urlparse

from app.core.config import get_settings
from app.database.session import create_engine, create_session_factory

from m0.servers import build_policy_gateway_app


def _build_app() -> object:
    settings = get_settings()
    settings.validate_runtime()
    parsed = urlparse(settings.gateway_url)
    if parsed.scheme != "http" or not parsed.hostname or parsed.path != "/mcp":
        raise RuntimeError("AGENTGUARD_GATEWAY_URL must be an http://.../mcp URL")
    port = parsed.port or 80
    engine = create_engine(
        settings.database_url,
        echo=settings.db_echo,
        pool_size=settings.db_pool_size,
    )
    session_factory = create_session_factory(engine)
    hosts = [parsed.hostname]
    if parsed.netloc and parsed.netloc not in hosts:
        hosts.append(parsed.netloc)
    return build_policy_gateway_app(
        port=port,
        downstream_url=settings.downstream_mcp_url,
        task_token_secret=settings.task_token_secret,
        internal_token=settings.mcp_internal_token,
        session_factory=session_factory,
        resource_url=settings.gateway_url,
        allowed_hosts=hosts,
    )


app = _build_app()
