"""``GET /api/apps/{id}`` (R2, inventory row 31; a sweep row).

Frame: ``api/server/api/apps.js``: ``auth: {strategy: 'simple', scope:
'admin'}``, ``pre: [Preware.requireAdminGroup('root')]``, then
``App.findById(id)`` (``Mongodb.ObjectID`` cast: hapi's 500 for an id it
refuses) or ``Boom.notFound('Document not found.')``. ``new App(doc)``
validates against ``models/app.js``'s closed schema.
"""

from __future__ import annotations

from typing import Annotated, Final

from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ..shared.deps import CompatDeps, get_compat_deps
from ..shared.frame_session import FrameCredentials, frame_scope, require_admin_group
from ..shared.ids import frame_object_id
from ..shared.joi import Schema, j_date, j_object, j_string
from ..shared.model_reads import find_by_id_reply

PATH: Final = "/api/apps/{id}"
APPS: Final = "apps"


def _nullable_string() -> Schema:
    return j_string().allow(None, "")


# api/server/models/app.js, Joi.object().keys({...}): closed.
APP_SCHEMA: Final = j_object(
    {
        "_id": j_object(),
        "androidPackageName": _nullable_string(),
        "appStoreId": _nullable_string(),
        "iosBundleId": _nullable_string(),
        "name": j_string(),
        "oneSignalAppId": _nullable_string(),
        "timeCreated": j_date(),
    }
)


def _find(deps: CompatDeps, raw_id: str) -> Response:
    return find_by_id_reply(
        deps,
        route=PATH,
        collection=APPS,
        raw_id=raw_id,
        cast=frame_object_id,
        schema=APP_SCHEMA,
        not_found="Document not found.",
    )


async def get_app(
    id: str,
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_find, deps, id)
