"""The legacy Fitbit webhook routes: 410 Gone (D-10; R1, inventory rows 91-93).

Frame (``api/server/api/fitbits.js``) serves ``POST`` and ``GET
/api/fitbit/webhook-receiver`` and ``GET /api/fitbit/webhook``, all
``auth: false``: the subscriber endpoint and verification handshake of the
legacy Fitbit Web API integration. Legacy Fitbit was decommissioned on
2026-11-02 (its OAuth endpoint answers 410 since), and its data returns only
through Google Health re-consent.

ow answers each with a Boom 410 ``Gone`` and the fixed message ``Legacy
Fitbit is retired.``, with no authentication (frame's routes are ``auth:
false``). The handler takes no request body and no dependency, so it reads
and writes nothing (T-11-24): the 410 is sent before any payload is parsed.
"""

from __future__ import annotations

from typing import Final

from fastapi import APIRouter
from starlette.responses import Response

from ...event_handlers.hapi import boom
from ..shared.routing import add_hapi_route

GONE_MESSAGE: Final = "Legacy Fitbit is retired."

# (method, path) from 11-ROUTE-INVENTORY.md rows 91-93, disposition 410.
ROUTES: Final[tuple[tuple[str, str], ...]] = (
    ("GET", "/api/fitbit/webhook"),
    ("GET", "/api/fitbit/webhook-receiver"),
    ("POST", "/api/fitbit/webhook-receiver"),
)


async def fitbit_gone() -> Response:
    return boom(410, GONE_MESSAGE)


def register(router: APIRouter) -> None:
    for method, path in ROUTES:
        # hapi answers HEAD for every GET route itself.
        methods = [method, "HEAD"] if method == "GET" else [method]
        add_hapi_route(
            router,
            path,
            fitbit_gone,
            methods,
            unauthenticated=True,
            name=f"fitbitGone:{method}:{path}",
        )
