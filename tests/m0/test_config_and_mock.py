"""M0 configuration and Mock LLM probes (no external API key)."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.config import Settings
from m0.mock_llm import MockLLM


@pytest.mark.m0
@pytest.mark.unit
def test_defaults_are_mysql_and_mock() -> None:
    settings = Settings(_env_file=None, database_url="", llm_provider="mock", llm_api_key="")
    assert settings.llm_provider == "mock"
    assert settings.llm_api_key == ""
    assert "redis" not in Settings.model_fields
    assert Settings.model_fields["database_url"].default == ""  # no password in code


@pytest.mark.m0
@pytest.mark.unit
def test_runtime_validation_requires_secrets() -> None:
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


@pytest.mark.m0
@pytest.mark.unit
def test_mock_llm_is_deterministic_without_api_key() -> None:
    mock = MockLLM()
    first = mock.decide("请查询项目进度", step=0)
    second = mock.decide("请查询项目进度", step=1)
    assert first == second
    assert first.kind == "tool"
    assert first.tool_name == "query_database"
    assert mock.decide("直接结束").kind == "final"


@pytest.mark.m0
@pytest.mark.unit
def test_old_postgres_redis_baseline_is_gone() -> None:
    requirements = Path("requirements.txt").read_text(encoding="utf-8").lower()
    compose = Path("docker-compose.yml").read_text(encoding="utf-8").lower()
    assert "asyncpg" not in requirements
    assert "redis" not in requirements
    assert "postgres" not in compose
    assert "mysql:8.0" in compose
