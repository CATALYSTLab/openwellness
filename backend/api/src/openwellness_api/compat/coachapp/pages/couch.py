"""frame's Couchbase model reads behind the literal page routes (11-13).

Frame: ``api/server/models/couchbase/`` (frame ``api`` @ ``59dc146``). Each
function issues the view or N1QL statement frame's model method issues and
returns what that method resolves to, with documents as dicts holding
frame's field names. A property JavaScript reads as ``undefined`` is
``MISSING``.

Views (``couchbase-admin.js`` 11-65 maps the sdk2 builder to SDK 4 options;
``range(start, end, true)`` is an inclusive end, ``stale(BEFORE)`` is
``RequestPlus``, and no ``stale`` sends no scan consistency):

- :func:`goals_for_participant`: ``Goal.fetchForParticipant``
  (``goal.js`` 31-51): ``goal/byOwnerAndStartDateAndCreatedAt``,
  ``[owner, start, 0]`` to ``[owner, end, 999999999999]``, ``group_level(2)``,
  ``stale(BEFORE)``; each row's ``value.id`` document, with ``id`` set.
- :func:`conditions_by_week`: ``Condition.fetch(owner, startWeek, endWeek,
  true)`` (``condition.js`` 78-111): ``condition/byOwnerAndWeekAndCreatedAt``,
  ``[owner, startWeek, 0]`` to ``[owner, endWeek, 999999999999]``,
  ``group_level(2)``, ``reduce(true)``; the row values.

Documents by id: frame's ``cbAdmin.getDoc(id)`` (``couchbase-admin.js``
213-231) is a Sync Gateway admin ``GET /{db}/{id}``. With shared bucket
access (``sync_gateway.json.template``) the body is the bucket document;
frame drops ``_id`` and ``_rev`` and sets ``_sync: {rev}``. A document
Sync Gateway does not have is a 404, which Wreck rejects (hapi's 500 in
the routes here). :data:`N1QL_DOCS_BY_ID` reads the same body and revision
by key (``USE KEYS``: a KV fetch, no index, D-11). Not reproduced:
``_attachments``, which Sync Gateway adds for a document with attachments
(no document read here has any).

``UserSettings.fetch`` (``user-settings.js`` 37-54) is N1QL. frame builds
it by concatenating ``owner`` into the text; here the owner is the named
parameter ``$owner`` (the same rows for any owner without a ``"`` or ``\\``).
frame names ``spring`` in the outer ``FROM`` and the configured bucket in
the inner one; here both are ``{keyspace}``, the bucket ``deps.bucket``
opened (``spring`` on every host). The rows are ``SELECT *`` rows: the
document under the keyspace name, with ``_rev`` and ``id`` beside it.

A failed read raises :class:`ReadFailed` naming the view or constant, for
the route's ``compat_error`` line.
"""

from __future__ import annotations

import math
from typing import Any, Final

from couchbase.options import QueryOptions, ViewOptions
from couchbase.views import ViewScanConsistency

from ...shared.deps import CompatDeps
from ...shared.joi import MISSING
from ..summary import js_add
from .moment import diff_days, from_unix, unix
from .page_data import js_prop

__all__ = [
    "CONDITION_VIEW",
    "GOAL_VIEW",
    "N1QL_DOCS_BY_ID",
    "N1QL_USER_SETTINGS",
    "ReadFailed",
    "calculate_week_number",
    "conditions_by_week",
    "docs_by_id",
    "goals_for_participant",
    "js_string_key",
    "keyspace_of",
    "n1ql_rows",
    "require_docs",
    "settings_start_date",
    "unix_or_nan",
    "user_settings",
    "view_rows",
]

GOAL_VIEW: Final = ("goal", "byOwnerAndStartDateAndCreatedAt")
CONDITION_VIEW: Final = ("condition", "byOwnerAndWeekAndCreatedAt")

# couchbase-admin.js getDoc, by key: the body and its Sync Gateway revision.
N1QL_DOCS_BY_ID: Final = (
    "SELECT META(d).id AS id, META(d).xattrs._sync.rev AS rev, d AS doc"
    " FROM {keyspace} AS d USE KEYS $ids"
)
# user-settings.js UserSettings.fetch (37-54), parameterized.
N1QL_USER_SETTINGS: Final = (
    "SELECT *, META().xattrs._sync.rev AS _rev, META().id FROM {keyspace}"
    " USE KEYS (SELECT RAW META().id FROM {keyspace}"
    ' WHERE type="UserSettings" AND owner=$owner'
    ' AND META().id NOT LIKE "_sync:rev%" ORDER BY createdAt DESC)'
)


class ReadFailed(Exception):
    """A failed read, carrying the step name for the compat_error line."""

    def __init__(self, step: str, exc: BaseException) -> None:
        super().__init__(step)
        self.step = step
        self.exc = exc


def js_string_key(value: Any) -> str:
    """The property key JavaScript makes of ``value`` (``String(value)``)."""
    text: str = js_add("", value)
    return text


