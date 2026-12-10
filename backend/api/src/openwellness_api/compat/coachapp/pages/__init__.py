"""``/api/pages``: coach pages per study (R3, 11-12).

Frame: ``api/server/api/pages.js`` and ``api/server/models/pages/`` (frame
``api`` @ ``59dc146``). ``routes`` serves ``GET /api/pages/{pageId}``;
``registry`` picks a study's controller (D-26); ``controller``,
``page_data``, ``page_view``, ``components`` and ``link`` are frame's base
classes, which the study controllers subclass.
"""

from __future__ import annotations

from fastapi import APIRouter

from ...shared.routing import add_hapi_route
from . import routes

__all__ = ["build_router"]


def build_router() -> APIRouter:
    """The pages routes. Literal page routes (11-13) go before ``{pageId}``."""
    router = APIRouter()
    add_hapi_route(router, routes.PATH, routes.get_page, ["GET"], name="compatGetPage")
    return router
