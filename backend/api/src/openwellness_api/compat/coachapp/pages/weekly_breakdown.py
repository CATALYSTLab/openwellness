"""``GET /api/pages/weeklyBreakdown``: a participant's goal and condition per week (R3, 11-13).

Frame: ``api/server/api/pages.js`` 32-111 (``fetchWeeklyBreakdown``) and
311-338 (the route), frame ``api`` @ ``59dc146``. Guard and query as the
other literal page routes (:data:`.routes.LITERAL_QUERY`); no ``try``/
``catch``, so every throw is hapi's 500 (:func:`.routes.literal_reply`).

``fetchWeeklyBreakdown(owner, start, end)``:

1. ``Moment.unix(start).startOf('isoweek')`` and
   ``Moment.unix(end).endOf('isoweek')``, in the process zone;
2. ``UserSettings.fetch(owner)``; none throws; ``startDate`` is the first
   row's (:func:`.couch.settings_start_date`);
3. ``startWeek`` and ``endWeek`` by ``calculateWeekNumber``; a start week
   after the end week throws;
4. ``Condition.fetch(owner, startWeek, endWeek, true)`` and
   ``Goal.fetchForParticipant(owner, start.unix(), end.unix())``
   (``Q.spread``: either failing rejects);
5. ``startDateToGoal[goal.startDate] = goal`` and
   ``weekToCondition[condition.week] = condition``: JavaScript property
   keys, ``String(value)``, the later one kept;
6. from the start week while ``curWeek <= endWeek``: the goal under the
   first ``Object.keys(startDateToGoal)`` key (array-index keys ascending,
   then the rest in insertion order) whose number lies in ``[week start
   .unix(), week end.unix()]``, else ``null``; the week's condition when
   truthy, else ``null``; ``date`` the week start's ``unix()``. Then both
   bounds move 7 days and ``curWeek`` is the week number of the new start.

The loop includes every week up to and including ``endWeek``; since
``endWeek`` is the week of the end's Sunday 23:59:59.999, that is one week
past the Monday of the requested end (frame's answer, kept).

The goals are the documents ``getDoc`` reads (``_sync: {rev}`` and ``id``
included); the conditions are the view's reduced values, as frame returns
them. Not reproduced: a Moment that is invalid (a ``start`` or ``end``
outside JavaScript's date range) answers 500 here, as ``GET /api/summary``
does.
"""

from __future__ import annotations

from typing import Annotated, Any, Final

from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ...shared.deps import CompatDeps, get_compat_deps
from ...shared.frame_session import FrameCredentials, frame_scope, require_admin_group
from ...shared.joi import MISSING, query_dependency
from .components import js_truthy
from .couch import (
    ReadFailed,
    calculate_week_number,
    conditions_by_week,
    goals_for_participant,
    js_string_key,
    settings_start_date,
)
from .ftmb import iso_week_window
from .moment import add_days, end_of_isoweek, js_to_number, unix
from .page_data import js_keys, js_prop
from .routes import LITERAL_QUERY, literal_reply

__all__ = ["PATH", "fetch_weekly_breakdown", "get_weekly_breakdown"]

PATH: Final = "/api/pages/weeklyBreakdown"


def _first_goal_key(keys: list[str], low: int, high: int) -> str | None:
    """The first key whose number is in ``[low, high]`` (a string compared to a number)."""
    for key in keys:
        number = js_to_number(key)
        if number >= low and number <= high:
            return key
    return None


def fetch_weekly_breakdown(deps: CompatDeps, owner: str, start: Any, end: Any) -> list[dict[str, Any]]:
    """``fetchWeeklyBreakdown(owner, start, end)`` (``pages.js`` 32-111)."""
    first, last = iso_week_window(start, end)
    start_date = settings_start_date(deps, owner)
    start_week = calculate_week_number(start_date, unix(first))
    end_week = calculate_week_number(start_date, unix(last))
    if start_week > end_week:
        raise ReadFailed("week_range", ValueError("start week after end week"))
    conditions = conditions_by_week(deps, owner, start_week, end_week)
    goals = goals_for_participant(deps, owner, unix(first), unix(last))

    start_date_to_goal: dict[str, Any] = {}
    for goal in goals:
        start_date_to_goal[js_string_key(goal.get("startDate", MISSING))] = goal
    week_to_condition: dict[str, Any] = {}
    for condition in conditions:
        week_to_condition[js_string_key(js_prop(condition, "week"))] = condition

    goal_keys = js_keys(start_date_to_goal)
    cur_week = start_week
    cur_start = first
    cur_end = end_of_isoweek(cur_start)
    weeks: list[dict[str, Any]] = []
    while cur_week <= end_week:
        key = _first_goal_key(goal_keys, unix(cur_start), unix(cur_end))
        found = week_to_condition.get(js_string_key(cur_week), MISSING)
        weeks.append(
            {
                "goal": start_date_to_goal[key] if key is not None else None,
                "condition": found if js_truthy(found) else None,
                "date": unix(cur_start),
            }
        )
        cur_start = add_days(cur_start, 7)
        cur_end = add_days(cur_end, 7)
        cur_week = calculate_week_number(start_date, unix(cur_start))
    return weeks


def _weekly_breakdown(deps: CompatDeps, query: dict[str, Any]) -> Response:
    return literal_reply(
        PATH, lambda: fetch_weekly_breakdown(deps, query["owner"], query["start"], query["end"])
    )


async def get_weekly_breakdown(
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    query: Annotated[dict[str, Any], Depends(query_dependency(LITERAL_QUERY))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    """``GET /api/pages/weeklyBreakdown`` (``pages.js`` 311-338)."""
    return await run_in_threadpool(_weekly_breakdown, deps, query)
