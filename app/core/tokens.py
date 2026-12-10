"""Task JWT signing helpers shared by the API and MCP gateway."""

from __future__ import annotations

import time
from typing import Any

import jwt


def make_task_token(
    *,
    secret: str,
    task_id: str,
    user_id: int = 1,
    audience: str = "gateway",
    issuer: str = "agentguard-api",
    ttl_seconds: int = 900,
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": issuer,
        "aud": audience,
        "sub": str(user_id),
        "task_id": task_id,
        "scope": "tools:call",
        "iat": now,
        "exp": now + ttl_seconds,
    }
    return jwt.encode(payload, secret, algorithm="HS256")
