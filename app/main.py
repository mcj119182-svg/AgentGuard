"""AgentGuard 应用入口（骨架占位）。"""

from __future__ import annotations

from fastapi import FastAPI

from app.core.config import settings

app = FastAPI(
    title="AgentGuard",
    version="0.1.0",
    debug=settings.debug,
)

# TODO: 注册路由
# from app.api.router import api_router
# app.include_router(api_router, prefix=settings.api_prefix)

# TODO: 注册中间件（请求 ID、审计、CORS）
# TODO: 注册启动/关闭生命周期钩子


def main() -> None:
    """本地开发启动入口：`python -m app.main` 或 `agentguard`。"""
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )


if __name__ == "__main__":
    main()
