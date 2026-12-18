"""frame's N1QL model reads behind the base PageData readers (11-20).

Frame: ``api/server/models/couchbase/`` and ``mongoose/participant.js``
(frame ``api`` @ ``59dc146``). Each function runs the statement frame's model
method builds and returns what that method resolves to.

D-11: every statement is a module-level ``N1QL_*`` constant, which the
EXPLAIN gate (:func:`..shared.n1ql_explain.collect`) plans before a flip.
frame builds each by concatenating the owner, the dates or timestamps and the
session type into the text; here each of those values is a named parameter
(T-11-64), which gives the same rows for any value without a ``"`` or ``\\``.
frame names ``cbAdmin.bucket._name`` or ``cbAdmin.dbName`` in ``FROM``; both
are ``spring`` on every host, here ``{keyspace}``, the bucket ``deps.bucket``
opened (``spring``). An unset owner reads as frame's concatenated string
``'undefined'`` (:func:`.couch.js_string_key`).

frame's ``meta().id NOT LIKE "_sync:rev%"`` is applied to the rows, not in the
statements, which keeps ``#primary`` out of their plans
(:mod:`...shared.sync_rev`); a ``{keyspace}.*`` statement selects the key as
``_ow_doc_id`` for that, and the rows returned do not hold it.
``Session.fetch`` and ``SurveyResult.query`` have no such filter in frame, so
:func:`sessions_between` and :func:`survey_results_between` return every row.

Statements and reads:

- :data:`N1QL_SESSIONS`: ``Session.fetch`` over ``generateFetchQuery``
  without a session type (``session.js`` 22-36, 91-108); frame concatenates
  ``owner``, ``start * 1000`` and ``end * 1000``. :func:`sessions_between` is
  ``Session.fetchSessions`` (74-81): ``new Session(owner, obj.studyId, obj)``
  per row.
- :data:`N1QL_SESSIONS_BY_TYPE`: ``Session.fetchBySessionType``
  (``session.js`` 45-67); frame concatenates ``owner``, ``sessionType``
  (unquoted: the callers pass the numbers 0 to 3) and the second bounds on
  ``createdAt``. :func:`sessions_by_type` resolves the raw rows.
- :data:`N1QL_FITBIT_HEART_RECORDS`: ``FitbitHeartRecord.fetchBetween``
  (``fitbit-heart-record.js`` 68-93); frame concatenates ``owner`` and the
  ``YYYY-MM-DD`` bounds. :func:`fitbit_heart_records_between` resolves the
  raw ``SELECT meta().id, *`` rows (``{id, spring: body}``), not
  ``FitbitHeartRecord`` objects, so the class's ``mvpaMinutes`` getter
  (22-24) is never on them.
- :data:`N1QL_FITBIT_SLEEP`: ``FitbitSleep.fetch`` (``fitbit-sleep.js``
  25-77); frame concatenates ``owner`` and the dates. :func:`fitbit_sleep_between`
  then reads each row's own ``id`` property by key (``cbAdmin.getDoc``, here
  one :data:`.couch.N1QL_DOCS_BY_ID` read for the rows) inside a per-row
  catch: an absent document (Sync Gateway's 404) skips its row, a failed read
  skips every row, each with one ``pages_reader_skip`` line (the constant,
  the exception class, the id). Each document becomes ``new
  FitbitSleep(props.owner, props.studyId, props)`` with ``props =
  Base.topLevelProperties(doc)`` and ``props.id`` the row's id.
- :data:`N1QL_SURVEY_RESULTS`: ``SurveyResult.fetch(owner, start, end,
  null)`` over ``SurveyResult.query`` (``surveyResult.js`` 99-135); kind
  ``null`` is ``(kind IS MISSING OR kind IS NULL)``; frame concatenates
  ``owner`` and the dates. :func:`survey_results_between` resolves the raw
  rows (the body, ``id`` and ``_rev``).
- :func:`all_weights` and :func:`weights_by_day`: ``Participant.fetchAllWeight``
  and ``fetchWeightByDay`` (``mongoose/participant.js`` 269-308) over
  ``Weight.fetch`` (``weight.js`` 33-73, :data:`..summary.N1QL_WEIGHTS`) and
  ``FitbitWeight.fetch`` (``fitbit-weight.js`` 35-72,
  :data:`..summary.N1QL_FITBIT_WEIGHTS`), imported, not redefined. A manual
  weight is ``Object.assign(new Weight(), row.spring)`` (``Weight`` is not a
  ``Base``: no defaults) with ``id``, ``date = this.ymd`` and ``weightType
  'Manual'``; its class getter ``ymd`` reads through
  :func:`.page_data.js_prop` (:class:`WeightObject`). A Fitbit weight is the
  row's body with ``id``, ``weight`` in pounds (``kg * 2.2046``),
  ``weightType 'Aria'`` and ``time`` as unix seconds of ``fitbitDate + 'T' +
  time + 'Z'``. Not reproduced: a stored manual weight holding its own
  ``ymd`` makes frame's ``Object.assign`` throw inside the query callback,
  which leaves frame's promise pending (the page never answers); here it
  raises ``TypeError``, a page error.

frame starts the two weight reads together (``Promise.all``); here they run
in turn, manual first. A failed statement raises :class:`.couch.ReadFailed`
naming the constant, for the route's ``compat_error`` line. Every function
here only reads (``SELECT``).
"""

