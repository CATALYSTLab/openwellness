"""frame's Couchbase view model reads behind the base PageData readers (11-19).

Frame: ``api/server/models/couchbase/`` (frame ``api`` @ ``59dc146``). Each
function issues the view frame's model method issues (through
:func:`.couch.view_rows`: ``range(start, end, true)`` is an inclusive end,
``stale(BEFORE)`` is ``REQUEST_PLUS``, and no ``stale`` sends no scan
consistency) and returns what that method resolves to.

Model objects (:func:`model_object`) are frame's ``Base`` subclasses as
dicts: ``Base``'s constructor (``base.js`` 9-17) sets ``owner``,
``studyId`` and ``updatedBy`` (each ``''`` when falsy) and ``createdAt`` and
``updatedAt`` (now, in seconds, from ``deps.clock``), then assigns the
properties over them (``Object.assign``: a key already set keeps its
position), then the subclass sets ``type``. ``JSON.stringify`` writes the
same keys in the same order.

Reads:

- :func:`user_sleep_between`: ``UserSleep.fetchSleep`` over ``UserSleep.fetch``
  (``user-sleep.js`` 25-59): ``userSleep/byOwnerSleepDateAndCreatedAt``,
  ``[owner, start, 0]`` to ``[owner, end, 99999999999999]`` (dates
  ``YYYY-MM-DD``); ``new UserSleep(owner, null, value)`` per row.
- :func:`actigraph_between`: ``ActigraphRecord.fetchBetween`` over
  ``doViewQuery(..., mapOnly=true)`` (``actigraphRecord.js`` 38-84):
  ``actigraphMinutes/byOwnerAndStartAndEndTimeStamp``, ``[owner, start]`` to
  ``[owner, end]`` (unix), ``stale(BEFORE)``, ``reduce(false)``; each row's
  value with ``id`` set to the row id, as ``new ActigraphRecord(owner, '',
  properties)``. A value that cannot take ``id`` (``null``, a number) is
  JavaScript's ``TypeError``.
- :func:`user_stress_between`: ``UserStress.fetchStress`` over
  ``UserStress.fetch`` (``user-stress.js`` 25-59):
  ``userStress/byOwnerStressDateAndCreatedAt``, ``[owner, start, 0]`` to
  ``[owner, end, 99999999999999]`` (dates); ``new UserStress(owner, null,
  value)``.
- :func:`user_foods_between`: ``UserFood.fetchFood`` over ``UserFood.fetch``
  (``user-food.js`` 10-61): ``userFood/byOwnerAndDateEatenAndCreatedAt``,
  ``[owner, start, 0]`` to ``[owner, end, 9999999999999]`` (unix); ``new
  UserFood(owner, null, value)``, whose constructor sets ``protein`` and
  ``fvCredit`` to ``0`` when falsy before ``type``.
- :func:`goals_by_start_date`: ``Goal.fetchObjectForParticipant``
  (``goal.js`` 87-96) over ``Goal.fetchForParticipant``
  (:func:`.couch.goals_for_participant`): ``{Moment.unix(startDate)
  .format('YYYY-MM-DD'): goal}`` in row order; a later goal on the same
  local date replaces the earlier one in the earlier one's key position.

Reads that fetch each row's document by key (frame's ``cbAdmin.getDoc(id)``,
here :func:`.couch.docs_by_id`, one ``N1QL_DOCS_BY_ID`` read for the rows):
each document becomes ``new <Model>(props.owner, props.studyId, props)`` with
``props = Base.topLevelProperties(doc)`` and ``props.id`` the row id.

- :func:`cpap_sessions_between`: ``CPAPSession.doViewQuery`` (``cpapSession.js``
  33-86): ``cpapSession/byOwnerAndDateOfSleep``, ``[owner,
  Moment.unix(start).format('YYYY-MM-DD'), 0]`` to ``[owner, <end date>,
  99999999999]``, ``stale(BEFORE)``, ``reduce(false)``; ``CPAPSession``.
- :func:`processed_sleep_between`: ``processedSleep.doViewQuery``
  (``processedSleep.js`` 38-84): ``processedSleep/byOwnerAndProcessedDateAndCreatedAt``,
  the same keys, ``stale(BEFORE)``, no ``reduce``; ``processedSleep``.
- :func:`fitbit_records_between`: ``FitbitRecord.fetchBetween``
  (``fitbit-record.js`` 119-162): ``fitbitRecord/byOwnerAndFitbitDateAndCreatedAt``,
  ``[owner, start, 0]`` to ``[owner, end, 99999999999]`` (dates), no
  ``stale``; ``FitbitRecord``, whose class getter ``mvpaMinutes`` (22-24,
  ``fairlyActiveMinutes + veryActiveMinutes``) reads through
  :func:`.page_data.js_prop` (:class:`FitbitRecordObject`). A document
  holding an own ``mvpaMinutes`` cannot be assigned onto the getter-only
  property: the constructor throws ``TypeError``, inside the per-row catch.
- :func:`fitbit_sleep_sessions_between`: ``FitbitSleep.fetchSessions``
  (``fitbit-sleep.js`` 79-117): ``fitbitSleepSession/byOwnerAndDateSleepAndCreatedAt``,
  ``[owner, start, 0]`` to ``[owner, end, 99999999999999]`` (dates);
  ``FitbitSleep``.
- :func:`daily_states_between`: ``DailyState.fetchBetween``
  (``dailyState.js`` 26-47): ``dailyState/byOwnerAndDateAndCreatedAt``,
  ``[owner, start, 0]`` to ``[owner, end, 999999999999]`` (dates),
  ``stale(BEFORE)``; ``DailyState``.
- :func:`physical_activities_all`: ``PhysicalActivity.fetchAll`` and
  ``doViewQuery`` (``physical-activity.js`` 64-119):
  ``physicalActivity/allByOwnerAndDateOfActivityAndCreatedAt``, ``[owner,
  start, 0]`` to ``[owner, end, 99999999999]`` (unix), no ``stale``; the row
  values (not model objects) with ``met`` set to ``fullDoc.met || null``.

Per-row failures. CPAP sessions, processed sleep, Fitbit records and Fitbit
sleep sessions catch each failed ``getDoc`` and skip the row; physical
activity catches it and sets ``met`` to ``null``. Here an absent document is
that row's failure (Sync Gateway's 404) and a failed ``N1QL_DOCS_BY_ID`` read
is every row's; each writes one ``pages_reader_skip`` warning with the view,
the exception class and the row id (``-`` for the whole read), never the
exception text or the document. Daily states catch nothing: an absent
document or a failed read raises :class:`.couch.ReadFailed`. A view read that
fails raises in every reader, as frame's reject does.

frame reads the rows one ``getDoc`` at a time (physical activity starts
them together); here one keyed read fetches them all. The result is the same
rows in view order.

frame's models read through ``new CouchbaseAdmin()`` or the PageData's
``cbAdmin``; both are the one configured bucket, which is ``deps`` here.
"""

