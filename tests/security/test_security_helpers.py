from __future__ import annotations

import pytest
from app.core.config import Settings
from app.core.security import api_key_matches, hash_api_key


def test_api_key_hash_uses_salt_and_constant_time_match_helper() -> None:
    first = hash_api_key("secret-api-key", "salt-one")
    second = hash_api_key("secret-api-key", "salt-two")
    assert first != second
    assert api_key_matches("secret-api-key", first, "salt-one")
    assert not api_key_matches("wrong-key", first, "salt-one")


def test_runtime_validation_rejects_missing_secrets() -> None:
    settings = Settings(
        _env_file=None,
        database_url="",
        task_token_secret="",
        internal_api_token="",
        mcp_internal_token="",
        hash_salt="",
    )
    with pytest.raises(ValueError, match="database_url"):
        settings.validate_runtime()


def test_runtime_validation_accepts_mock_without_llm_api_key() -> None:
    settings = Settings(
        _env_file=None,
        database_url="mysql+asyncmy://u:p@localhost/db",
        task_token_secret="a" * 32,
        internal_api_token="b" * 32,
        mcp_internal_token="c" * 32,
        hash_salt="d" * 32,
        llm_provider="mock",
    )
    settings.validate_runtime()


def test_audit_and_task_models_reflect_idempotency_and_single_quota_source() -> None:
    from app.models.audit import AuditEvent
    from app.models.task import Task, TaskAuthorization

    assert "max_tool_calls" not in Task.__table__.columns
    assert "max_tool_calls" in TaskAuthorization.__table__.columns
    constraints = list(AuditEvent.__table__.constraints)
    assert any(
        getattr(constraint, "name", None) == "uq_audit_task_client_call"
        for constraint in constraints
    )


@pytest.mark.asyncio
async def test_lifespan_fails_before_startup_when_runtime_secrets_are_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.main as main_module

    def fail_validation(_self: Settings) -> None:
        raise ValueError("missing required settings: task_token_secret")

    monkeypatch.setattr(Settings, "validate_runtime", fail_validation)
    with pytest.raises(ValueError, match="missing required settings"):
        async with main_module.lifespan(main_module.app):
            pytest.fail("application should not start")


def test_cors_middleware_is_attached_to_fastapi_app() -> None:
    from app.main import app
    from fastapi.middleware.cors import CORSMiddleware

    cors = [middleware for middleware in app.user_middleware if middleware.cls is CORSMiddleware]
    assert len(cors) == 1
    assert cors[0].kwargs["allow_origins"] == ["http://localhost:3000"]


@pytest.mark.asyncio
async def test_task_token_service_issues_gateway_audience_and_configured_ttl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    import jwt
    from app.services import token_service
    from app.services.token_service import issue_task_token

    task = SimpleNamespace(id="task-token-1", user_id=42, status="queued")

    async def fake_get_task(_session: object, _task_id: str) -> object:
        return task

    monkeypatch.setattr(token_service, "get_task", fake_get_task)
    config = Settings(
        _env_file=None,
        task_token_secret="test-secret-long-enough-for-signing",
        task_token_ttl_seconds=321,
    )
    user = SimpleNamespace(id=42, role="user")
    token, ttl = await issue_task_token(
        object(),
        task_id="task-token-1",
        user=user,
        config=config,  # type: ignore[arg-type]
    )
    claims = jwt.decode(token, config.task_token_secret, algorithms=["HS256"], audience="gateway")
    assert claims["task_id"] == "task-token-1"
    assert claims["sub"] == "42"
    assert ttl == 321


def test_runtime_validation_rejects_example_placeholders() -> None:
    settings = Settings(
        _env_file=None,
        database_url="mysql+asyncmy://u:p@localhost/db",
        task_token_secret="CHANGE_ME_64_HEX",
        internal_api_token="b" * 32,
        mcp_internal_token="c" * 32,
        hash_salt="d" * 32,
    )
    with pytest.raises(ValueError, match="task_token_secret"):
        settings.validate_runtime()
