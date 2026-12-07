"""``GET /api/accounts/{id}`` (R2, inventory row 4) and retired ``GET /api/accounts/my``.

Frame: ``api/server/api/accounts.js``. ``GET /accounts/{id}`` has
``auth.scope: 'admin'`` and no ``pre``: FINDING F5 (D-03, kept), any admin,
root or not, reads any account. ``validate.params.id`` is a required string,
which every path segment is. The handler answers ``Account.findById(id)``
(``Mongodb.ObjectID`` cast: hapi's 500 for an id it refuses) or
``Boom.notFound('Account not found.')``.

``new Account(doc)`` validates against ``api/server/models/account.js``'s
closed schema, with ``note-entry.js`` and ``status-entry.js`` nested: it
lowercases ``user.name``, and appends the defaults ``notes: []``,
``status: {log: []}``, ``timeCreated: new Date()`` and ``user.location:
''`` (``joistick/new-*`` factories, called per document).

``GET /accounts/my`` (row 10) is retired (D-09). Without a route of its own,
``/api/accounts/my`` would reach ``GET /api/accounts/{id}`` and answer the
cast's 500, so it is registered before ``{id}`` and answers the catch-all's
404 like every other retired row.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Final

from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ...event_handlers.hapi import boom
from ..shared.deps import CompatDeps, get_compat_deps
from ..shared.frame_session import FrameCredentials, frame_scope
from ..shared.ids import frame_object_id
from ..shared.joi import Schema, j_array, j_date, j_object, j_string
from ..shared.model_reads import find_by_id_reply
from ..shared.routing import NOT_FOUND_MESSAGE

PATH: Final = "/api/accounts/{id}"
MY_PATH: Final = "/api/accounts/my"
ACCOUNTS: Final = "accounts"


def _new_date() -> datetime:
    """``joistick/new-date``: ``new Date()``, whole milliseconds."""
    now = datetime.now(UTC)
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def _admin_created() -> Schema:
    return j_object({"id": j_string().required(), "name": j_string().required()}).required()


# api/server/models/note-entry.js
NOTE_ENTRY: Final = j_object(
    {
        "adminCreated": _admin_created(),
        "data": j_string().required(),
        "timeCreated": j_date().default(_new_date),
    }
)
# api/server/models/status-entry.js
STATUS_ENTRY: Final = j_object(
    {
        "id": j_string().required(),
        "name": j_string().required(),
        "timeCreated": j_date().default(_new_date),
        "adminCreated": _admin_created(),
    }
)
# api/server/models/account.js
ACCOUNT_SCHEMA: Final = j_object(
    {
        "_id": j_object(),
        "name": j_object(
            {
                "first": j_string().required(),
                "middle": j_string().allow(""),
                "last": j_string().allow(""),
            }
        ),
        "notes": j_array(NOTE_ENTRY).default(list),
        "status": j_object({"current": STATUS_ENTRY, "log": j_array(STATUS_ENTRY).default(list)}).default(),
        "timeCreated": j_date().default(_new_date),
        "user": j_object(
            {
                "id": j_string().required(),
                "name": j_string().lowercase().required(),
                "location": j_string().default("").allow("", None),
            }
        ),
    }
)


def _find(deps: CompatDeps, account_id: str) -> Response:
    return find_by_id_reply(
        deps,
        route=PATH,
        collection=ACCOUNTS,
        raw_id=account_id,
        cast=frame_object_id,
        schema=ACCOUNT_SCHEMA,
        not_found="Account not found.",
    )


async def get_account(
    id: str,
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_find, deps, id)


async def retired_account_my() -> Response:
    """Row 10, retired: the catch-all's 404, before ``{id}`` can take it."""
    return boom(404, NOT_FOUND_MESSAGE)
