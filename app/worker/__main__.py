"""Run the AgentGuard background worker: ``python -m app.worker``."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal

from app.core.config import get_settings
from app.database.session import create_engine, create_session_factory
from app.worker.runner import Worker


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AgentGuard background task worker")
    parser.add_argument("--worker-id", default="", help="override AGENTGUARD_WORKER_ID")
    parser.add_argument(
        "--once",
        action="store_true",
        help="recover expired leases and process at most one queued task, then exit",
    )
    return parser.parse_args()


async def _run(args: argparse.Namespace) -> int:
    settings = get_settings()
    settings.validate_runtime()
    if args.worker_id:
        settings.worker_id = args.worker_id
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    engine = create_engine(
        settings.database_url,
        echo=settings.db_echo,
        pool_size=settings.db_pool_size,
    )
    session_factory = create_session_factory(engine)
    worker = Worker(settings, session_factory)
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_stop(*_args: object) -> None:
        loop.call_soon_threadsafe(stop_event.set)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, request_stop)
    try:
        if args.once:
            await worker.process_next()
            return 0
        await worker.run_forever(stop_event)
        return 0
    finally:
        await engine.dispose()


def main() -> None:
    raise SystemExit(asyncio.run(_run(_parse_args())))


if __name__ == "__main__":
    main()
