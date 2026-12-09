"""API router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import tasks

api_router = APIRouter()
api_router.include_router(tasks.router)