from __future__ import annotations

import functools
import math
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from ...shared.deps import CompatDeps
from ...shared.errors import compat_logger
from ...shared.joi import MISSING
from ...shared.sync_rev import DOC_ID_ALIAS, without_rev_copies
from ..summary import N1QL_FITBIT_WEIGHTS, N1QL_WEIGHTS, js_add
from .components import js_truthy
from .couch import ReadFailed, docs_by_id, js_string_key, keyspace_of, n1ql_rows
from .ftmb import _top_level_properties as top_level_properties
from .moment import format_moment, from_unix, from_value, js_to_number
from .model_views import model_object
from .page_data import JsObject, _date_time_value, js_keys, js_prop

__all__ = [
    "N1QL_FITBIT_HEART_RECORDS",
    "N1QL_FITBIT_SLEEP",
    "N1QL_SESSIONS",
    "N1QL_SESSIONS_BY_TYPE",
    "N1QL_SURVEY_RESULTS",
    "WeightObject",
    "all_weights",
    "fitbit_heart_records_between",
    "fitbit_sleep_between",
    "sessions_between",
    "sessions_by_type",
    "survey_results_between",
    "survey_results_by_date",
    "weights_by_day",
]

# session.js Session.generateFetchQuery (91-108) with no sessionType, parameterized.
N1QL_SESSIONS: Final = (
    'SELECT {keyspace}.* FROM {keyspace} WHERE type="Session" AND owner=$owner'
    " AND timeStartInMS BETWEEN $start AND $end ORDER BY createdAt"
)
# session.js Session.fetchBySessionType (45-67), parameterized.
N1QL_SESSIONS_BY_TYPE: Final = (
    'SELECT {keyspace}.*, META().id AS _ow_doc_id FROM {keyspace} WHERE type="Session" AND owner=$owner'
    " AND sessionType=$sessionType"
    " AND createdAt >= $start AND createdAt <= $end ORDER BY createdAt DESC"
)
# fitbit-heart-record.js FitbitHeartRecord.fetchBetween (68-93), parameterized.
N1QL_FITBIT_HEART_RECORDS: Final = (
    'SELECT meta().id, * FROM {keyspace} WHERE type="FitbitHeartRecord" AND owner=$owner'
    " AND fitbitDate >= $start AND fitbitDate <= $end"
    " ORDER BY fitbitDate, createdAt DESC"
)
# fitbit-sleep.js FitbitSleep.fetch (25-77), parameterized.
N1QL_FITBIT_SLEEP: Final = (
    'SELECT {keyspace}.*, META().id AS _ow_doc_id FROM {keyspace} WHERE type="FitbitSleep" AND owner=$owner'
    " AND fitbitDate >= $start AND fitbitDate <= $end"
    " ORDER BY fitbitDate, createdAt DESC"
)
# surveyResult.js SurveyResult.query (113-135) with kind null, parameterized.
N1QL_SURVEY_RESULTS: Final = (
    "SELECT {keyspace}.*, META().id, META().xattrs._sync.rev AS _rev FROM {keyspace}"
    " USE KEYS (SELECT RAW META().id FROM {keyspace}"
    " WHERE type='SurveyResult' AND owner=$owner AND surveyDate BETWEEN $start AND $end"
    " AND (kind IS MISSING OR kind IS NULL) ORDER BY surveyDate, createdAt)"
)

_KG_TO_POUNDS: Final = 2.2046


def _ms(seconds: Any) -> Any:
    """``seconds * 1000`` (frame's unix bounds in milliseconds)."""
    return seconds * 1000


