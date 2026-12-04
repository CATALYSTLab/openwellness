"""Compat code both halves use (D-21).

The frame-session dependency, the hapi/Boom helpers, the JSON serializer and
the error line, plus routes with both callers (none yet). Deleted only after
both halves' demolition triggers have fired.
"""

from __future__ import annotations

from fastapi import APIRouter

__all__ = ["build_router"]


def build_router() -> APIRouter:
    return APIRouter()
