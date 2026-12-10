"""FastAPI dependencies: DB session and API-key principal."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import api_key_matches, hash_api_key
from app.database.session import get_session_factory
from app.models.user import User


async def get_db() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    session: DbSession,
    api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> User:
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTHENTICATION_REQUIRED", "message": "X-API-Key is required"},
        )
    candidate_hash = hash_api_key(api_key, settings.hash_salt)
    result = await session.execute(select(User).where(User.api_key_hash == candidate_hash))
    user = result.scalar_one_or_none()
    if (
        user is None
        or not user.is_active
        or not api_key_matches(api_key, user.api_key_hash, settings.hash_salt)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_API_KEY", "message": "invalid API key"},
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
