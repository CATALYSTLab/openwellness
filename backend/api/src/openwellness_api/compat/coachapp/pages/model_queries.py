"""frame's N1QL model reads behind the base PageData readers (11-20).

Frame: ``api/server/models/couchbase/`` (frame ``api`` @ ``59dc146``). Each
function runs the statement frame's model method builds and returns what
that method resolves to.

D-11: every statement is a module-level ``N1QL_*`` constant, which the
EXPLAIN gate (:func:`..shared.n1ql_explain.collect`) plans before a flip.
frame builds each by concatenating the owner, the dates or timestamps and the
session type into the text; here each of those values is a named parameter
(T-11-64), which gives the same rows for any value without a ``"`` or ``\\``.
frame names ``cbAdmin.bucket._name`` or ``cbAdmin.dbName`` in ``FROM``; both
are ``spring`` on every host, here ``{keyspace}``, the bucket ``deps.bucket``
opened (``spring``). An unset owner reads as frame's concatenated string
``'undefined'`` (:func:`.couch.js_string_key`).

- :data:`N1QL_SESSIONS`: ``Session.fetch`` over ``generateFetchQuery``
  without a session type (``session.js`` 22-36, 91-108); frame concatenates
  ``owner``, ``start * 1000`` and ``end * 1000``. :func:`sessions_between` is
  ``Session.fetchSessions`` (74-81): ``new Session(owner, obj.studyId, obj)``
  per row.

A failed statement raises :class:`.couch.ReadFailed` naming the constant, for
the route's ``compat_error`` line. Every function here only reads.
"""

from __future__ import annotations

from typing import Any, Final

from ...shared.deps import CompatDeps
from .couch import js_string_key, n1ql_rows
from .model_views import model_object
from .page_data import js_prop

__all__ = [
    "N1QL_SESSIONS",
    "sessions_between",
]

# session.js Session.generateFetchQuery (91-108) with no sessionType, parameterized.
N1QL_SESSIONS: Final = (
    'SELECT {keyspace}.* FROM {keyspace} WHERE type="Session" AND owner=$owner'
    " AND timeStartInMS BETWEEN $start AND $end ORDER BY createdAt"
)


def _ms(seconds: Any) -> Any:
    """``seconds * 1000`` (frame's unix bounds in milliseconds)."""
    return seconds * 1000


def sessions_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``Session.fetchSessions(owner, start, end)`` (``session.js`` 74-81); bounds in unix seconds."""
    params = {"owner": js_string_key(owner), "start": _ms(start), "end": _ms(end)}
    rows = n1ql_rows(deps, "N1QL_SESSIONS", N1QL_SESSIONS, params)
    return [model_object(deps, owner, js_prop(row, "studyId"), row, "Session") for row in rows]