from __future__ import annotations

import math
from typing import Any, Final

from ...shared.deps import CompatDeps
from ...shared.errors import compat_logger
from ...shared.joi import MISSING
from ..summary import js_add
from .components import js_truthy
from .couch import (
    ReadFailed,
    docs_by_id,
    goals_for_participant,
    js_string_key,
    keyspace_of,
    require_docs,
    view_rows,
)
from .ftmb import _top_level_properties as top_level_properties
from .moment import format_moment, from_unix
from .page_data import JsObject, js_prop

__all__ = [
    "ACTIGRAPH_VIEW",
    "ACTIVITY_VIEW",
    "CPAP_VIEW",
    "DAILY_STATE_VIEW",
    "FITBIT_RECORD_VIEW",
    "FITBIT_SLEEP_VIEW",
    "PROCESSED_SLEEP_VIEW",
    "USER_FOOD_VIEW",
    "USER_SLEEP_VIEW",
    "USER_STRESS_VIEW",
    "FitbitRecordObject",
    "actigraph_between",
    "cpap_sessions_between",
    "daily_states_between",
    "fitbit_records_between",
    "fitbit_sleep_sessions_between",
    "goals_by_start_date",
    "model_object",
    "physical_activities_all",
    "processed_sleep_between",
    "user_foods_between",
    "user_sleep_between",
    "user_stress_between",
]

