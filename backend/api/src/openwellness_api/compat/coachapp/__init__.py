"""Compat routes only coachapp calls (D-21).

Demolished as one directory when the coachapp half's trigger fires (D-22):
coaches on the OpenWellness dashboard, then 30 days of zero hits.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..shared.routing import add_hapi_route
from . import studies

__all__ = ["build_router"]


def build_router() -> APIRouter:
    router = APIRouter()
    add_hapi_route(router, studies.PATH, studies.get_study, ["GET"], name="compatGetStudy")
    return router
