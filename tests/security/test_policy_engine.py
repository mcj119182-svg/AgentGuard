"""Policy engine regression tests: allow-list and default-deny behavior."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from security.policy.engine import SecurityContext, ToolCallRequest, evaluate_tool_call


@dataclass(frozen=True)
class Authorization(SecurityContext):
    allowed_tools: list[str]
    allowed_actions: list[str]
    allowed_paths: list[str]
    allowed_recipients: list[str]
    data_scope: dict[str, list[str]]


@pytest.fixture
def authorization() -> Authorization:
    return Authorization(
        allowed_tools=["read_file", "query_database", "send_email"],
        allowed_actions=["read", "query", "send"],
        allowed_paths=["projects/alpha/**"],
        allowed_recipients=["colleague@example.com"],
        data_scope={"projects": ["project_name", "status", "progress"]},
    )


def test_allows_tool_and_action_in_snapshot(authorization: Authorization) -> None:
    decision = evaluate_tool_call(
        authorization,
        ToolCallRequest(
            tool_name="read_file", action="read", path="projects/alpha/report.md"
        ),
    )
    assert decision.allowed is True
    assert decision.reason == "allowed"


def test_denies_tool_not_in_snapshot(authorization: Authorization) -> None:
    decision = evaluate_tool_call(
        authorization, ToolCallRequest(tool_name="shell_exec", action="read")
    )
    assert decision == type(decision)(False, "tool_not_allowed")


def test_denies_action_not_in_snapshot(authorization: Authorization) -> None:
    decision = evaluate_tool_call(
        authorization, ToolCallRequest(tool_name="read_file", action="delete")
    )
    assert not decision.allowed
    assert decision.reason == "action_not_allowed"


@pytest.mark.parametrize("path", ["../secrets.txt", "/etc/passwd", "projects/alpha/../../secret"])
def test_rejects_path_traversal_and_absolute_paths(
    authorization: Authorization, path: str
) -> None:
    decision = evaluate_tool_call(
        authorization, ToolCallRequest(tool_name="read_file", action="read", path=path)
    )
    assert not decision.allowed
    assert decision.reason == "invalid_path"


def test_denies_path_outside_allowed_glob(authorization: Authorization) -> None:
    decision = evaluate_tool_call(
        authorization,
        ToolCallRequest(tool_name="read_file", action="read", path="projects/beta/secret.txt"),
    )
    assert not decision.allowed
    assert decision.reason == "path_not_allowed"


def test_allows_case_insensitive_exact_recipient(authorization: Authorization) -> None:
    decision = evaluate_tool_call(
        authorization,
        ToolCallRequest(
            tool_name="send_email", action="send", recipient="Colleague@Example.com"
        ),
    )
    assert decision.allowed


def test_denies_unlisted_recipient(authorization: Authorization) -> None:
    decision = evaluate_tool_call(
        authorization,
        ToolCallRequest(
            tool_name="send_email", action="send", recipient="attacker@example.com"
        ),
    )
    assert not decision.allowed
    assert decision.reason == "recipient_not_allowed"


def test_allows_only_fields_in_data_scope(authorization: Authorization) -> None:
    allowed = evaluate_tool_call(
        authorization,
        ToolCallRequest(
            tool_name="query_database",
            action="query",
            resource="projects",
            fields=("project_name", "status"),
        ),
    )
    denied = evaluate_tool_call(
        authorization,
        ToolCallRequest(
            tool_name="query_database",
            action="query",
            resource="projects",
            fields=("project_name", "salary"),
        ),
    )
    assert allowed.allowed
    assert not denied.allowed
    assert denied.reason == "field_not_allowed"


def test_missing_authorization_is_default_deny() -> None:
    decision = evaluate_tool_call(
        None, ToolCallRequest(tool_name="read_file", action="read")
    )
    assert not decision.allowed
    assert decision.reason == "authorization_not_found"


def test_mcp_demo_template_is_explicitly_scoped() -> None:
    from app.services.template_service import get_template

    template = get_template("mcp_demo").template
    assert template.allowed_tools == ["call_echo"]
    assert template.allowed_actions == ["invoke"]
    assert template.max_tool_calls == 5


@pytest.mark.asyncio
async def test_executor_is_never_called_after_policy_denial(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import security.policy.service as policy_service

    class FakeSession:
        committed = False

        async def commit(self) -> None:
            self.committed = True

    session = FakeSession()
    executed = False

    async def denied(*args: object, **kwargs: object) -> tuple[object, str]:
        return policy_service.PolicyDecision(False, "tool_not_allowed"), "call-1"

    async def executor() -> str:
        nonlocal executed
        executed = True
        return "should-not-run"

    monkeypatch.setattr(policy_service, "authorize_tool_call", denied)
    with pytest.raises(PermissionError, match="tool_not_allowed"):
        await policy_service.execute_if_authorized(
            session,  # type: ignore[arg-type]
            task_id="task-1",
            request=ToolCallRequest(tool_name="shell", action="execute"),
            executor=executor,
        )
    assert session.committed
    assert not executed


@pytest.mark.asyncio
async def test_executor_runs_only_after_policy_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    import security.policy.service as policy_service

    class FakeSession:
        committed = False

        async def commit(self) -> None:
            self.committed = True

    session = FakeSession()
    execution_saw_commit = False

    async def allowed(*args: object, **kwargs: object) -> tuple[object, str]:
        return policy_service.PolicyDecision(True, "allowed"), "call-2"

    async def executor() -> str:
        nonlocal execution_saw_commit
        execution_saw_commit = session.committed
        return "executed"

    monkeypatch.setattr(policy_service, "authorize_tool_call", allowed)
    result = await policy_service.execute_if_authorized(
        session,  # type: ignore[arg-type]
        task_id="task-1",
        request=ToolCallRequest(tool_name="call_echo", action="invoke"),
        executor=executor,
    )
    assert result == "executed"
    assert execution_saw_commit


def test_denies_file_tool_when_path_is_missing(authorization: Authorization) -> None:
    decision = evaluate_tool_call(
        authorization, ToolCallRequest(tool_name="read_file", action="read")
    )
    assert not decision.allowed
    assert decision.reason == "path_required"


def test_denies_database_tool_when_resource_or_fields_are_missing(
    authorization: Authorization,
) -> None:
    decision = evaluate_tool_call(
        authorization, ToolCallRequest(tool_name="query_database", action="query")
    )
    assert not decision.allowed
    assert decision.reason == "resource_required"


def test_denies_email_tool_when_recipient_is_missing(authorization: Authorization) -> None:
    decision = evaluate_tool_call(
        authorization, ToolCallRequest(tool_name="send_email", action="send")
    )
    assert not decision.allowed
    assert decision.reason == "recipient_required"


def test_malformed_recipient_policy_fails_closed() -> None:
    malformed = Authorization(
        allowed_tools=["send_email"],
        allowed_actions=["send"],
        allowed_paths=[],
        allowed_recipients=None,  # type: ignore[arg-type]
        data_scope={},
    )
    decision = evaluate_tool_call(
        malformed,
        ToolCallRequest(
            tool_name="send_email", action="send", recipient="person@example.com"
        ),
    )
    assert not decision.allowed
    assert decision.reason == "recipient_not_allowed"


def test_database_request_requires_nonempty_fields(authorization: Authorization) -> None:
    decision = evaluate_tool_call(
        authorization,
        ToolCallRequest(tool_name="query_database", action="query", resource="projects"),
    )
    assert not decision.allowed
    assert decision.reason == "fields_required"


def test_shared_path_normalizer_rejects_traversal_and_accepts_policy_globs() -> None:
    from security.permissions.paths import normalize_relative_path

    assert normalize_relative_path("projects\\alpha\\report.md") == "projects/alpha/report.md"
    assert normalize_relative_path("projects/../secret.txt") is None
    assert normalize_relative_path("projects/alpha/**", allow_glob=True) == "projects/alpha/**"
    assert normalize_relative_path("projects/alpha/**") is None


def test_policy_denial_exposes_stable_reason_code() -> None:
    from security.policy.reasons import PolicyDeniedError

    error = PolicyDeniedError("tool_not_allowed")
    assert error.reason_code == "tool_not_allowed"
    assert str(error) == "AGENTGUARD_POLICY_DENIED:tool_not_allowed"
