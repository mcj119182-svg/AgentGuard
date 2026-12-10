"""M1 task API tests."""

from __future__ import annotations

import httpx
import pytest
from app.database.session import get_session_factory
from app.main import app
from app.models import AuditEvent, Task, TaskAuthorization
from sqlalchemy import select


def _headers(key: str) -> dict[str, str]:
    return {"X-API-Key": key}


@pytest.mark.m1
@pytest.mark.integration
async def test_create_task_persists_authorization_and_audit(
    api_env: dict[str, str],
) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tasks",
            headers=_headers(api_env["alice"]),
            json={"goal": "read Alpha and send report", "template_id": "project_report"},
        )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["template_id"] == "project_report"

    async with get_session_factory()() as session:
        task = (await session.execute(select(Task).where(Task.id == body["id"]))).scalar_one()
        authorization = (
            await session.execute(
                select(TaskAuthorization).where(TaskAuthorization.task_id == task.id)
            )
        ).scalar_one()
        events = (
            (await session.execute(select(AuditEvent).where(AuditEvent.task_id == task.id)))
            .scalars()
            .all()
        )

    assert authorization.allowed_tools == ["read_file", "query_database", "send_email"]
    assert authorization.allowed_paths == ["projects/alpha/**"]
    assert authorization.allowed_recipients == ["colleague@example.com"]
    assert authorization.max_tool_calls == 8
    assert any(event.event_type == "task.created" for event in events)


@pytest.mark.m1
@pytest.mark.integration
async def test_get_task_and_owner_isolation(api_env: dict[str, str]) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/v1/tasks",
            headers=_headers(api_env["alice"]),
            json={"goal": "alpha", "template_id": "project_report"},
        )
        task_id = created.json()["id"]

        owner = await client.get(f"/api/v1/tasks/{task_id}", headers=_headers(api_env["alice"]))
        other = await client.get(f"/api/v1/tasks/{task_id}", headers=_headers(api_env["bob"]))
        admin = await client.get(f"/api/v1/tasks/{task_id}", headers=_headers(api_env["admin"]))

    assert owner.status_code == 200
    assert owner.json()["authorization"]["allowed_tools"] == [
        "read_file",
        "query_database",
        "send_email",
    ]
    assert other.status_code == 403
    assert admin.status_code == 200


@pytest.mark.m1
@pytest.mark.security
async def test_missing_api_key_is_401(api_env: dict[str, str]) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tasks",
            json={"goal": "x", "template_id": "project_report"},
        )
    assert response.status_code == 401


@pytest.mark.m1
@pytest.mark.security
async def test_client_cannot_submit_authorization(api_env: dict[str, str]) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tasks",
            headers=_headers(api_env["alice"]),
            json={
                "goal": "x",
                "template_id": "project_report",
                "allowed_tools": ["read_file"],
            },
        )
    assert response.status_code == 422


@pytest.mark.m1
@pytest.mark.security
async def test_unknown_template_is_404(api_env: dict[str, str]) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tasks",
            headers=_headers(api_env["alice"]),
            json={"goal": "x", "template_id": "does-not-exist"},
        )
    assert response.status_code == 404


@pytest.mark.m1
@pytest.mark.integration
async def test_task_token_and_audit_endpoints_enforce_owner_and_gateway_audience(
    api_env: dict[str, str],
) -> None:
    import jwt
    from app.core.config import settings

    settings.task_token_secret = "test-task-token-secret-at-least-32-bytes"
    settings.task_token_ttl_seconds = 900
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/v1/tasks",
            headers=_headers(api_env["alice"]),
            json={"goal": "audit me", "template_id": "mcp_demo"},
        )
        task_id = created.json()["id"]
        token_response = await client.get(
            f"/api/v1/tasks/{task_id}/token", headers=_headers(api_env["alice"])
        )
        audit_response = await client.get(
            f"/api/v1/tasks/{task_id}/audit", headers=_headers(api_env["alice"])
        )
        forbidden = await client.get(
            f"/api/v1/tasks/{task_id}/audit", headers=_headers(api_env["bob"])
        )

    assert token_response.status_code == 200
    token_body = token_response.json()
    claims = jwt.decode(
        token_body["access_token"],
        settings.task_token_secret,
        algorithms=["HS256"],
        audience="gateway",
    )
    assert claims["task_id"] == task_id
    assert token_body["expires_in"] == 900
    assert audit_response.status_code == 200
    assert audit_response.json()[0]["event_type"] == "task.created"
    assert forbidden.status_code == 403


@pytest.mark.m1
@pytest.mark.integration
async def test_cors_preflight_uses_configured_origins(api_env: dict[str, str]) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/api/v1/tasks",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-api-key,content-type",
            },
        )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
