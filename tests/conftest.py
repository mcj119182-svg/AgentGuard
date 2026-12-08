"""pytest 全局夹具（骨架占位）。"""

from __future__ import annotations

import pytest


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# TODO: 测试数据库会话夹具
# TODO: httpx.AsyncClient 夹具（ASGITransport 直连 app）
# TODO: 策略 / 审批 mock 夹具
