"""``GET /api/pages/{pageId}`` (R3, 11-12) and the literal page routes (11-13).

Frame: ``api/server/api/pages.js`` 455-512 (frame ``api`` @ ``59dc146``).

Route: ``auth.scope: 'admin'``; ``validate.options.allowUnknown``;
``validate.query`` (466-478): ``owner``, ``startDate``, ``endDate``,
``studyId``, ``assignedCoachId``, ``participantNumber`` strings; ``sort``
string, default ``'_id'``; ``order`` number ``min(-1).max(1).disallow(0)``,
default 1; ``limit`` number, default 20; ``page`` number, default 1;
``excludeInactive`` boolean, default false. hapi order: scope, query
(production 400), then the ``pre`` list in order:

1. ``Preware.requireAdminGroup('root')``;
2. ``participant = Participant.findById(owner)`` (mongoose 7): an absent
   owner reads nothing, an owner mongoose cannot cast is a CastError (hapi's
   500), an unknown id is ``null``;
3. ``fullQuery``: the query with ``cbAdmin`` set to the Couchbase handle
   (a ``cbAdmin`` query key is overwritten).

Handler (496-512): the study is the owner participant's
``studyId.toString()`` (a participant with no ``studyId`` throws: 500),
else ``studyId``; with neither, ``Boom.badRequest('Missing studyId OR valid
owner')``. Then ``PageController.forStudy(studyId).pageFor(input, pageId)``
with ``input.studyId`` and ``input.admin = credentials.roles.admin``.

Here ``cbAdmin`` is the route's :class:`CompatDeps` (frame's Mongo, the
Couchbase bucket and cluster), which the PageData reads go through.

D-12 (507-511): frame wraps ``pageFor`` in ``try``/``catch`` and answers
``Boom.badRequest(error)``, echoing the internal error's message. Here the
same 400 Boom carries the fixed :data:`PAGE_ERROR_MESSAGE`, and one
``compat_error route=/api/pages/{pageId} step=page_data|page_view
error=<Class> record=<study id>`` line is written, never the exception text.
A rendering failure after the page is built (frame's 500 from
``JSON.stringify``) is hapi's 500 with ``step=render``.

The literal page routes (``pages.js`` 196-451) share the guard and query:
``auth.scope: 'admin'``; ``validate.query: {owner: Joi.string().required(),
start: Joi.number().required(), end: Joi.number().required()}`` (no
``allowUnknown``); ``pre: [Preware.requireAdminGroup('root')]``. Their
handlers have no ``try``/``catch``, so there is no ``Boom.badRequest(error)``
echo to fix (D-12): any failed read or throw is hapi's 500, written here with
one ``compat_error`` line naming the step (:func:`literal_reply`). hapi
prefers a literal path over ``{pageId}``; Starlette takes the first match,
so ``pages.build_router`` registers them first (Pitfall 3).

- ``GET /api/pages/daily/ftmb`` (423-451): ``[FTMBDaily.generateHeader()]
  .concat(fetchDayData(owner, start, end))`` (:mod:`.ftmb`).
- ``GET /api/pages/weeklyBreakdown/ftmb`` (196-224):
  ``[FTMBWeekly.generateHeader()].concat(fetchWeeklyFTMB(owner, start,
  end))`` (:mod:`.ftmb`).
- ``GET /api/pages/weeklyBreakdown`` (311-338): :mod:`.weekly_breakdown`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any, Final

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, Path
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ....event_handlers.hapi import boom, internal
from ...shared.deps import CompatDeps, get_compat_deps
from ...shared.errors import log_compat_error
from ...shared.frame_session import FrameCredentials, frame_scope, require_admin_group
from ...shared.ids import mongoose_object_id
from ...shared.joi import MISSING, JoiError, Schema, j_number, j_string, query_dependency
from ...shared.js_json import JsJSONResponse
from .components import js_plain
from .couch import ReadFailed
from .ftmb import FtmbDaily, FtmbWeekly, fetch_day_data, fetch_weekly_ftmb
from .registry import controller_for

__all__ = [
    "DAILY_FTMB_PATH",
    "LITERAL_QUERY",
    "MISSING_STUDY_MESSAGE",
    "PAGE_ERROR_MESSAGE",
    "PATH",
    "QUERY",
    "WEEKLY_FTMB_PATH",
    "get_daily_ftmb",
    "get_page",
    "get_weekly_breakdown_ftmb",
    "literal_reply",
]

PATH: Final = "/api/pages/{pageId}"
DAILY_FTMB_PATH: Final = "/api/pages/daily/ftmb"
WEEKLY_FTMB_PATH: Final = "/api/pages/weeklyBreakdown/ftmb"
MISSING_STUDY_MESSAGE: Final = "Missing studyId OR valid owner"
# D-12: the fixed message for frame's Boom.badRequest(error) (pages.js:510).
PAGE_ERROR_MESSAGE: Final = "Page could not be generated."


class _Order(Schema):
    """``Joi.number().min(-1).max(1).disallow(0).default(1)``."""

    def __init__(self) -> None:
        super().__init__()
        self.default(1)
        self._number = j_number()

    def _check(self, value: Any, path: str) -> Any:
        number = self._number.validate(value, path)
        if number == 0:
            raise JoiError("any.invalid", path)
        if number < -1:
            raise JoiError("number.min", path)
        if number > 1:
            raise JoiError("number.max", path)
        return number


class _Boolean(Schema):
    """``Joi.boolean()`` (Joi 17, insensitive): ``'true'``/``'false'`` in any case."""

    def _coerce(self, value: Any) -> Any:
        if isinstance(value, str):
            lowered = value.lower()
            if lowered == "true":
                return True
            if lowered == "false":
                return False
        return value

    def _check(self, value: Any, path: str) -> Any:
        if not isinstance(value, bool):
            raise JoiError("boolean.base", path)
        return value


# pages.js 466-478, in frame's key order.
QUERY: Final[dict[str, Schema]] = {
    "owner": j_string(),
    "startDate": j_string(),
    "endDate": j_string(),
    "sort": j_string().default("_id"),
    "order": _Order(),
    "limit": j_number(20),
    "page": j_number(1),
    "studyId": j_string(),
    "assignedCoachId": j_string(),
    "participantNumber": j_string(),
    "excludeInactive": _Boolean().default(False),
}


class _Internal(Exception):
    """frame throws here: hapi's 500, after one compat_error line."""

    def __init__(self, step: str, exc: BaseException) -> None:
        super().__init__(step)
        self.step = step
        self.exc = exc