ACTIGRAPH_VIEW: Final = ("actigraphMinutes", "byOwnerAndStartAndEndTimeStamp")
ACTIVITY_VIEW: Final = ("physicalActivity", "allByOwnerAndDateOfActivityAndCreatedAt")
CPAP_VIEW: Final = ("cpapSession", "byOwnerAndDateOfSleep")
DAILY_STATE_VIEW: Final = ("dailyState", "byOwnerAndDateAndCreatedAt")
FITBIT_RECORD_VIEW: Final = ("fitbitRecord", "byOwnerAndFitbitDateAndCreatedAt")
FITBIT_SLEEP_VIEW: Final = ("fitbitSleepSession", "byOwnerAndDateSleepAndCreatedAt")
PROCESSED_SLEEP_VIEW: Final = ("processedSleep", "byOwnerAndProcessedDateAndCreatedAt")
USER_FOOD_VIEW: Final = ("userFood", "byOwnerAndDateEatenAndCreatedAt")
USER_SLEEP_VIEW: Final = ("userSleep", "byOwnerSleepDateAndCreatedAt")
USER_STRESS_VIEW: Final = ("userStress", "byOwnerStressDateAndCreatedAt")


def _now_seconds(deps: CompatDeps) -> int | float:
    """``new Date().getTime() / 1000``: whole milliseconds, in seconds."""
    ms = math.floor(deps.clock().timestamp() * 1000)
    return ms // 1000 if ms % 1000 == 0 else ms / 1000


def _assignable(properties: Any) -> dict[str, Any]:
    """The own keys ``Object.assign`` copies from ``properties``.

    ``null``, ``undefined`` and numbers copy nothing. A string's or an array's
    index keys are not reproduced (no view this module reads emits either).
    """
    if isinstance(properties, dict):
        return properties
    return {}


def _base_object(deps: CompatDeps, owner: Any, study_id: Any, properties: Any) -> dict[str, Any]:
    """``Base``'s constructor (``base.js`` 9-17), before the subclass's own fields."""
    now = _now_seconds(deps)
    obj: dict[str, Any] = {
        "owner": owner if js_truthy(owner) else "",
        "studyId": study_id if js_truthy(study_id) else "",
        "updatedBy": owner if js_truthy(owner) else "",
        "createdAt": now,
        "updatedAt": now,
    }
    obj.update(_assignable(properties))
    return obj


def model_object(
    deps: CompatDeps, owner: Any, study_id: Any, properties: Any, type_name: str
) -> dict[str, Any]:
    """``new <Model>(owner, studyId, properties)`` for a model whose constructor sets only ``type``."""
    obj = _base_object(deps, owner, study_id, properties)
    obj["type"] = type_name
    return obj


def _key(value: Any) -> Any:
    """A view key element: ``undefined`` in an array is ``null`` in JSON."""
    return None if value is MISSING else value


def user_sleep_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``UserSleep.fetchSleep(owner, start, end)`` (``user-sleep.js`` 25-59)."""
    rows = view_rows(
        deps,
        USER_SLEEP_VIEW,
        [_key(owner), start, 0],
        [_key(owner), end, 99999999999999],
    )
    return [model_object(deps, owner, None, row.value, "UserSleep") for row in rows]


def _with_row_id(value: Any, row_id: Any) -> dict[str, Any]:
    """``properties = row.value; properties.id = row.id`` on a copy of the value."""
    if not isinstance(value, dict):
        raise TypeError("Cannot create property 'id' on a non-object view value")
    properties = dict(value)
    properties["id"] = row_id
    return properties


def actigraph_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``ActigraphRecord.fetchBetween(cbAdmin, owner, start, end)`` (``actigraphRecord.js`` 38-84)."""
    rows = view_rows(
        deps,
        ACTIGRAPH_VIEW,
        [_key(owner), start],
        [_key(owner), end],
        reduce=False,
        request_plus=True,
    )
    return [
        model_object(deps, owner, "", _with_row_id(row.value, row.id), "ActigraphRecord")
        for row in rows
    ]


