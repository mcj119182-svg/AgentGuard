"""M0 MySQL lease queue probe.

Proves the queue semantics AgentGuard will rely on in V0.1:
create -> claim (SKIP LOCKED) -> complete/fail -> expiry recovery.
This is a probe table (``m0_tasks``), not the M1 task schema.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.database.session import create_engine, create_session_factory
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

metadata = MetaData()

m0_tasks = Table(
    "m0_tasks",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("payload", JSON, nullable=False),
    Column("status", String(16), nullable=False, index=True),
    Column("worker_id", String(64), nullable=True),
    Column("lease_expires_at", DateTime(6), nullable=True),
    Column("attempts", Integer, nullable=False, default=0),
    Column("max_attempts", Integer, nullable=False, default=3),
    Column("last_error", Text, nullable=True),
    Column("created_at", DateTime(6), nullable=False),
    Column("updated_at", DateTime(6), nullable=False),
)


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class M0Queue:
    def __init__(self, url: str) -> None:
        self.engine: AsyncEngine = create_engine(url)
        self.session_factory: async_sessionmaker[AsyncSession] = create_session_factory(self.engine)

    async def create_schema(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(metadata.create_all)

    async def drop_schema(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(metadata.drop_all)

    async def close(self) -> None:
        await self.engine.dispose()

    async def enqueue(self, payload: dict[str, Any], *, max_attempts: int = 3) -> str:
        task_id = str(uuid.uuid4())
        now = utcnow()
        async with self.session_factory() as session:
            await session.execute(
                m0_tasks.insert().values(
                    id=task_id,
                    payload=payload,
                    status="queued",
                    attempts=0,
                    max_attempts=max_attempts,
                    created_at=now,
                    updated_at=now,
                )
            )
            await session.commit()
        return task_id

    async def claim(self, *, worker_id: str, lease_seconds: int = 30) -> dict[str, Any] | None:
        now = utcnow()
        async with self.session_factory() as session, session.begin():
            result = await session.execute(
                select(m0_tasks)
                .where(m0_tasks.c.status == "queued")
                .order_by(m0_tasks.c.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            row = result.mappings().one_or_none()
            if row is None:
                return None
            attempts = int(row["attempts"]) + 1
            await session.execute(
                update(m0_tasks)
                .where(m0_tasks.c.id == row["id"], m0_tasks.c.status == "queued")
                .values(
                    status="running",
                    worker_id=worker_id,
                    lease_expires_at=now + timedelta(seconds=lease_seconds),
                    attempts=attempts,
                    updated_at=now,
                )
            )
        claimed = dict(row)
        claimed.update(
            status="running",
            worker_id=worker_id,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
            attempts=attempts,
        )
        return claimed

    async def complete(self, task_id: str, *, worker_id: str) -> bool:
        now = utcnow()
        async with self.session_factory() as session:
            result = await session.execute(
                update(m0_tasks)
                .where(
                    m0_tasks.c.id == task_id,
                    m0_tasks.c.status == "running",
                    m0_tasks.c.worker_id == worker_id,
                )
                .values(
                    status="completed",
                    worker_id=None,
                    lease_expires_at=None,
                    updated_at=now,
                )
            )
            await session.commit()
        return bool(result.rowcount)

    async def fail(self, task_id: str, *, worker_id: str, error: str) -> str:
        now = utcnow()
        async with self.session_factory() as session, session.begin():
            result = await session.execute(
                select(m0_tasks).where(
                    m0_tasks.c.id == task_id,
                    m0_tasks.c.status == "running",
                    m0_tasks.c.worker_id == worker_id,
                )
            )
            row = result.mappings().one_or_none()
            if row is None:
                return "not_found"
            if int(row["attempts"]) < int(row["max_attempts"]):
                status = "queued"
                values: dict[str, Any] = {
                    "status": status,
                    "worker_id": None,
                    "lease_expires_at": None,
                    "last_error": error,
                    "updated_at": now,
                }
            else:
                status = "failed"
                values = {
                    "status": status,
                    "worker_id": None,
                    "lease_expires_at": None,
                    "last_error": error,
                    "updated_at": now,
                }
            await session.execute(update(m0_tasks).where(m0_tasks.c.id == task_id).values(**values))
        return status

    async def recover_expired(self, *, now: datetime | None = None) -> int:
        current = now or utcnow()
        async with self.session_factory() as session, session.begin():
            retryable = await session.execute(
                update(m0_tasks)
                .where(
                    m0_tasks.c.status == "running",
                    m0_tasks.c.lease_expires_at.is_not(None),
                    m0_tasks.c.lease_expires_at < current,
                    m0_tasks.c.attempts < m0_tasks.c.max_attempts,
                )
                .values(
                    status="queued",
                    worker_id=None,
                    lease_expires_at=None,
                    last_error="lease_expired",
                    updated_at=current,
                )
            )
            exhausted = await session.execute(
                update(m0_tasks)
                .where(
                    m0_tasks.c.status == "running",
                    m0_tasks.c.lease_expires_at.is_not(None),
                    m0_tasks.c.lease_expires_at < current,
                    m0_tasks.c.attempts >= m0_tasks.c.max_attempts,
                )
                .values(
                    status="failed",
                    worker_id=None,
                    lease_expires_at=None,
                    last_error="lease_expired_attempts_exhausted",
                    updated_at=current,
                )
            )
        return int((retryable.rowcount or 0) + (exhausted.rowcount or 0))

    async def get(self, task_id: str) -> dict[str, Any] | None:
        async with self.session_factory() as session:
            result = await session.execute(select(m0_tasks).where(m0_tasks.c.id == task_id))
            row = result.mappings().one_or_none()
        return dict(row) if row else None
