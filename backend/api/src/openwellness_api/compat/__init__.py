"""frame's deprecated routes served by ow at their literal frame paths.

Three packages (D-21): ``coachapp`` (routes only coachapp calls), ``mobile``
(routes only the participant apps call) and ``shared`` (the frame-session
dependency, hapi helpers, and routes with both callers). Each half is
demolished as a single directory delete when its trigger fires (D-22).

Import rule (research Pitfall 9, enforced by a test in 11-04): compat may
import permanent code (``event_handlers``, ``google_health``, ``deps``,
``openwellness_core``); nothing outside compat imports compat, apart from
``main.py`` including ``build_compat_router()``. The halves never import
each other.

Routes ship dark (D-19): ``create_app()`` includes them, and the edge route
table decides when a prefix reaches them.
"""

from __future__ import annotations

from typing import Final

from fastapi import APIRouter

from . import coachapp, mobile, shared
from .shared.routing import catch_all_router

__all__ = ["CATCH_ALL_PREFIXES", "build_compat_router"]

# The edge route-table prefixes Phase 11 ports. Each gets a hapi-404
# catch-all registered after every group route, longest prefix first.
CATCH_ALL_PREFIXES: Final[tuple[str, ...]] = (
    "/api/api",
    "/api/platformInformations",
    "/api/admin-groups",
    "/api/apps",
    "/api/statuses",
    "/api/studyComponents",
    "/api/fitbit",
    "/api/summary",
    "/api/studies",
    "/api/admins",
    "/api/pages",
)


def build_compat_router() -> APIRouter:
    router = APIRouter()
    router.include_router(shared.build_router())
    router.include_router(coachapp.build_router())
    router.include_router(mobile.build_router())
    # Must stay last: every group route has to be matched before these.
    router.include_router(catch_all_router(CATCH_ALL_PREFIXES))
    return router
