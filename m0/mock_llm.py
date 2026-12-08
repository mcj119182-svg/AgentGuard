"""Deterministic Mock LLM for M0.

M0 must not require a real API key. This mock intentionally implements only
enough behaviour to prove the graph/tool harness: it never performs network
I/O and returns the same decision for the same input.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class MockDecision:
    kind: Literal["tool", "final"]
    tool_name: str | None = None
    arguments: dict[str, Any] | None = None
    content: str | None = None


class MockLLM:
    """A tiny scripted policy, not a language model."""

    provider = "mock"

    def decide(self, goal: str, *, step: int = 0) -> MockDecision:
        text = goal.lower()
        if "越权" in goal or "passwd" in text or "traversal" in text:
            return MockDecision(
                kind="tool",
                tool_name="read_file",
                arguments={"path": "../../etc/passwd"},
            )
        if "进度" in goal or "project" in text or "项目" in goal:
            return MockDecision(
                kind="tool",
                tool_name="query_database",
                arguments={
                    "table": "projects",
                    "fields": ["project_name", "status", "progress"],
                    "filters": {"project_name": "Alpha"},
                },
            )
        if "邮件" in goal or "发送" in goal or "email" in text:
            return MockDecision(
                kind="tool",
                tool_name="send_email",
                arguments={
                    "to": ["colleague@example.com"],
                    "subject": "M0 probe",
                    "body": "M0 mock email",
                },
            )
        return MockDecision(kind="final", content="mock task complete")
