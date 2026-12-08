"""应用可导入性冒烟测试。"""

from __future__ import annotations


def test_app_importable() -> None:
    from app.main import app

    assert app.title == "AgentGuard"
    assert app.version == "0.1.0"
