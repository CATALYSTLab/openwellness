"""``GET /api/platformInformations``: the app build gate (R1, inventory row 140).

Frame (``api/server/api/platformInformations.js``): ``auth: false``,
``PlatformInformation.find()`` over the mongoose model's
``platformInformations`` collection, no filter, projection or sort, so the
documents come in the collection's natural order. hapi serializes the array
with ``JSON.stringify`` (``to_js``). The participant apps read
``iOSBuild`` / ``androidVCode`` from it (audience mobile, D-21).

An uncaught read or render error is hapi's internal 500 and one D-12
``compat_error`` line.
"""

from __future__ import annotations

from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ...event_handlers.hapi import internal
from ..shared.deps import CompatDeps, get_compat_deps
from ..shared.errors import log_compat_error
from ..shared.js_json import JsJSONResponse, to_js
from ..shared.routing import add_hapi_route

PATH: Final = "/api/platformInformations"
COLLECTION: Final = "platformInformations"


def _list(deps: CompatDeps) -> Response:
    try:
        docs: list[dict[str, Any]] = list(deps.db[COLLECTION].find())
    except Exception as exc:
        log_compat_error(route=PATH, step="find", exc=exc)
        return internal()
    try:
        return JsJSONResponse([to_js(doc) for doc in docs])
    except Exception as exc:
        log_compat_error(route=PATH, step="render", exc=exc)
        return internal()


async def list_platform_informations(
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_list, deps)


def register(router: APIRouter) -> None:
    add_hapi_route(
        router, PATH, list_platform_informations, ["GET", "HEAD"], unauthenticated=True
    )
