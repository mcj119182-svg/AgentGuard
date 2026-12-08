"""M0 LangGraph interrupt/resume probe backed by MySQL checkpoints."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.checkpoint.mysql.asyncmy import AsyncMySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class ApprovalState(TypedDict, total=False):
    task_id: str
    status: str
    decision: dict[str, Any] | None
    executed: int


def _request_approval(state: ApprovalState) -> dict[str, Any]:
    decision = interrupt(
        {
            "type": "approval",
            "task_id": state["task_id"],
            "question": "Allow the M0 probe to execute?",
        }
    )
    return {
        "status": "approved" if decision.get("approved") else "rejected",
        "decision": decision,
    }


def _execute(state: ApprovalState) -> dict[str, Any]:
    return {"status": "completed", "executed": state.get("executed", 0) + 1}


def _route_after_approval(state: ApprovalState) -> str:
    return "execute" if state.get("status") == "approved" else END


def build_graph(saver: AsyncMySaver) -> Any:
    builder = StateGraph(ApprovalState)
    builder.add_node("request_approval", _request_approval)
    builder.add_node("execute", _execute)
    builder.add_edge(START, "request_approval")
    builder.add_conditional_edges(
        "request_approval",
        _route_after_approval,
        {"execute": "execute", END: END},
    )
    builder.add_edge("execute", END)
    return builder.compile(checkpointer=saver)


async def run_first_leg(saver: AsyncMySaver, task_id: str) -> dict[str, Any]:
    graph = build_graph(saver)
    config = {"configurable": {"thread_id": task_id}}
    return await graph.ainvoke(
        {"task_id": task_id, "status": "waiting_approval", "executed": 0},
        config,
    )


async def resume(
    saver: AsyncMySaver,
    task_id: str,
    *,
    approved: bool,
) -> dict[str, Any]:
    graph = build_graph(saver)
    config = {"configurable": {"thread_id": task_id}}
    return await graph.ainvoke(Command(resume={"approved": approved}), config)
