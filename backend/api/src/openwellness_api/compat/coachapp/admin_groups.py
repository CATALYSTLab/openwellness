"""``GET /api/admin-groups/{id}`` (R2, inventory row 16; a sweep row).

Frame: ``api/server/api/admin-groups.js``: ``auth.scope: 'admin'``, ``pre:
[Preware.requireAdminGroup('root')]``, ``validate.params.id`` a required
string, then ``AdminGroup.findById(id)`` or ``Boom.notFound('AdminGroup not
found.')``. ``AdminGroup._idClass = String`` (``models/admin-group.js``), so
the id is never cast and never refused: an unknown id is a plain 404.
``new AdminGroup(doc)`` validates against the closed schema ``{_id: string,
name: string required, permissions: object}``; a refusal is hapi's 500.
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

PATH: Final = "/api/admin-groups/{id}"
ADMIN_GROUPS: Final = "adminGroups"

# api/server/models/admin-group.js
ADMIN_GROUP_SCHEMA: Final = j_object(
    {"_id": j_string(), "name": j_string().required(), "permissions": j_object()}
)


def _find(deps: CompatDeps, raw_id: str) -> Response:
    return find_by_id_reply(
        deps,
        route=PATH,
        collection=ADMIN_GROUPS,
        raw_id=raw_id,
        cast=string_id,
        schema=ADMIN_GROUP_SCHEMA,
        not_found="AdminGroup not found.",
    )


async def get_admin_group(
    id: str,
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_find, deps, id)
