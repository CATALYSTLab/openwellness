"""``GET /api/studies/{id}``: frame's study read (COMPAT-02).

Frame (``api/server/api/studies.js`` 130-151): ``auth.scope: 'admin'``,
``pre: [Preware.requireAdminGroup('root')]``, then ``Study.findById``. A
found study answers the document, a missing one ``Boom.notFound('Document
not found')``, and an id ``findById`` cannot cast throws, which hapi renders
as its internal 500.
"""

from __future__ import annotations

from typing import Annotated, Any, Final

from bson.errors import InvalidId
from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ...event_handlers.hapi import boom, internal
from ..shared.deps import CompatDeps, get_compat_deps
from ..shared.errors import log_compat_error
from ..shared.frame_session import FrameCredentials, frame_scope, require_admin_group
from ..shared.ids import frame_object_id
from ..shared.js_json import JsJSONResponse, to_js

PATH: Final = "/api/studies/{id}"
STUDIES: Final = "studies"


def _find(deps: CompatDeps, study_id: str) -> Response:
    # frame's findById cast throws on a malformed id: hapi's 500, from the
    # client's input, so no compat_error line.
    try:
        oid = frame_object_id(study_id)
    except InvalidId:
        return internal()
    record = str(oid)
    try:
        doc: dict[str, Any] | None = deps.db[STUDIES].find_one({"_id": oid})
    except Exception as exc:
        log_compat_error(route=PATH, step="find", exc=exc, record=record)
        return internal()
    if doc is None:
        return boom(404, "Document not found")
    try:
        return JsJSONResponse(to_js(doc))
    except Exception as exc:
        log_compat_error(route=PATH, step="render", exc=exc, record=record)
        return internal()


async def get_study(
    id: str,
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_find, deps, id)
