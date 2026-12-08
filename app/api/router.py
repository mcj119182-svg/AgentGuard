"""API 路由聚合（骨架占位）。"""

from __future__ import annotations

from fastapi import APIRouter

api_router = APIRouter()

# TODO: 按领域挂载子路由
# api_router.include_router(agents.router, prefix="/agents", tags=["agents"])
# api_router.include_router(policies.router, prefix="/policies", tags=["policies"])
# api_router.include_router(audits.router, prefix="/audits", tags=["audits"])
