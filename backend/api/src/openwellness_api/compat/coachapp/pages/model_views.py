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

frame's models read through ``new CouchbaseAdmin()`` or the PageData's
``cbAdmin``; both are the one configured bucket, which is ``deps`` here.
"""

from __future__ import annotations

import math
from typing import Any, Final

from ...shared.deps import CompatDeps
from ...shared.joi import MISSING
from .components import js_truthy
from .couch import view_rows

__all__ = [
    "USER_SLEEP_VIEW",
    "model_object",
    "user_sleep_between",
]

USER_SLEEP_VIEW: Final = ("userSleep", "byOwnerSleepDateAndCreatedAt")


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
