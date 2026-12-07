"""Compat routes only coachapp calls (D-21).

Demolished as one directory when the coachapp half's trigger fires (D-22):
coaches on the OpenWellness dashboard, then 30 days of zero hits.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..shared.routing import add_hapi_route
from . import participants, studies, summary

__all__ = ["build_router"]


def build_router() -> APIRouter:
    router = APIRouter()
    # Literal paths before {param} paths within a group (hapi precedence).
    add_hapi_route(router, studies.LIST_PATH, studies.list_studies, ["GET"], name="compatListStudies")
    add_hapi_route(router, studies.PATH, studies.get_study, ["GET"], name="compatGetStudy")
    add_hapi_route(router, summary.PATH, summary.get_summary, ["GET"], name="compatGetSummary")
    # POST /api/participants (D-06): frame-session guarded at its router level.
    router.include_router(participants.build_frame_participants_router())
    return router