def _participant(deps: CompatDeps, owner: Any) -> dict[str, Any] | None:
    """The ``participant`` pre: ``Participant.findById(owner)``."""
    if owner is MISSING:
        # findById(undefined) is findOne({_id: null}): no participant.
        return None
    try:
        oid = mongoose_object_id(owner)
    except InvalidId as exc:
        raise _Internal("participant", exc) from None
    try:
        found: dict[str, Any] | None = deps.db["participants"].find_one({"_id": oid})
    except Exception as exc:
        raise _Internal("participant", exc) from exc
    return found


def _owner_study(participant: dict[str, Any]) -> str:
    """``participant.studyId.toString()`` on the mongoose document.

    The schema types ``studyId`` as an ObjectId: a stored id or castable
    string reads as its hex; anything else is unset or ``null`` on the
    document, and ``toString`` throws.
    """
    value = participant.get("studyId")
    if isinstance(value, ObjectId):
        return str(value)
    try:
        return str(mongoose_object_id(value))
    except InvalidId as exc:
        raise _Internal("participant", TypeError(type(exc).__name__)) from None


def _page(deps: CompatDeps, query: dict[str, Any], creds: FrameCredentials, page_id: str) -> Response:
    try:
        participant = _participant(deps, query.get("owner", MISSING))
        study_id = query.get("studyId", MISSING)
        if participant is not None:
            study_id = _owner_study(participant)
    except _Internal as failure:
        log_compat_error(route=PATH, step=failure.step, exc=failure.exc)
        return internal()
    if study_id is MISSING or not study_id:
        return boom(400, MISSING_STUDY_MESSAGE)
    controller = controller_for(study_id)
    page_input = dict(query)
    page_input["cbAdmin"] = deps
    page_input["studyId"] = study_id
    page_input["admin"] = creds.roles.get("admin")
    # controller.pageFor(input, pageId), split at its two steps for D-12.
    try:
        data = controller.page_data_for(page_input, page_id)
    except Exception as exc:
        log_compat_error(route=PATH, step="page_data", exc=exc, record=study_id)
        return boom(400, PAGE_ERROR_MESSAGE)
    try:
        page = controller.page_view_for(data, page_id)
    except Exception as exc:
        log_compat_error(route=PATH, step="page_view", exc=exc, record=study_id)
        return boom(400, PAGE_ERROR_MESSAGE)
    try:
        return JsJSONResponse(js_plain(page))
    except Exception as exc:
        log_compat_error(route=PATH, step="render", exc=exc, record=study_id)
        return internal()


async def get_page(
    page_id: Annotated[str, Path(alias="pageId")],
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    query: Annotated[dict[str, Any], Depends(query_dependency(QUERY, allow_unknown=True))],
    creds: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_page, deps, query, creds, page_id)


# --------------------------------------------------------------------------- #
# The literal page routes (11-13)
# --------------------------------------------------------------------------- #

# pages.js 205-209, 320-324 and 432-436.
LITERAL_QUERY: Final[dict[str, Schema]] = {
    "owner": j_string().required(),
    "start": j_number().required(),
    "end": j_number().required(),
}


def literal_reply(path: str, build: Callable[[], Any]) -> Response:
    """hapi's reply for a literal page handler: its body, or a 500 after one line."""
    try:
        body = build()
    except ReadFailed as failed:
        log_compat_error(route=path, step=failed.step, exc=failed.exc)
        return internal()
    except Exception as exc:
        log_compat_error(route=path, step="rows", exc=exc)
        return internal()
    try:
        return JsJSONResponse(js_plain(body))
    except Exception as exc:
        log_compat_error(route=path, step="render", exc=exc)
        return internal()


def _daily_ftmb(deps: CompatDeps, query: dict[str, Any]) -> Response:
    def build() -> list[Any]:
        rows = fetch_day_data(deps, query["owner"], query["start"], query["end"])
        return [FtmbDaily.generate_header(), *rows]

    return literal_reply(DAILY_FTMB_PATH, build)


async def get_daily_ftmb(
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    query: Annotated[dict[str, Any], Depends(query_dependency(LITERAL_QUERY))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    """``GET /api/pages/daily/ftmb`` (``pages.js`` 423-451)."""
    return await run_in_threadpool(_daily_ftmb, deps, query)


def _weekly_ftmb(deps: CompatDeps, query: dict[str, Any]) -> Response:
    def build() -> list[Any]:
        rows = fetch_weekly_ftmb(deps, query["owner"], query["start"], query["end"])
        return [FtmbWeekly.generate_header(), *rows]

    return literal_reply(WEEKLY_FTMB_PATH, build)


async def get_weekly_breakdown_ftmb(
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    query: Annotated[dict[str, Any], Depends(query_dependency(LITERAL_QUERY))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    """``GET /api/pages/weeklyBreakdown/ftmb`` (``pages.js`` 196-224)."""
    return await run_in_threadpool(_weekly_ftmb, deps, query)
