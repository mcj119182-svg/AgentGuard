"""M0 token helpers.

These are deliberately small: they prove that a task-scoped JWT can be
verified by an MCP v2 ``TokenVerifier`` and that a downstream server only
accepts the gateway's internal token.
"""

from __future__ import annotations

import hmac

import jwt
from app.core.tokens import make_task_token as make_task_token
from mcp.server.auth.provider import AccessToken, TokenVerifier


class TaskTokenVerifier(TokenVerifier):
    """Verify a task-scoped JWT and expose its claims to tool handlers."""

    def __init__(
        self,
        *,
        secret: str,
        resource: str,
        audience: str = "gateway",
        issuer: str = "agentguard-api",
    ) -> None:
        self._secret = secret
        self._resource = resource
        self._audience = audience
        self._issuer = issuer

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            payload = jwt.decode(
                token,
                self._secret,
                algorithms=["HS256"],
                audience=self._audience,
                issuer=self._issuer,
            )
        except jwt.PyJWTError:
            return None
        task_id = payload.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            return None
        return AccessToken(
            token=token,
            client_id=task_id,
            scopes=str(payload.get("scope", "")).split(),
            subject=str(payload.get("sub", "")),
            expires_at=payload.get("exp"),
            resource=self._resource,
            claims=payload,
        )


class StaticTokenVerifier(TokenVerifier):
    """Internal service token for gateway -> downstream MCP server."""

    def __init__(self, *, token: str, resource: str, client_id: str = "gateway") -> None:
        self._token = token
        self._resource = resource
        self._client_id = client_id

    async def verify_token(self, token: str) -> AccessToken | None:
        if not hmac.compare_digest(token, self._token):
            return None
        return AccessToken(
            token=token,
            client_id=self._client_id,
            scopes=["tools:call"],
            resource=self._resource,
            subject="service",
            claims={"role": "gateway"},
        )
