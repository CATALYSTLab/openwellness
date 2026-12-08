"""Compat code both halves use (D-21).

The frame-session dependency, the hapi/Boom helpers, the JSON serializer and
the error line, plus routes neither half owns alone (``GET /api/api``, whose
caller is an ops probe). Deleted only after both halves' demolition
triggers have fired.
"""

from __future__ import annotations

from fastapi import APIRouter

from . import welcome

__all__ = ["build_router"]


def build_router() -> APIRouter:
    router = APIRouter()
    welcome.register(router)
    return router
