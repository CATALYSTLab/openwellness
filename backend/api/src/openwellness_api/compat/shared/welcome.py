"""``GET /api/api``: frame's API welcome (R1, inventory row 27).

Frame (``api/server/api/main.js``): ``GET /api`` under the ``/api`` prefix,
``auth: false``, answering ``{"message": "Welcome to the API."}``. hapi
ignores any ``Authorization`` header on an ``auth: false`` route, and
answers ``HEAD`` for a GET route itself.

It lives in ``shared`` (D-21) because its permanent caller is an ops probe
(``scripts/smoke_edge.sh`` and frame's container health check), not a
client of either half.
"""

from __future__ import annotations

from typing import Final

from fastapi import APIRouter
from starlette.responses import Response

from .js_json import JsJSONResponse
from .routing import add_hapi_route

PATH: Final = "/api/api"
WELCOME: Final = "Welcome to the API."


async def get_welcome() -> Response:
    return JsJSONResponse({"message": WELCOME})


def register(router: APIRouter) -> None:
    add_hapi_route(router, PATH, get_welcome, ["GET", "HEAD"], unauthenticated=True)
