"""``/api/pages``: coach pages per study (R3, 11-12) and the literal page routes (11-13).

Frame: ``api/server/api/pages.js`` and ``api/server/models/pages/`` (frame
``api`` @ ``59dc146``). ``routes`` serves ``GET /api/pages/{pageId}``,
``GET /api/pages/daily/ftmb`` and ``GET /api/pages/weeklyBreakdown/ftmb``
(over ``ftmb``); ``weekly_breakdown`` serves ``GET
/api/pages/weeklyBreakdown``; ``couch`` holds frame's Couchbase model reads;
``registry`` picks a study's controller (D-26); ``controller``,
``page_data``, ``page_view``, ``components`` and ``link`` are frame's base
classes, which the study controllers subclass.
"""

from __future__ import annotations

from fastapi import APIRouter

from ...shared.routing import add_hapi_route
from . import routes, weekly_breakdown

__all__ = ["build_router"]


def build_router() -> APIRouter:
    """The pages routes: the literal page routes (11-13) before ``{pageId}``.

    hapi picks a literal path over ``{pageId}`` whatever the order; Starlette
    takes the first match, so the literals register first (Pitfall 3).
    """
    router = APIRouter()
    add_hapi_route(router, routes.DAILY_FTMB_PATH, routes.get_daily_ftmb, ["GET"], name="compatGetDailyFtmb")
    add_hapi_route(
        router,
        routes.WEEKLY_FTMB_PATH,
        routes.get_weekly_breakdown_ftmb,
        ["GET"],
        name="compatGetWeeklyBreakdownFtmb",
    )
    add_hapi_route(
        router,
        weekly_breakdown.PATH,
        weekly_breakdown.get_weekly_breakdown,
        ["GET"],
        name="compatGetWeeklyBreakdown",
    )
    add_hapi_route(router, routes.PATH, routes.get_page, ["GET"], name="compatGetPage")
    return router
