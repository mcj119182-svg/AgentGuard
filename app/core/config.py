"""Application settings.

The V0.1 baseline is MySQL 8. PostgreSQL/Redis settings from the old
scaffold are intentionally removed.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="AGENTGUARD_",
        extra="ignore",
    )

    # Runtime
    env: str = "dev"
    debug: bool = True
    log_level: str = "INFO"
    host: str = "0.0.0.0"  # noqa: S104 - container listener
    port: int = 8000
    api_prefix: str = "/api"

    # MySQL 8 (control plane). No default password: provide via .env / env.
    database_url: str = ""
    test_database_url: str = ""
    db_echo: bool = False
    db_pool_size: int = 5
    db_max_overflow: int = 5

    # MCP endpoints
    gateway_url: str = "http://127.0.0.1:8081/mcp"
    downstream_mcp_url: str = "http://127.0.0.1:8082/mcp"

    # Secrets. Empty defaults are rejected by validate_runtime().
    task_token_secret: str = Field(default="", repr=False)
    task_token_ttl_seconds: int = 900
    internal_api_token: str = Field(default="", repr=False)
    mcp_internal_token: str = Field(default="", repr=False)
    hash_salt: str = Field(default="", repr=False)

    # LLM: mock is the default; no API key is required.
    llm_provider: Literal["mock", "deepseek", "qwen"] = "mock"
    llm_api_key: str = Field(default="", repr=False)
    llm_base_url: str = ""
    llm_model: str = "deepseek-flash"

    # Filesystem sandbox root for the demo MCP server.
    workspace_root: str = "."

    # Background worker
    worker_id: str = ""
    worker_poll_interval_seconds: float = Field(default=1.0, gt=0)
    worker_lease_seconds: float = Field(default=60.0, gt=0)
    worker_heartbeat_interval_seconds: float = Field(default=15.0, gt=0)
    worker_execution_timeout_seconds: float = Field(default=45.0, gt=0)
    worker_max_attempts: int = Field(default=3, ge=1)

    # CORS (control plane)
    allowed_origins: list[str] = ["http://localhost:3000"]

    def validate_runtime(self) -> None:
        missing: list[str] = []
        if not self.database_url or "CHANGE_ME" in self.database_url:
            missing.append("database_url")
        for name in (
            "task_token_secret",
            "internal_api_token",
            "mcp_internal_token",
            "hash_salt",
        ):
            value = getattr(self, name)
            if not value or value.startswith("CHANGE_ME") or len(value) < 32:
                missing.append(name)
        if self.llm_provider != "mock" and not self.llm_api_key:
            missing.append("llm_api_key")
        if missing:
            raise ValueError("missing required settings: " + ", ".join(missing))


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