def sessions_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``Session.fetchSessions(owner, start, end)`` (``session.js`` 74-81); bounds in unix seconds."""
    params = {"owner": js_string_key(owner), "start": _ms(start), "end": _ms(end)}
    rows = n1ql_rows(deps, "N1QL_SESSIONS", N1QL_SESSIONS, params)
    return [model_object(deps, owner, js_prop(row, "studyId"), row, "Session") for row in rows]


def sessions_by_type(deps: CompatDeps, owner: Any, start: Any, end: Any, session_type: Any) -> list[Any]:
    """``Session.fetchBySessionType(owner, start, end, sessionType)`` (``session.js`` 45-67): raw rows."""
    params = {"owner": js_string_key(owner), "sessionType": session_type, "start": start, "end": end}
    rows = n1ql_rows(deps, "N1QL_SESSIONS_BY_TYPE", N1QL_SESSIONS_BY_TYPE, params)
    return without_rev_copies(rows, DOC_ID_ALIAS)


def fitbit_heart_records_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[Any]:
    """``FitbitHeartRecord.fetchBetween(owner, start, end)`` (``fitbit-heart-record.js`` 68-93): raw rows."""
    params = {"owner": js_string_key(owner), "start": start, "end": end}
    return without_rev_copies(n1ql_rows(deps, "N1QL_FITBIT_HEART_RECORDS", N1QL_FITBIT_HEART_RECORDS, params))


def _skip(error: str, record: str | None) -> None:
    """One line per skipped FitbitSleep read: the constant, the class, the row id."""
    compat_logger.warning(
        "pages_reader_skip step=%s error=%s record=%s", "N1QL_FITBIT_SLEEP", error, record or "-"
    )


def fitbit_sleep_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``FitbitSleep.fetch(owner, start, end)`` (``fitbit-sleep.js`` 25-77)."""
    params = {"owner": js_string_key(owner), "start": start, "end": end}
    rows = without_rev_copies(n1ql_rows(deps, "N1QL_FITBIT_SLEEP", N1QL_FITBIT_SLEEP, params), DOC_ID_ALIAS)
    if not rows:
        return []
    # ``const docId = obj.id`` inside the per-row try: a row that is not an
    # object skips; an absent id reads the key 'undefined' (a 404).
    readable: list[tuple[Any, str]] = []
    for row in rows:
        try:
            raw_id = js_prop(row, "id")
        except TypeError:
            _skip("TypeError", None)
            continue
        readable.append((raw_id, js_string_key(raw_id)))
    try:
        docs = docs_by_id(deps, [key for _, key in readable])
    except ReadFailed as failed:
        _skip(type(failed.exc).__name__, None)
        return []
    keyspace = keyspace_of(deps)
    sleep: list[dict[str, Any]] = []
    for (raw_id, key), doc in zip(readable, docs, strict=True):
        if doc is None:
            _skip("LookupError", key)
            continue
        try:
            props = top_level_properties(doc, keyspace)
            props["id"] = raw_id
            sleep.append(
                model_object(deps, js_prop(props, "owner"), js_prop(props, "studyId"), props, "FitbitSleep")
            )
        except TypeError as exc:
            _skip(type(exc).__name__, key)
    return sleep


def survey_results_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[Any]:
    """``SurveyResult.fetch(owner, start, end, null)`` (``surveyResult.js`` 99-135): raw rows."""
    params = {"owner": js_string_key(owner), "start": start, "end": end}
    return n1ql_rows(deps, "N1QL_SURVEY_RESULTS", N1QL_SURVEY_RESULTS, params)


def survey_results_by_date(rows: list[Any]) -> dict[str, Any]:
    """``s.map(sr => dict[Moment(sr.surveyDate).format('YYYY-MM-DD')] = sr)`` (``pageData.js`` 797-798)."""
    by_date: dict[str, Any] = {}
    for row in rows:
        by_date[format_moment(from_value(js_prop(row, "surveyDate")), "YYYY-MM-DD")] = row
    return by_date


# --------------------------------------------------------------------------- #
# Weights
# --------------------------------------------------------------------------- #


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _weight_ymd(weight: JsObject) -> Any:
    """``get ymd()`` (``weight.js`` 14-26): the UTC date of ``createdAt + createdAtTzOffset``."""
    created = weight.get("createdAt", MISSING)
    offset = weight.get("createdAtTzOffset", MISSING)
    if not _is_number(created) or not _is_number(offset):
        return MISSING
    ms = (created + offset) * 1000
    if not math.isfinite(ms) or abs(ms) > 8.64e15:
        return "NaN-NaN-NaN"
    day = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=math.trunc(ms))
    return f"{day.year}-{day.month:02d}-{day.day:02d}"


class WeightObject(JsObject):
    """A ``Weight``: own properties, plus its ``ymd`` getter."""

    js_getters = {"ymd": _weight_ymd}


