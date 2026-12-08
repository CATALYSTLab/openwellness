"""Route registration with hapi's precedence and hapi's 404.

hapi matches the most specific route regardless of registration order;
Starlette takes the first full match (research Pattern 1, Pitfall 3). Compat
therefore registers literal paths before ``{param}`` paths within a group,
every group before any catch-all, and the catch-alls longest prefix first,
so ``/api/fitbits...`` reaches its own catch-all before ``/api/fitbit``'s.

A catch-all is ``<prefix>{rest:path}``: it matches the bare prefix, a
trailing slash, any sub-path and an adjacent name (``/api/studiesX``), which
is every path nginx's prefix ``location`` sends. Registered for every method
after every real route, it turns FastAPI's 307 trailing-slash redirect and
405 wrong-method answers into frame's 404 (Pitfall 4).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any, Final

from fastapi import APIRouter
from starlette.responses import Response

from ...deps.principal import ALLOW_UNAUTHENTICATED
from ...event_handlers import CATCH_ALL_METHODS
from ...event_handlers.hapi import boom

__all__ = ["CATCH_ALL_METHODS", "add_hapi_route", "catch_all_router"]

NOT_FOUND_MESSAGE: Final = "Not Found"


def add_hapi_route(
    router: APIRouter,
    path: str,
    endpoint: Callable[..., Any],
    methods: Iterable[str],
    *,
    unauthenticated: bool = False,
    name: str | None = None,
) -> None:
    """Register a frame route at its literal path, out of the OpenAPI schema.

    ``unauthenticated`` carries the per-route marker the route-walking test
    reads, for frame's ``auth: false`` routes; every other compat route
    depends on ``require_frame_session``.

    hapi answers ``HEAD`` for every ``GET`` route itself, through the same
    auth and handler; FastAPI does not, so a ``GET`` route gets ``HEAD``
    here, or a ``HEAD`` would fall through to the catch-all's 404.
    """
    method_list = list(methods)
    if "GET" in method_list and "HEAD" not in method_list:
        method_list.append("HEAD")
    router.add_api_route(
        path,
        endpoint,
        methods=method_list,
        include_in_schema=False,
        openapi_extra={ALLOW_UNAUTHENTICATED: True} if unauthenticated else None,
        name=name,
    )


async def _hapi_not_found(rest: str) -> Response:
    """hapi's 404 for a URI under a compat prefix that matches no route."""
    return boom(404, NOT_FOUND_MESSAGE)


def catch_all_router(prefixes: Iterable[str]) -> APIRouter:
    """One hapi-404 catch-all per prefix, longest prefix first.

    No auth dependency: frame answers 404 before 401 on a path it has no
    route for. Include this router after every group router.
    """
    router = APIRouter()
    for prefix in sorted(prefixes, key=len, reverse=True):
        router.add_api_route(
            prefix + "{rest:path}",
            _hapi_not_found,
            methods=list(CATCH_ALL_METHODS),
            include_in_schema=False,
            openapi_extra={ALLOW_UNAUTHENTICATED: True},
            name=f"compatNotFound:{prefix}",
        )
    return router
