"""Create an AgentGuard API user and print its one-time API key."""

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
    parser.add_argument("--display-name", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", choices=("user", "admin"), default="user")
    return parser.parse_args()


async def create_user(args: argparse.Namespace) -> None:
    settings = get_settings()
    if not settings.database_url:
        raise SystemExit("AGENTGUARD_DATABASE_URL is required; configure .env first")
    if not settings.hash_salt:
        raise SystemExit("AGENTGUARD_HASH_SALT is required; configure .env first")

    raw_key = secrets.token_urlsafe(36)
    engine = create_engine(settings.database_url, echo=settings.db_echo)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            existing = await session.execute(
                select(User.id).where(
                    (User.username == args.username) | (User.email == args.email)
                )
            )
            if existing.scalar_one_or_none() is not None:
                raise SystemExit("username or email already exists")
            session.add(
                User(
                    username=args.username,
                    display_name=args.display_name,
                    email=args.email,
                    role=args.role,
                    api_key_hash=hash_api_key(raw_key, settings.hash_salt),
                    is_active=True,
                )
            )
            await session.commit()
    finally:
        await engine.dispose()

    print("User created. Copy this API key now; it cannot be retrieved later:")
    print(raw_key)


def main() -> None:
    asyncio.run(create_user(parse_args()))


if __name__ == "__main__":
    main()