def user_stress_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``UserStress.fetchStress(owner, start, end)`` (``user-stress.js`` 25-59)."""
    rows = view_rows(
        deps,
        USER_STRESS_VIEW,
        [_key(owner), start, 0],
        [_key(owner), end, 99999999999999],
    )
    return [model_object(deps, owner, None, row.value, "UserStress") for row in rows]


def _user_food(deps: CompatDeps, owner: Any, properties: Any) -> dict[str, Any]:
    """``new UserFood(owner, null, properties)`` (``user-food.js`` 11-16)."""
    obj = _base_object(deps, owner, None, properties)
    for name in ("protein", "fvCredit"):
        current = obj.get(name, MISSING)
        obj[name] = current if js_truthy(current) else 0
    obj["type"] = "UserFood"
    return obj


def user_foods_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``UserFood.fetchFood(couchId, start, end)`` (``user-food.js`` 27-61)."""
    rows = view_rows(
        deps,
        USER_FOOD_VIEW,
        [_key(owner), start, 0],
        [_key(owner), end, 9999999999999],
    )
    return [_user_food(deps, owner, row.value) for row in rows]


def goals_by_start_date(deps: CompatDeps, owner: Any, start: Any, end: Any) -> dict[str, Any]:
    """``Goal.fetchObjectForParticipant(owner, start, end)`` (``goal.js`` 87-96)."""
    goals = goals_for_participant(deps, _key(owner), start, end)
    by_date: dict[str, Any] = {}
    for goal in goals:
        day = format_moment(from_unix(js_prop(goal, "startDate")), "YYYY-MM-DD")
        by_date[day] = goal
    return by_date


# --------------------------------------------------------------------------- #
# Reads that fetch each row's document by key
# --------------------------------------------------------------------------- #


def _mvpa_minutes(record: JsObject) -> Any:
    """``get mvpaMinutes()`` (``fitbit-record.js`` 22-24)."""
    return js_add(js_prop(record, "fairlyActiveMinutes"), js_prop(record, "veryActiveMinutes"))


class FitbitRecordObject(JsObject):
    """A ``FitbitRecord``: own properties, plus its ``mvpaMinutes`` getter."""

    js_getters = {"mvpaMinutes": _mvpa_minutes}


def _skip_warning(view: tuple[str, str], error: str, record: str | None) -> None:
    """One line per skipped read: the view, the exception class and the row id."""
    compat_logger.warning(
        "pages_reader_skip step=%s error=%s record=%s", "/".join(view), error, record or "-"
    )


def _doc_object(deps: CompatDeps, doc: Any, doc_id: str, type_name: str) -> dict[str, Any]:
    """``new <Model>(props.owner, props.studyId, props)`` for a document read by key."""
    props = top_level_properties(doc, keyspace_of(deps))
    props["id"] = doc_id
    owner = js_prop(props, "owner")
    study_id = js_prop(props, "studyId")
    if type_name == "FitbitRecord":
        if "mvpaMinutes" in props:
            raise TypeError("Cannot set property mvpaMinutes which has only a getter")
        record = FitbitRecordObject(_base_object(deps, owner, study_id, props))
        record["type"] = type_name
        return record
    return model_object(deps, owner, study_id, props, type_name)


def _row_ids(rows: list[Any]) -> list[str]:
    return [js_string_key(row.id) for row in rows]


def _caught_doc_objects(
    deps: CompatDeps, view: tuple[str, str], rows: list[Any], type_name: str
) -> list[dict[str, Any]]:
    """The rows' documents as models; a failed read skips its row (frame's per-row catch)."""
    ids = _row_ids(rows)
    try:
        docs = docs_by_id(deps, ids)
    except ReadFailed as failed:
        _skip_warning(view, type(failed.exc).__name__, None)
        return []
    out: list[dict[str, Any]] = []
    for doc_id, doc in zip(ids, docs, strict=True):
        if doc is None:
            _skip_warning(view, "LookupError", doc_id)
            continue
        try:
            out.append(_doc_object(deps, doc, doc_id, type_name))
        except TypeError as exc:
            _skip_warning(view, type(exc).__name__, doc_id)
    return out


