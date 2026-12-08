"""M0: LangGraph interrupt pauses, MySQL checkpoint survives, resume completes."""

from __future__ import annotations

import uuid

import pytest
from langgraph.checkpoint.mysql.asyncmy import AsyncMySaver
from m0.graph_demo import resume, run_first_leg


@pytest.mark.m0
@pytest.mark.integration
async def test_interrupt_and_resume_with_mysql_checkpoint(mysql_url: str) -> None:
    task_id = f"m0-graph-{uuid.uuid4()}"
    async with AsyncMySaver.from_conn_string(mysql_url) as saver:
        await saver.setup()

        first = await run_first_leg(saver, task_id)
        assert "__interrupt__" in first, first
        assert first.get("status") == "waiting_approval"
        assert first.get("executed") == 0

        # A new graph object is built inside resume(); this proves the state came
        # from MySQL, not from an in-memory graph instance.
        resumed = await resume(saver, task_id, approved=True)
        assert resumed.get("status") == "completed"
        assert resumed.get("executed") == 1


@pytest.mark.m0
@pytest.mark.integration
async def test_rejected_approval_does_not_execute(mysql_url: str) -> None:
    task_id = f"m0-graph-{uuid.uuid4()}"
    async with AsyncMySaver.from_conn_string(mysql_url) as saver:
        await saver.setup()
        first = await run_first_leg(saver, task_id)
        assert "__interrupt__" in first

        resumed = await resume(saver, task_id, approved=False)
        assert resumed.get("status") == "rejected"
        assert resumed.get("executed", 0) == 0