def _manual_weight(row: Any, keyspace: str) -> WeightObject:
    """``Weight.fetch``'s row mapping (``weight.js`` 53-66)."""
    if not isinstance(row, dict):
        raise TypeError("Cannot convert a non-object weight row")
    inner = row.get(keyspace, MISSING)
    if js_truthy(inner):
        if not isinstance(inner, dict):
            raise TypeError("weight body is not an object")
        if "ymd" in inner:
            raise TypeError("Cannot set property ymd of #<Weight> which has only a getter")
        weight = WeightObject(inner)
        if row.get("id", MISSING) is not MISSING:
            weight["id"] = row["id"]
        weight["date"] = js_prop(weight, "ymd")
        weight["weightType"] = "Manual"
        return weight
    return WeightObject(row)


def _fitbit_time(data: dict[str, Any]) -> int | float:
    """``Math.floor(new Date(data.fitbitDate + 'T' + data.time + 'Z').getTime() / 1000)``."""
    text = js_add(js_add(js_add(data.get("fitbitDate", MISSING), "T"), data.get("time", MISSING)), "Z")
    ms = _date_time_value(text)
    if math.isnan(ms):
        return math.nan
    return math.floor(ms / 1000)


def _fitbit_weight(row: Any, keyspace: str) -> dict[str, Any]:
    """``FitbitWeight.fetch``'s row mapping (``fitbit-weight.js`` 56-66)."""
    if not isinstance(row, dict):
        raise TypeError("Cannot convert a non-object weight row")
    inner = row.get(keyspace, MISSING)
    data = dict(inner) if js_truthy(inner) and isinstance(inner, dict) else dict(row)
    if row.get("id", MISSING) is not MISSING:
        data["id"] = row["id"]
    data["weight"] = js_to_number(data.get("weight", MISSING)) * _KG_TO_POUNDS
    data["weightType"] = "Aria"
    data["time"] = _fitbit_time(data)
    return data


def _date_value(value: Any) -> float:
    """``typeof d === 'string' ? new Date(d).getTime() : d``."""
    if isinstance(value, str):
        return _date_time_value(value)
    return float(value) if _is_number(value) else math.nan


def _compare_weights(a: dict[str, Any], b: dict[str, Any]) -> int:
    """``fetchAllWeight``'s ascending comparator; a NaN result keeps the order."""
    a_date = _date_value(a.get("date", MISSING))
    b_date = _date_value(b.get("date", MISSING))
    if a_date != b_date or math.isnan(a_date):
        diff = a_date - b_date
    else:
        diff = js_to_number(a.get("createdAt", MISSING)) - js_to_number(b.get("createdAt", MISSING))
    if math.isnan(diff) or diff == 0:
        return 0
    return -1 if diff < 0 else 1


def all_weights(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``Participant.fetchAllWeight(couchId, start, end)`` (``participant.js`` 291-308), ascending."""
    keyspace = keyspace_of(deps)
    key = js_string_key(owner)
    manual_rows = n1ql_rows(deps, "N1QL_WEIGHTS", N1QL_WEIGHTS, {"owner": key, "start": start, "end": end})
    params = {
        "owner": key,
        "startDate": format_moment(from_unix(start), "YYYY-MM-DD"),
        "endDate": format_moment(from_unix(end), "YYYY-MM-DD"),
    }
    fitbit_rows = n1ql_rows(deps, "N1QL_FITBIT_WEIGHTS", N1QL_FITBIT_WEIGHTS, params)
    weights: list[dict[str, Any]] = [_manual_weight(row, keyspace) for row in without_rev_copies(manual_rows)]
    weights.extend(_fitbit_weight(row, keyspace) for row in without_rev_copies(fitbit_rows))
    weights.sort(key=functools.cmp_to_key(_compare_weights))
    return weights


def weights_by_day(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``Participant.fetchWeightByDay(couchId, start, end)`` (``participant.js`` 269-280).

    The latest ``createdAt`` per ``date`` (``>``: a tie keeps the earlier),
    in ``Object.values`` order.
    """
    by_date: dict[str, dict[str, Any]] = {}
    for weight in all_weights(deps, owner, start, end):
        day = js_string_key(js_prop(weight, "date"))
        held = by_date.get(day)
        if held is None:
            by_date[day] = weight
            continue
        created = weight.get("createdAt", MISSING)
        held_created = held.get("createdAt", MISSING)
        if _is_number(created) and _is_number(held_created) and created > held_created:
            by_date[day] = weight
    return [by_date[k] for k in js_keys(by_date)]
