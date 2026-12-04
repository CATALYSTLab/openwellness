"""``GET /api/studies/{id}``: frame's study read (COMPAT-02).

Frame (``api/server/api/studies.js`` 130-151): ``auth.scope: 'admin'``,
``pre: [Preware.requireAdminGroup('root')]``, then ``Study.findById``. A
found study answers the document, a missing one ``Boom.notFound('Document
not found')``, and an id ``findById`` cannot cast throws, which hapi renders
as its internal 500.
"""

from __future__ import annotations

from typing import Annotated, Any, Final

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ...event_handlers.hapi import boom, internal
from ..shared.deps import CompatDeps, get_compat_deps
from ..shared.frame_session import FrameCredentials, frame_scope, require_admin_group
from ..shared.js_json import JsJSONResponse, to_js

PATH: Final = "/api/studies/{id}"
STUDIES: Final = "studies"


def _find(deps: CompatDeps, study_id: str) -> Response:
    try:
        oid = ObjectId(study_id)
    except (InvalidId, TypeError):
        return internal()
    doc: dict[str, Any] | None = deps.db[STUDIES].find_one({"_id": oid})
    if doc is None:
        return boom(404, "Document not found")
    return JsJSONResponse(to_js(doc))


async def get_study(
    id: str,
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_find, deps, id)
