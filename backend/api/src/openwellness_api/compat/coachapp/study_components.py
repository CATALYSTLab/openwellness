"""``GET /api/studyComponents`` and ``GET /api/studyComponents/{id}`` (R2).

Frame: ``api/server/api/studyComponents.js`` over the mongoose model
``models/mongoose/studyComponent.js`` (``new Schema({}, {strict: false,
collection: 'studyComponent'})``): documents come back as stored, with no
schema validation. Both routes: ``auth: {strategy: 'simple', scope:
'admin'}``, ``pre: [Preware.requireAdminGroup('root')]``.

Row 160, ``GET /studyComponents`` (lines 27-65): ``validate.query: {sort:
Joi.string().default('_id'), limit: Joi.number().default(20), page:
Joi.number().default(1)}``; the handler runs

    StudyComponent.aggregate([{$skip: (page - 1) * limit}, {$limit: limit},
                              {$sort: {[sort]: 1}}])

then ``countDocuments({})``, and answers ``{items:
Util.generateItems(limit, skip, count, data.count), pages:
Util.generatePages(count, page, limit), data}`` (``models/util.js``
82-107). FINDINGS (D-03, kept): the sort applies after the page is cut, is
always ascending, and takes ``sort`` as a literal field name (``-name`` is a
field called ``-name``); ``data.count`` is undefined, so ``items.end`` is
``Math.min(NaN, count)``, written ``null``. [ASSUMED, MongoDB 4.0] the
server reads ``$skip``/``$limit`` with ``numberLong()`` (a fraction
truncates) and refuses a negative skip or a limit below 1 (hapi's 500).

Row 163, ``GET /studyComponents/{id}`` (85-104): mongoose ``findById``
(mongoose 7.8.11, bson 5.5.1: a 24-hex string, or a 12-character string of
12 UTF-8 bytes; anything else throws a CastError, hapi's 500) or
``Boom.notFound('Document not found.')``.
"""

from __future__ import annotations

import math
from typing import Annotated, Any, Final

from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ...event_handlers.hapi import internal
from ..shared.deps import CompatDeps, get_compat_deps
from ..shared.errors import log_compat_error
from ..shared.frame_session import FrameCredentials, frame_scope, require_admin_group
from ..shared.ids import mongoose_object_id
from ..shared.joi import j_number, j_string, query_dependency
from ..shared.js_json import JsJSONResponse, to_js
from ..shared.model_reads import find_by_id_reply

LIST_PATH: Final = "/api/studyComponents"
PATH: Final = "/api/studyComponents/{id}"
STUDY_COMPONENT: Final = "studyComponent"

# studyComponents.js GET /studyComponents validate.query.
LIST_QUERY: Final = {
    "sort": j_string().default("_id"),
    "limit": j_number(default=20),
    "page": j_number(default=1),
}


def _generate_pages(count: int, page: int | float, limit: int | float) -> dict[str, Any]:
    """``Util.generatePages(count, page, limit)``; ``limit`` is at least 1 here."""
    total = 1 if count / limit < 1 else math.ceil(count / limit)
    prev = page - 1
    nxt = page + 1
    return {
        "total": total,
        "current": page,
        "prev": prev,
        "hasPrev": prev > 0,
        "next": nxt,
        "hasNext": nxt <= total,
    }


def _list(deps: CompatDeps, query: dict[str, Any]) -> Response:
    sort, limit, page = query["sort"], query["limit"], query["page"]
    skip = (page - 1) * limit
    skip_sent, limit_sent = math.trunc(skip), math.trunc(limit)
    if skip_sent < 0 or limit_sent < 1 or sort.startswith("$"):
        # The server refuses the pipeline: client input, no log line.
        return internal()
    pipeline = [{"$skip": skip_sent}, {"$limit": limit_sent}, {"$sort": {sort: 1}}]
    collection = deps.db[STUDY_COMPONENT]
    try:
        data = list(collection.aggregate(pipeline))
        count = collection.count_documents({})
    except Exception as exc:
        log_compat_error(route=LIST_PATH, step="aggregate", exc=exc)
        return internal()
    body = {
        "items": {
            "limit": limit,
            "begin": min(skip + 1, count),
            # Math.min(skip + undefined, count): NaN.
            "end": math.nan,
            "total": count,
        },
        "pages": _generate_pages(count, page, limit),
        "data": data,
    }
    try:
        return JsJSONResponse(to_js(body))
    except Exception as exc:
        log_compat_error(route=LIST_PATH, step="render", exc=exc)
        return internal()


async def list_study_components(
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    query: Annotated[dict[str, Any], Depends(query_dependency(LIST_QUERY))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_list, deps, query)


def _find(deps: CompatDeps, raw_id: str) -> Response:
    return find_by_id_reply(
        deps,
        route=PATH,
        collection=STUDY_COMPONENT,
        raw_id=raw_id,
        cast=mongoose_object_id,
        schema=None,
        not_found="Document not found.",
    )


async def get_study_component(
    id: str,
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_find, deps, id)
