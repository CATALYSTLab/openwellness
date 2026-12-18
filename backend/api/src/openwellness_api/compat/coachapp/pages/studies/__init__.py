"""The D-26 study page controllers (11-14 onward) and what they share.

Each slot module ports one frame study controller directory under
``api/server/models/pages/<dir>/`` (frame ``api`` @ ``59dc146``): its
``<x>PageController.js`` (namespace, relHref, the PageData and PageView
classes), ``<x>PageData.js`` and ``<x>PageView.js``. The module docstring
opens with the frame key (``api/config.js`` ``studyID`` name) and the class
names carry it; :mod:`..registry` maps the key to the controller in
``PORTED``.

* :mod:`.slot1_a`: ``evo`` (11-14).
* :mod:`.slot1_b`: ``stellar`` (11-14), with ``Goal.fetchGoalByType`` and
  ``Cigarette.fetch`` (``N1QL_GOALS_BY_TYPE``, ``N1QL_CIGARETTES``), which
  smarter and wells call too.
* :mod:`.slot2_a`: ``fitToThriveMind`` (11-15), with
  ``Condition.fetchForParticipant``, ``Post.fetchLastPost``,
  ``Post.fetchLastPostInConvo`` and ``Conversation.fetch``
  (``N1QL_CONDITIONS_FOR_PARTICIPANT``, ``N1QL_LAST_POST``,
  ``N1QL_LAST_POST_IN_CONVO``, ``N1QL_CONVERSATIONS``), which optToMove and
  wells call too.
* :mod:`.slot2_b`: ``myActivity`` (11-15), with no statement of its own:
  it reads through the base readers and ``Goal.fetchForParticipant``
  (:func:`..couch.goals_for_participant`).
* :mod:`.slot3_a`: ``optToMove`` (11-16), frame's copy of fitToThriveMind:
  each class subclasses its :mod:`.slot2_a` counterpart and overrides only
  what frame's copy changed; no statement of its own.
* :mod:`.slot3_b`: ``fitForSurgery`` (11-16), frame's copy of myActivity's
  PageData with survey and step getters added: its PageData subclasses
  :mod:`.slot2_b`'s; ``goalTypeOn`` is :func:`..ftmb.goal_type_label`; no
  statement of its own.

What every study PageData and PageView does the same way lives here:

* :func:`moment_input`: ``Moment(input.x)``, where ``undefined`` is now
  (from the route's clock);
* :func:`page_method`: ``this.pageIDs[pageId]`` on an object literal, where
  an ``Object.prototype`` name (``constructor``, ``toString``...) is a
  function, so the study's ``fetchFor``/``generateContent`` validates, then
  ``this[f]()`` throws ``TypeError`` (a page error, D-12);
* :func:`daily_controls`: the ``DailyControl`` tab bar each study PageView
  defines with its own tabs;
* JavaScript arithmetic on page values: :func:`js_sub`, :func:`js_div`,
  :func:`js_round`, :func:`js_number`, :func:`js_floor`, :func:`js_mod`;
* :func:`js_in`: ``key in value`` (moved here from :mod:`.slot1_b` in 11-24,
  which smarter calls too);
* :func:`add_minutes`: ``moment.add(n, 'minutes')`` (moved here from
  :mod:`.uofk` in 11-23, which wells calls too).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from ....shared.joi import MISSING
from ...summary import frame_zone, js_add
from ..components import TabbedControl, js_truthy
from ..link import Link
from ..moment import format_moment, from_value, js_to_number, value_of
from ..page_data import js_prop

__all__ = [
    "OBJECT_PROTOTYPE_KEYS",
    "PageInputError",
    "add_minutes",
    "call_page_method",
    "daily_controls",
    "js_div",
    "js_floor",
    "js_in",
    "js_list",
    "js_mod",
    "js_number",
    "js_round",
    "js_strict_eq",
    "js_sub",
    "moment_input",
    "ms_to_seconds",
    "page_method",
    "participant_tz",
    "sum_field",
]

# Object.prototype's own property names: ``{}[name]`` is truthy for each.
OBJECT_PROTOTYPE_KEYS: Final = frozenset(
    {
        "constructor",
        "hasOwnProperty",
        "isPrototypeOf",
        "propertyIsEnumerable",
        "toLocaleString",
        "toString",
        "valueOf",
        "__proto__",
        "__defineGetter__",
        "__defineSetter__",
        "__lookupGetter__",
        "__lookupSetter__",
    }
)


class PageInputError(Exception):
    """frame's ``throw new Error('Missing ' + missing.join(', '))`` in ``_validateInputFor``."""


def js_strict_eq(left: Any, right: Any) -> bool:
    """JavaScript's ``left === right`` for page values (a bool is never a number)."""
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if isinstance(left, str) and isinstance(right, str):
        return left == right
    if left is None or left is MISSING or right is None or right is MISSING:
        return left is right
    return left is right


def js_in(key: str, value: Any) -> bool:
    """JavaScript's ``key in value``: ``TypeError`` unless ``value`` is an object.

    Moved here from :mod:`.slot1_b` in 11-24 (stellar's ``condition(type)``
    and smarter's ``appGroup()`` both test ``key in latestCondition``).
    """
    if isinstance(value, dict):
        return key in value or key in getattr(value, "js_getters", {})
    if isinstance(value, list):
        return key == "length" or (key.isdigit() and int(key) < len(value))
    raise TypeError(f"Cannot use 'in' operator to search for '{key}'")


def js_list(value: Any) -> list[Any]:
    """An array a getter iterates (``reduce``, ``forEach``); anything else throws ``TypeError``."""
    if not isinstance(value, list):
        raise TypeError("Cannot read properties of a non-array (reduce)")
    return value


