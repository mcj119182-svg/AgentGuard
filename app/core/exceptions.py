"""统一异常与错误响应（骨架占位）。"""

from __future__ import annotations


class AgentGuardError(Exception):
    """所有业务异常的基类。"""


class PolicyDeniedError(AgentGuardError):
    """策略拒绝。"""


class ApprovalRequiredError(AgentGuardError):
    """需要人工审批。"""


# TODO: 注册 FastAPI 异常处理器，统一输出 {code, message, detail} 结构