def _local_ymd(seconds: Any) -> str:
    """``Moment.unix(seconds).format('YYYY-MM-DD')`` in the process zone."""
    return format_moment(from_unix(seconds), "YYYY-MM-DD")


def cpap_sessions_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``CPAPSession.doViewQuery(cbAdmin, owner, start, end)`` (``cpapSession.js`` 33-86)."""
    rows = view_rows(
        deps,
        CPAP_VIEW,
        [_key(owner), _local_ymd(start), 0],
        [_key(owner), _local_ymd(end), 99999999999],
        reduce=False,
        request_plus=True,
    )
    return _caught_doc_objects(deps, CPAP_VIEW, rows, "CPAPSession")


def processed_sleep_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``processedSleep.doViewQuery(cbAdmin, owner, start, end)`` (``processedSleep.js`` 38-84)."""
    rows = view_rows(
        deps,
        PROCESSED_SLEEP_VIEW,
        [_key(owner), _local_ymd(start), 0],
        [_key(owner), _local_ymd(end), 99999999999],
        request_plus=True,
    )
    return _caught_doc_objects(deps, PROCESSED_SLEEP_VIEW, rows, "processedSleep")


def fitbit_records_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``FitbitRecord.fetchBetween(owner, start, end)`` (``fitbit-record.js`` 119-162)."""
    rows = view_rows(
        deps,
        FITBIT_RECORD_VIEW,
        [_key(owner), start, 0],
        [_key(owner), end, 99999999999],
    )
    return _caught_doc_objects(deps, FITBIT_RECORD_VIEW, rows, "FitbitRecord")


def fitbit_sleep_sessions_between(
    deps: CompatDeps, owner: Any, start: Any, end: Any
) -> list[dict[str, Any]]:
    """``FitbitSleep.fetchSessions(owner, start, end)`` (``fitbit-sleep.js`` 79-117)."""
    rows = view_rows(
        deps,
        FITBIT_SLEEP_VIEW,
        [_key(owner), start, 0],
        [_key(owner), end, 99999999999999],
    )
    return _caught_doc_objects(deps, FITBIT_SLEEP_VIEW, rows, "FitbitSleep")


def daily_states_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[dict[str, Any]]:
    """``DailyState.fetchBetween(cbAdmin, owner, start, end)`` (``dailyState.js`` 26-47).

    No catch: an absent document or a failed read raises :class:`.couch.ReadFailed`.
    """
    rows = view_rows(
        deps,
        DAILY_STATE_VIEW,
        [_key(owner), start, 0],
        [_key(owner), end, 999999999999],
        request_plus=True,
    )
    ids = _row_ids(rows)
    states: list[dict[str, Any]] = []
    for doc_id, doc in zip(ids, require_docs(deps, ids), strict=True):
        try:
            states.append(_doc_object(deps, doc, doc_id, "DailyState"))
        except TypeError as exc:
            raise ReadFailed("/".join(DAILY_STATE_VIEW), exc) from exc
    return states


def physical_activities_all(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[Any]:
    """``PhysicalActivity.fetchAll(couchId, start, end)`` (``physical-activity.js`` 64-119)."""
    step = "/".join(ACTIVITY_VIEW)
    rows = view_rows(
        deps,
        ACTIVITY_VIEW,
        [_key(owner), start, 0],
        [_key(owner), end, 99999999999],
    )
    activities: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row.value, dict):
            # ``result.met = ...`` on null or a primitive (strict mode), in
            # the try and again in the catch: the read rejects.
            raise ReadFailed(step, TypeError("Cannot create property 'met' on a non-object view value"))
        activities.append(dict(row.value))
    ids = _row_ids(rows)
    try:
        docs = docs_by_id(deps, ids)
    except ReadFailed as failed:
        # Every row's read failed: met is null throughout, one line.
        _skip_warning(ACTIVITY_VIEW, type(failed.exc).__name__, None)
        for activity in activities:
            activity["met"] = None
        return activities
    for activity, doc_id, doc in zip(activities, ids, docs, strict=True):
        if doc is None:
            _skip_warning(ACTIVITY_VIEW, "LookupError", doc_id)
            activity["met"] = None
            continue
        met = js_prop(doc, "met")
        activity["met"] = met if js_truthy(met) else None
    return activities