def sum_field(items: Any, name: str, *, truthy_only: bool = False) -> Any:
    """``items.reduce((sum, x) => sum + x[name], 0)``; with ``truthy_only``, ``if (x[name])`` first."""
    total: Any = 0
    for item in js_list(items):
        value = js_prop(item, name)
        if truthy_only and not js_truthy(value):
            continue
        total = js_add(total, value)
    return total


def ms_to_seconds(moment: datetime | None) -> int | float:
    """``moment.valueOf() / 1000`` as a JavaScript number (``NaN`` for an invalid Moment)."""
    if moment is None:
        return math.nan
    ms = value_of(moment)
    return ms // 1000 if ms % 1000 == 0 else ms / 1000


def moment_input(value: Any, deps: Any = MISSING) -> datetime | None:
    """``Moment(value)``: ``undefined`` is now (the route's ``deps.clock``), else :func:`..moment.from_value`."""
    if value is MISSING:
        clock: Callable[[], datetime] | None = getattr(deps, "clock", None)
        now = clock() if callable(clock) else datetime.now(frame_zone())
        return now.astimezone(frame_zone())
    return from_value(value)


def page_method(page_ids: Mapping[str, str], page_id: str) -> str | None:
    """``this.pageIDs[pageId]``: the method name, ``None`` when falsy.

    An ``Object.prototype`` name answers ``''`` (truthy in frame, but no
    method of that name): the caller validates, then raises ``TypeError``
    as ``this[f]()`` does.
    """
    if page_id in page_ids:
        return page_ids[page_id]
    if page_id in OBJECT_PROTOTYPE_KEYS:
        return ""
    return None


def call_page_method(obj: Any, name: str) -> Any:
    """``this[f]()``: ``TypeError`` when ``f`` names no method (an ``Object.prototype`` name)."""
    method = getattr(obj, name, None) if name else None
    if not callable(method):
        raise TypeError("this[f] is not a function")
    return method()


def js_number(value: Any) -> float:
    """``Number(value)`` for a page value (an object is ``NaN``)."""
    return js_to_number(value)


def _num(value: Any) -> int | float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return js_number(value)


def js_sub(left: Any, right: Any) -> int | float:
    """JavaScript's ``left - right``."""
    a, b = _num(left), _num(right)
    return a - b


def js_div(left: Any, right: Any) -> float:
    """JavaScript's ``left / right`` (IEEE: ``x / 0`` is ``±Infinity``, ``0 / 0`` is ``NaN``)."""
    a, b = float(_num(left)), float(_num(right))
    if b == 0:
        if a == 0 or math.isnan(a):
            return math.nan
        return math.copysign(math.inf, a) * math.copysign(1.0, b)
    return a / b


def js_round(value: Any) -> int | float:
    """``Math.round``: halves toward +Infinity; ``NaN`` and infinities pass through."""
    number = float(_num(value))
    if math.isnan(number) or math.isinf(number):
        return number
    return math.floor(number + 0.5)


def js_floor(value: Any) -> int | float:
    """``Math.floor``: ``NaN`` and infinities pass through."""
    number = float(_num(value))
    if math.isnan(number) or math.isinf(number):
        return number
    return math.floor(number)


def js_mod(left: Any, right: Any) -> int | float:
    """JavaScript's ``left % right`` (the sign of the dividend)."""
    a, b = float(_num(left)), float(_num(right))
    if math.isnan(a) or math.isnan(b) or math.isinf(a) or b == 0:
        return math.nan
    if math.isinf(b):
        return a
    result = math.fmod(a, b)
    return int(result) if result.is_integer() and isinstance(left, int) and isinstance(right, int) else result


_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)


def add_minutes(moment: datetime | None, minutes: Any) -> datetime | None:
    """``moment.add(minutes, 'minutes')`` (moment 2.30): an absolute shift on the Moment's zone.

    ``createDuration`` takes ``+minutes`` and the Duration reads
    ``minute || 0``, so a value whose number is ``NaN`` (``undefined``, a
    non-numeric string) adds nothing and ``null`` adds 0; an infinite one
    makes the date invalid (``None``). ``setTime`` truncates the sum.
    """
    if moment is None:
        return None
    number = js_to_number(minutes)
    if math.isnan(number):
        return moment
    if math.isinf(number):
        return None
    instant = moment.astimezone(UTC)
    epoch_ms = (instant - _EPOCH) // timedelta(milliseconds=1)
    total = math.trunc(epoch_ms + number * 60000)
    return (_EPOCH + timedelta(milliseconds=total)).astimezone(moment.tzinfo)


def daily_controls(
    data: Any, current: str, tabs: Sequence[tuple[str, str]]
) -> list[dict[str, Any]]:
    """``DailyControl#generateObjects`` (each study PageView defines its own).

    ``tabs`` is the study's ``orderedTypes`` with each type's page id
    (``pageIdFor``). The query carries the participant's ``couchId`` and
    the page's own dates (``YYYY-MM-DD`` on each Moment's wall clock); the
    current tab links ``self``, the others link their type.
    """
    owner = js_add("owner=", js_prop(data.field("participant"), "couchId"))
    start = "startDate=" + format_moment(data.field("start_date"), "YYYY-MM-DD")
    end = "endDate=" + format_moment(data.field("end_date"), "YYYY-MM-DD")
    query = f"?{owner}&{start}&{end}"
    objects: list[dict[str, Any]] = []
    for type_, page_id in tabs:
        href = js_add(js_add("/pages/", page_id), query)
        rel = "self" if type_ == current else type_
        objects.append(TabbedControl(type_, [Link(rel, "GET", href)]).generate_displayed())
    return objects


def participant_tz(data: Any) -> Any:
    """``this._data.participant.tz`` (``TypeError`` with no participant)."""
    return js_prop(data.field("participant"), "tz")