def _key_part(value: Any) -> Any:
    """A view key element as ``JSON.stringify`` writes it (NaN is null)."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def keyspace_of(deps: CompatDeps) -> str:
    return str(getattr(deps.bucket, "name", ""))


def view_rows(
    deps: CompatDeps,
    view: tuple[str, str],
    startkey: list[Any],
    endkey: list[Any],
    *,
    group_level: int | None = None,
    reduce: bool | None = None,
    request_plus: bool = False,
) -> list[Any]:
    """``cbAdmin.bucket.query(ViewQuery...)``: the rows, or :class:`ReadFailed`."""
    options: dict[str, Any] = {
        "startkey": [_key_part(v) for v in startkey],
        "endkey": [_key_part(v) for v in endkey],
        "inclusive_end": True,
    }
    if request_plus:
        options["scan_consistency"] = ViewScanConsistency.REQUEST_PLUS
    if reduce is not None:
        options["reduce"] = reduce
    if group_level is not None:
        options["group_level"] = group_level
    try:
        return list(deps.bucket.view_query(view[0], view[1], ViewOptions(**options)).rows())
    except Exception as exc:
        raise ReadFailed("/".join(view), exc) from exc


def n1ql_rows(deps: CompatDeps, name: str, statement: str, params: dict[str, Any]) -> list[Any]:
    """One ``N1QL_*`` statement with named parameters; the rows, or :class:`ReadFailed`."""
    text = statement.replace("{keyspace}", f"`{keyspace_of(deps)}`")
    try:
        result = deps.cluster.query(text, QueryOptions(named_parameters=params))
        return list(result.rows())
    except Exception as exc:
        raise ReadFailed(name, exc) from exc


def docs_by_id(deps: CompatDeps, ids: list[str]) -> list[dict[str, Any] | None]:
    """``getDoc`` for each id, in order: the document, or ``None`` if absent."""
    if not ids:
        return []
    unique = list(dict.fromkeys(ids))
    found: dict[str, dict[str, Any]] = {}
    for row in n1ql_rows(deps, "N1QL_DOCS_BY_ID", N1QL_DOCS_BY_ID, {"ids": unique}):
        doc = row.get("doc") if isinstance(row, dict) else None
        if not isinstance(doc, dict):
            continue
        body = {k: v for k, v in doc.items() if k not in ("_id", "_rev")}
        body["_sync"] = {"rev": row.get("rev", MISSING)}
        found[str(row.get("id"))] = body
    return [dict(found[i]) if i in found else None for i in ids]


def require_docs(deps: CompatDeps, ids: list[str]) -> list[dict[str, Any]]:
    """``getDoc`` for each id; an absent document rejects (Sync Gateway's 404)."""
    docs = docs_by_id(deps, ids)
    out: list[dict[str, Any]] = []
    for doc in docs:
        if doc is None:
            raise ReadFailed("N1QL_DOCS_BY_ID", LookupError("document not found"))
        out.append(doc)
    return out


def goals_for_participant(deps: CompatDeps, owner: str, start: int, end: int) -> list[dict[str, Any]]:
    """``Goal.fetchForParticipant(owner, start, end)`` (``goal.js`` 31-51)."""
    rows = view_rows(
        deps,
        GOAL_VIEW,
        [owner, start, 0],
        [owner, end, 999999999999],
        group_level=2,
        request_plus=True,
    )
    ids: list[Any] = []
    for row in rows:
        try:
            ids.append(js_prop(row.value, "id"))
        except TypeError as exc:
            raise ReadFailed("/".join(GOAL_VIEW), exc) from exc
    docs = require_docs(deps, [js_string_key(i) for i in ids])
    goals: list[dict[str, Any]] = []
    for ident, doc in zip(ids, docs, strict=True):
        doc["id"] = ident
        goals.append(doc)
    return goals


def conditions_by_week(deps: CompatDeps, owner: str, start_week: Any, end_week: Any) -> list[Any]:
    """``Condition.fetch(owner, startWeek, endWeek, true)`` (``condition.js`` 78-111)."""
    rows = view_rows(
        deps,
        CONDITION_VIEW,
        [owner, start_week, 0],
        [owner, end_week, 999999999999],
        group_level=2,
        reduce=True,
    )
    return [row.value for row in rows]


def user_settings(deps: CompatDeps, owner: str) -> list[Any]:
    """``UserSettings.fetch(owner)`` (``user-settings.js`` 37-54): ``SELECT *`` rows."""
    return n1ql_rows(deps, "N1QL_USER_SETTINGS", N1QL_USER_SETTINGS, {"owner": owner})


def settings_start_date(deps: CompatDeps, owner: str) -> Any:
    """``UserSettings.fetch(owner)[0][bucket].startDate``; no settings rejects.

    ``pages.js`` 36-44 and 123-129: frame throws ``No User Settings for
    participant <owner>`` (hapi's 500) when the owner has none.
    """
    rows = user_settings(deps, owner)
    if not rows:
        raise ReadFailed("user_settings", LookupError("no UserSettings for the owner"))
    try:
        return js_prop(js_prop(rows[0], keyspace_of(deps)), "startDate")
    except TypeError as exc:
        raise ReadFailed("user_settings", exc) from exc


def calculate_week_number(start_date: Any, compare_date: Any) -> int | float:
    """``UserSettings.calculateWeekNumber`` (``user-settings.js`` 64-78).

    Week 1 holds ``startDate``. With an invalid Moment on either side the
    ``diff`` is ``NaN`` and so is the week.
    """
    start = from_unix(start_date)
    compare = from_unix(compare_date)
    if start is None or compare is None:
        return math.nan
    days = diff_days(compare, start)
    divided = math.floor(days / 7 + 0.5)  # Math.round
    modulus = math.fmod(days, 7)  # %: the dividend's sign
    if compare.isoweekday() == 7 and modulus == 0:
        return divided
    return divided + 1


def unix_or_nan(moment: Any) -> int | float:
    """``moment.unix()`` for a Moment that may be invalid (``None``)."""
    return math.nan if moment is None else unix(moment)
