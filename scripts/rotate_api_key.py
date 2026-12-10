"""Rotate an existing user's API key and print the new one-time secret."""

from __future__ import annotations

import argparse
import asyncio
import secrets

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_api_key
from app.database.session import create_engine, create_session_factory
from app.models.user import User


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True)
    return parser.parse_args()


async def rotate_api_key(username: str) -> None:
    settings = get_settings()
    if not settings.database_url:
        raise SystemExit("AGENTGUARD_DATABASE_URL is required; configure .env first")
    if not settings.hash_salt or settings.hash_salt.startswith("CHANGE_ME"):
        raise SystemExit("AGENTGUARD_HASH_SALT must be a generated secret in .env")

    raw_key = secrets.token_urlsafe(36)
    engine = create_engine(settings.database_url, echo=settings.db_echo)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            result = await session.execute(select(User).where(User.username == username))
            user = result.scalar_one_or_none()
            if user is None:
                raise SystemExit(f"User '{username}' not found")
            user.api_key_hash = hash_api_key(raw_key, settings.hash_salt)
            await session.commit()
    finally:
        await engine.dispose()

    print("API key rotated. Copy this one-time key now:")
    print(raw_key)


def main() -> None:
    asyncio.run(rotate_api_key(parse_args().username))


if __name__ == "__main__":
    main()
