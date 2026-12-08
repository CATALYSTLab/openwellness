"""``GET /api/studies`` and ``GET /api/studies/{id}``: frame's study reads.

Both routes (``api/server/api/studies.js``) are ``auth.scope: 'admin'`` with
``pre: [Preware.requireAdminGroup('root')]``.

``GET /api/studies`` (R2, 11-08; studies.js 65-101) validates the query
(``fields``, ``sort`` default ``'_id'``, ``limit`` default 20, ``page``
default 1, ``studyIds`` one or more 24-character strings), filters
``_id: {$in: studyIds.map(Mongodb.ObjectID)}``, and answers
``Study.pagedFind(query, page, limit, {projection: fields, sort:
Study.sortAdapter(sort)})`` (``compat/shared/paged_find.py``). hapi's order
is scope, then query validation, then the group ``pre``.

FINDING (D-03, behavior kept): the handler passes ``request.query.fields``
to the driver as ``projection`` without ``Study.fieldsAdapter``. The server
refuses a projection that is not an object, so any ``fields`` value is
hapi's 500 on frame, and here.

``GET /api/studies/{id}`` (COMPAT-02, 11-03; studies.js 130-151) answers
``Study.findById``: the document, ``Boom.notFound('Document not found')``,
or hapi's 500 for an id ``Mongodb.ObjectID`` cannot cast.

Both build documents with ``new Study(doc)`` (mongo-models 3.0.4), which
validates against ``api/server/models/study.js``'s closed Joi schema: a
stored study with another key (``__v`` included) or without ``appId`` is
hapi's 500, logged as ``step=validate``.
"""

from __future__ import annotations

from typing import Annotated, Any, Final

from bson.errors import InvalidId
from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ...event_handlers.hapi import internal
from ..shared.deps import CompatDeps, get_compat_deps
from ..shared.errors import log_compat_error
from ..shared.frame_session import FrameCredentials, frame_scope, require_admin_group
from ..shared.ids import frame_object_id
from ..shared.joi import (
    JoiError,
    j_date,
    j_number,
    j_object,
    j_one_or_many,
    j_string,
    j_string_len,
    query_dependency,
)
from ..shared.js_json import JsJSONResponse, to_js
from ..shared.model_reads import find_by_id_reply
from ..shared.paged_find import MongoRefuses, paged_find, sort_adapter

LIST_PATH: Final = "/api/studies"
PATH: Final = "/api/studies/{id}"
STUDIES: Final = "studies"

# api/server/models/study.js, Joi.object().keys({...}): closed.
STUDY_SCHEMA: Final = j_object(
    {
        "_id": j_object(),
        "name": j_string(),
        "appId": j_string().required(),
        "description": j_string().allow(None),
        "timeCreated": j_date(),
        "endInterventionWeek": j_number().allow(None),
        "actigraphStudyId": j_number().allow(None),
    }
)

# studies.js GET /studies validate.query.
LIST_QUERY: Final = {
    "fields": j_string(),
    "sort": j_string().default("_id"),
    "limit": j_number(default=20),
    "page": j_number(default=1),
    "studyIds": j_one_or_many(j_string_len(24)),
}


def _list(deps: CompatDeps, query: dict[str, Any]) -> Response:
    if "fields" in query:
        # A string projection the server refuses: client input, no log line.
        return internal()
    flt: dict[str, Any] = {}
    if "studyIds" in query:
        try:
            flt = {"_id": {"$in": [frame_object_id(s) for s in query["studyIds"]]}}
        except InvalidId:
            return internal()
    try:
        body = paged_find(
            deps.db[STUDIES],
            flt,
            query["page"],
            query["limit"],
            sort=sort_adapter(query["sort"]),
        )
    except MongoRefuses:
        return internal()
    except Exception as exc:
        log_compat_error(route=LIST_PATH, step="find", exc=exc)
        return internal()
    studies: list[Any] = []
    for doc in body["data"]:
        try:
            studies.append(STUDY_SCHEMA.validate(doc))
        except JoiError as exc:
            log_compat_error(route=LIST_PATH, step="validate", exc=exc, record=str(doc.get("_id")))
            return internal()
    body["data"] = studies
    try:
        return JsJSONResponse(to_js(body))
    except Exception as exc:
        log_compat_error(route=LIST_PATH, step="render", exc=exc)
        return internal()


async def list_studies(
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    query: Annotated[dict[str, Any], Depends(query_dependency(LIST_QUERY))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_list, deps, query)


def _find(deps: CompatDeps, study_id: str) -> Response:
    return find_by_id_reply(
        deps,
        route=PATH,
        collection=STUDIES,
        raw_id=study_id,
        cast=frame_object_id,
        schema=STUDY_SCHEMA,
        not_found="Document not found",
    )


async def get_study(
    id: str,
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_find, deps, id)
