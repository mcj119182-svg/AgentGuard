"""M1 API fixtures: isolated MySQL schema + seeded principals."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from app.core.config import Settings
from app.core.security import hash_api_key
from app.database.session import (
    create_engine,
    dispose_engine,
    get_session_factory,
    init_engine,
)
from app.models import Base, User

ALICE_KEY = "alice-test-key"
BOB_KEY = "bob-test-key"
ADMIN_KEY = "admin-test-key"


@pytest_asyncio.fixture
async def api_env() -> AsyncIterator[dict[str, str]]:
    settings = Settings()
    settings.hash_salt = "test-hash-salt"
    from app.core.config import settings as runtime_settings

    runtime_settings.hash_salt = settings.hash_salt
    runtime_settings.task_token_secret = "test-task-token-secret-at-least-32-bytes"
    runtime_settings.task_token_ttl_seconds = 900
    url = settings.test_database_url
    if not url:
        pytest.skip("AGENTGUARD_TEST_DATABASE_URL is not configured")

    ddl_engine = create_engine(url)
    async with ddl_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    await ddl_engine.dispose()

    await dispose_engine()
    init_engine(url)
    async with get_session_factory()() as session:
        session.add_all(
            [
                User(
                    username="alice",
                    display_name="Alice",
                    email="alice@example.com",
                    role="user",
                    api_key_hash=hash_api_key(ALICE_KEY, settings.hash_salt),
                ),
                User(
                    username="bob",
                    display_name="Bob",
                    email="bob@example.com",
                    role="user",
                    api_key_hash=hash_api_key(BOB_KEY, settings.hash_salt),
                ),
                User(
                    username="admin",
                    display_name="Admin",
                    email="admin@example.com",
                    role="admin",
                    api_key_hash=hash_api_key(ADMIN_KEY, settings.hash_salt),
                ),
            ]
        )
        await session.commit()

    yield {"alice": ALICE_KEY, "bob": BOB_KEY, "admin": ADMIN_KEY}
    await dispose_engine()
