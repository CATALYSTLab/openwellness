"""Compat routes only the participant apps call (D-20, D-21).

Demolished as one directory when the mobile half's trigger fires (D-22):
replacement apps shipped, then about 90 days of zero hits.
"""

from __future__ import annotations

from fastapi import APIRouter

from . import fitbit_gone, platform_informations

__all__ = ["build_router"]


def build_router() -> APIRouter:
    router = APIRouter()
    platform_informations.register(router)
    fitbit_gone.register(router)
    return router
