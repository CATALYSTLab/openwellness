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

frame's models read through ``new CouchbaseAdmin()`` or the PageData's
``cbAdmin``; both are the one configured bucket, which is ``deps`` here.
"""

from __future__ import annotations

import math
from typing import Any, Final

from ...shared.deps import CompatDeps
from ...shared.joi import MISSING
from .components import js_truthy
from .couch import goals_for_participant, view_rows
from .moment import format_moment, from_unix
from .page_data import js_prop

__all__ = [
    "ACTIGRAPH_VIEW",
    "USER_FOOD_VIEW",
    "USER_SLEEP_VIEW",
    "USER_STRESS_VIEW",
    "actigraph_between",
    "goals_by_start_date",
    "model_object",
    "user_foods_between",
    "user_sleep_between",
    "user_stress_between",
]

ACTIGRAPH_VIEW: Final = ("actigraphMinutes", "byOwnerAndStartAndEndTimeStamp")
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
