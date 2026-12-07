"""``GET /api/statuses/{id}`` (R2, inventory row 152; a sweep row).

Frame: ``api/server/api/statuses.js``: ``auth.scope: 'admin'``, ``pre:
[Preware.requireAdminGroup('root')]``, ``validate.params.id`` a required
string, then ``Status.findById(id)`` or ``Boom.notFound('Status not
found.')``. ``Status._idClass = String`` (``models/status.js``): no id is
refused. ``new Status(doc)`` validates against the closed schema ``{_id:
string, name: string required, pivot: string required}``.
"""

from __future__ import annotations

from typing import Annotated, Final

from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ..shared.deps import CompatDeps, get_compat_deps
from ..shared.frame_session import FrameCredentials, frame_scope, require_admin_group
from ..shared.joi import j_object, j_string
from ..shared.model_reads import find_by_id_reply, string_id

PATH: Final = "/api/statuses/{id}"
STATUSES: Final = "statuses"

# api/server/models/status.js
STATUS_SCHEMA: Final = j_object(
    {"_id": j_string(), "name": j_string().required(), "pivot": j_string().required()}
)


def _find(deps: CompatDeps, raw_id: str) -> Response:
    return find_by_id_reply(
        deps,
        route=PATH,
        collection=STATUSES,
        raw_id=raw_id,
        cast=string_id,
        schema=STATUS_SCHEMA,
        not_found="Status not found.",
    )


async def get_status(
    id: str,
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_find, deps, id)
